from datetime import datetime, timedelta
from pathlib import Path

from flask import current_app

from ..extensions import db
from ..models import AuditLog, ModerationLog, Review, Trainee, User
from ..permissions import has_permission
from .audit_service import log_action


def _load_sensitive_words():
    path = Path(current_app.config["SENSITIVE_WORDS_FILE"])
    if not path.exists():
        return set()
    return {
        w.strip().lower()
        for w in path.read_text(encoding="utf-8").splitlines()
        if w.strip()
    }


def contains_sensitive(content):
    words = _load_sensitive_words()
    text = (content or "").lower()
    matched = [w for w in words if w in text]
    return len(matched) > 0, matched


def check_review_rate_limit(user_id):
    start = datetime.utcnow() - timedelta(hours=1)
    count = Review.query.filter(
        Review.author_id == user_id, Review.created_at >= start
    ).count()
    return count < current_app.config["REVIEW_RATE_LIMIT_PER_HOUR"]


def check_public_ip_rate_limit(client_ip, site_id=None):
    ip = (client_ip or "").strip()
    if not ip:
        return False
    start = datetime.utcnow() - timedelta(hours=1)
    q = AuditLog.query.filter(
        AuditLog.action == "reviews.public.submit",
        AuditLog.ip == ip,
        AuditLog.created_at >= start,
    )
    if site_id is not None:
        q = q.filter(AuditLog.site_id == site_id)
    count = q.count()
    limit = int(
        current_app.config.get(
            "PUBLIC_REVIEW_IP_RATE_LIMIT_PER_HOUR",
            current_app.config["REVIEW_RATE_LIMIT_PER_HOUR"] * 4,
        )
    )
    return count < limit


def _validate_review_scope(actor, payload):
    if not has_permission(actor, "reviews.create"):
        raise PermissionError("Permission denied")

    trainee = db.session.get(Trainee, payload["trainee_id"])
    if not trainee:
        raise ValueError("Trainee not found")
    if trainee.site_id != actor.site_id:
        raise PermissionError("Permission denied")

    instructor = db.session.get(User, payload["instructor_id"])
    if not instructor or instructor.role != "Instructor" or not instructor.is_active:
        raise ValueError("Instructor not found")
    if instructor.site_id != actor.site_id:
        raise PermissionError("Permission denied")

    if trainee.instructor_id is None:
        raise ValueError("Trainee has no assigned instructor")
    if trainee.instructor_id != instructor.id:
        raise PermissionError("Trainee is not assigned to selected instructor")

    if actor.role == "Instructor":
        if payload["instructor_id"] != actor.id:
            raise PermissionError("Instructors can only create reviews for themselves")
        if trainee.instructor_id != actor.id:
            raise PermissionError("Instructors can only review their own trainees")

    if actor.role == "Customer" and payload.get("author_context") != "public":
        raise PermissionError("Customers must submit reviews via public channel")


def validate_score_value(value, field_name):
    try:
        score = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid score: {field_name}") from exc
    if score < 1 or score > 5:
        raise ValueError(f"score out of range: {field_name}")
    return score


def create_review(actor, payload):
    _validate_review_scope(actor, payload)
    if actor.is_blacklisted:
        raise PermissionError("Blacklisted users cannot publish reviews")
    if not check_review_rate_limit(actor.id):
        raise ValueError("Rate limit exceeded")

    content = (payload.get("content") or "").strip()
    if not content:
        raise ValueError("Review content is required")

    has_sensitive, matched = contains_sensitive(content)
    status = "pending" if has_sensitive else "approved"

    professionalism = validate_score_value(
        payload.get("professionalism"), "professionalism"
    )
    punctuality = validate_score_value(payload.get("punctuality"), "punctuality")
    vehicle_condition = validate_score_value(
        payload.get("vehicle_condition"), "vehicle_condition"
    )
    overall_score = validate_score_value(payload.get("overall_score"), "overall_score")

    review = Review(
        site_id=actor.site_id,
        trainee_id=payload["trainee_id"],
        instructor_id=payload["instructor_id"],
        author_id=actor.id,
        professionalism=professionalism,
        punctuality=punctuality,
        vehicle_condition=vehicle_condition,
        overall_score=overall_score,
        content=content,
        status=status,
        created_by_id=actor.id,
        updated_by_id=actor.id,
    )
    db.session.add(review)
    db.session.flush()

    if has_sensitive:
        db.session.add(
            ModerationLog(
                site_id=actor.site_id,
                review_id=review.id,
                action="auto_hold",
                reason=f"sensitive:{','.join(matched[:5])}",
                actor_id=actor.id,
            )
        )

    log_action(
        actor.id, "reviews.create", "reviews", f"review={review.id}; status={status}"
    )
    db.session.commit()
    return review


def moderate_review(actor, review, action, reason):
    if action not in {"approve", "reject", "hide"}:
        raise ValueError("Invalid moderation action")
    status_map = {"approve": "approved", "reject": "rejected", "hide": "hidden"}
    review.status = status_map[action]
    review.updated_by_id = actor.id
    db.session.add(
        ModerationLog(
            site_id=actor.site_id,
            review_id=review.id,
            action=action,
            reason=reason,
            actor_id=actor.id,
        )
    )
    log_action(
        actor.id,
        "reviews.moderate",
        "moderation",
        f"review={review.id}; action={action}",
    )
    db.session.commit()
