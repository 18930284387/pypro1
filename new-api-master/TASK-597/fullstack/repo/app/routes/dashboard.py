from datetime import datetime, timedelta

from flask import Blueprint, g, jsonify, render_template, request
from sqlalchemy import func

from ..decorators import login_required, permission_required
from ..extensions import db
from ..models import (
    AuditLog,
    Dispute,
    Location,
    Review,
    Trainee,
    TrainingNote,
    Transaction,
    User,
)
from ..permissions import has_permission
from ..services.audit_service import log_action
from ..services.dashboard_service import build_kpi

dashboard_bp = Blueprint("dashboard", __name__)


@dashboard_bp.get("/")
@login_required
@permission_required("dashboard.view")
def index():
    filters = _current_filters()
    try:
        kpi = build_kpi(filters, g.current_user)
    except ValueError as exc:
        return str(exc), 400
    locations = (
        Location.query.filter_by(site_id=g.current_user.site_id)
        .order_by(Location.name.asc())
        .all()
    )
    instructors = User.query.filter_by(
        site_id=g.current_user.site_id, role="Instructor", is_active=True
    ).all()
    categories = [
        row[0]
        for row in Transaction.query.with_entities(Transaction.category)
        .filter(Transaction.site_id == g.current_user.site_id)
        .filter(Transaction.category.isnot(None))
        .distinct()
        .order_by(Transaction.category.asc())
        .all()
    ]
    anomalies = _anomalies(g.current_user)
    if request.headers.get("HX-Request"):
        return render_template("dashboard/_kpi_cards.html", kpi=kpi, filters=filters)
    return render_template(
        "dashboard/index.html",
        kpi=kpi,
        filters=filters,
        locations=locations,
        instructors=instructors,
        categories=categories,
        anomalies=anomalies,
    )


@dashboard_bp.get("/api/kpi")
@login_required
@permission_required("dashboard.view")
def kpi_api():
    try:
        payload = build_kpi(request.args, g.current_user)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(payload)


@dashboard_bp.get("/drilldown/<metric>")
@login_required
@permission_required("dashboard.view")
def drilldown(metric):
    filters = _current_filters()
    try:
        rows, title = _drilldown_rows(metric, filters)
    except ValueError as exc:
        return str(exc), 400
    if rows is None:
        return "Not Found", 404
    return render_template(
        "dashboard/drilldown.html",
        title=title,
        metric=metric,
        rows=rows,
        filters=filters,
    )


def _current_filters():
    return {
        "start": request.args.get("start"),
        "end": request.args.get("end"),
        "location_id": request.args.get("location_id"),
        "instructor_id": request.args.get("instructor_id"),
        "category": request.args.get("category"),
    }


def _drilldown_rows(metric, filters):
    start_date = _parse_date_filter(filters.get("start"), "start")
    end_date = _parse_date_filter(filters.get("end"), "end")
    if start_date and end_date and start_date > end_date:
        raise ValueError("start cannot be later than end")
    location_id = _parse_int_filter(filters.get("location_id"), "location_id")
    instructor_id = _parse_int_filter(filters.get("instructor_id"), "instructor_id")
    category = (filters.get("category") or "").strip()

    if metric in {"income_total", "expense_total"}:
        q = Transaction.query.filter(
            Transaction.site_id == g.current_user.site_id,
            Transaction.status == "active",
        )
        q = q.filter(
            Transaction.tx_type == ("income" if metric == "income_total" else "expense")
        )
        if location_id:
            q = q.filter(Transaction.location_id == location_id)
        if category:
            q = q.filter(Transaction.category == category)
        if start_date:
            q = q.filter(Transaction.tx_date >= start_date)
        if end_date:
            q = q.filter(Transaction.tx_date <= end_date)
        rows = [
            {
                "id": t.id,
                "date": str(t.tx_date),
                "counterparty": t.payer_payee,
                "amount": t.amount,
                "status": t.status,
            }
            for t in q.order_by(Transaction.id.desc()).limit(300).all()
        ]
        return rows, "Income Details" if metric == "income_total" else "Expense Details"

    if metric in {
        "approval_turnaround_hours",
        "community_activity",
        "avg_score",
        "retention_rate",
        "retraining_rate",
    }:
        approved_reviews = _apply_review_filters(
            Review.query.filter(
                Review.site_id == g.current_user.site_id, Review.status == "approved"
            ),
            start_date,
            end_date,
            location_id,
            instructor_id,
        )

        if metric in {"community_activity", "avg_score"}:
            rows = [
                {
                    "id": r.id,
                    "trainee_id": r.trainee_id,
                    "instructor_id": r.instructor_id,
                    "overall_score": r.overall_score,
                    "created_at": str(r.created_at),
                }
                for r in approved_reviews.order_by(Review.id.desc()).limit(300).all()
            ]
            return rows, "Approved Review Details"

        if metric == "approval_turnaround_hours":
            resolved_reviews = _apply_review_filters(
                Review.query.filter(
                    Review.site_id == g.current_user.site_id,
                    Review.status.in_(["approved", "rejected", "hidden"]),
                ),
                start_date,
                end_date,
                location_id,
                instructor_id,
            )
            rows = []
            for review in resolved_reviews.order_by(Review.id.desc()).limit(300).all():
                if (
                    not review.updated_at
                    or not review.created_at
                    or review.updated_at < review.created_at
                ):
                    continue
                rows.append(
                    {
                        "id": review.id,
                        "trainee_id": review.trainee_id,
                        "instructor_id": review.instructor_id,
                        "status": review.status,
                        "created_at": str(review.created_at),
                        "updated_at": str(review.updated_at),
                        "turnaround_hours": round(
                            (review.updated_at - review.created_at).total_seconds()
                            / 3600,
                            2,
                        ),
                    }
                )
            return rows, "Approval Turnaround Details"

        threshold = 2 if metric == "retention_rate" else 3
        grouped = (
            approved_reviews.with_entities(
                Review.trainee_id, func.count(Review.id).label("review_count")
            )
            .group_by(Review.trainee_id)
            .all()
        )
        rows = [
            {"trainee_id": trainee_id, "review_count": review_count}
            for trainee_id, review_count in grouped
            if review_count >= threshold
        ]
        rows.sort(
            key=lambda item: (item["review_count"], item["trainee_id"]), reverse=True
        )
        title = (
            "Retention Details" if metric == "retention_rate" else "Retraining Details"
        )
        return rows[:300], title

    if metric == "dispute_rate":
        q = Dispute.query.filter(Dispute.site_id == g.current_user.site_id)
        if instructor_id or location_id:
            q = q.join(Review, Dispute.review_id == Review.id)
        if instructor_id:
            q = q.filter(Review.instructor_id == instructor_id)
        if location_id:
            q = q.join(Trainee, Review.trainee_id == Trainee.id).filter(
                Trainee.location_id == location_id
            )
        if start_date:
            q = q.filter(
                Dispute.created_at >= datetime.combine(start_date, datetime.min.time())
            )
        if end_date:
            q = q.filter(
                Dispute.created_at <= datetime.combine(end_date, datetime.max.time())
            )
        rows = [
            {
                "id": d.id,
                "review_id": d.review_id,
                "status": d.status,
                "statement": d.statement,
                "created_at": str(d.created_at),
            }
            for d in q.order_by(Dispute.id.desc()).limit(300).all()
        ]
        return rows, "Dispute Details"

    if metric == "coach_utilization":
        q = TrainingNote.query.filter(TrainingNote.site_id == g.current_user.site_id)
        if instructor_id:
            q = q.filter(TrainingNote.instructor_id == instructor_id)
        if location_id:
            q = q.join(Trainee, TrainingNote.trainee_id == Trainee.id).filter(
                Trainee.location_id == location_id
            )
        if start_date:
            q = q.filter(
                TrainingNote.created_at
                >= datetime.combine(start_date, datetime.min.time())
            )
        if end_date:
            q = q.filter(
                TrainingNote.created_at
                <= datetime.combine(end_date, datetime.max.time())
            )
        rows = [
            {
                "id": n.id,
                "trainee_id": n.trainee_id,
                "instructor_id": n.instructor_id,
                "type": n.note_type,
                "created_at": str(n.created_at),
            }
            for n in q.order_by(TrainingNote.id.desc()).limit(300).all()
        ]
        return rows, "Training Note Details"

    return None, None


def _parse_date_filter(raw_value, field_name):
    if raw_value in (None, ""):
        return None
    try:
        return datetime.strptime(raw_value, "%Y-%m-%d").date()
    except ValueError as exc:
        raise ValueError(f"Invalid {field_name}, expected YYYY-MM-DD") from exc


def _parse_int_filter(raw_value, field_name):
    if raw_value in (None, ""):
        return None
    try:
        value = int(raw_value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid {field_name}") from exc
    if value <= 0:
        raise ValueError(f"Invalid {field_name}")
    return value


def _apply_review_filters(q, start_date, end_date, location_id, instructor_id):
    if instructor_id:
        q = q.filter(Review.instructor_id == instructor_id)
    if location_id:
        q = q.join(Trainee, Review.trainee_id == Trainee.id).filter(
            Trainee.location_id == location_id
        )
    if start_date:
        q = q.filter(
            Review.created_at >= datetime.combine(start_date, datetime.min.time())
        )
    if end_date:
        q = q.filter(
            Review.created_at <= datetime.combine(end_date, datetime.max.time())
        )
    return q


def _anomalies(user):
    one_day = datetime.utcnow() - timedelta(days=1)
    failed_logins = AuditLog.query.filter(
        AuditLog.site_id == user.site_id,
        AuditLog.action == "login.invalid",
        AuditLog.created_at >= one_day,
    ).count()
    global_unknown_logins = None
    if has_permission(user, "audit.view"):
        global_unknown_logins = AuditLog.query.filter(
            AuditLog.site_id.is_(None),
            AuditLog.action == "login.invalid",
            AuditLog.created_at >= one_day,
        ).count()
    disputes_last_week = Dispute.query.filter(
        Dispute.site_id == user.site_id,
        Dispute.created_at >= datetime.utcnow() - timedelta(days=7),
    ).count()
    reviews_last_week = Review.query.filter(
        Review.site_id == user.site_id,
        Review.created_at >= datetime.utcnow() - timedelta(days=7),
    ).count()
    dispute_rate = (
        round((disputes_last_week / reviews_last_week) * 100, 2)
        if reviews_last_week
        else 0
    )
    _log_anomaly_if_needed(
        user,
        action="anomaly.login_fail_spike",
        triggered=failed_logins > 20,
        detail={"failed_logins_24h": failed_logins, "threshold": 20},
    )
    _log_anomaly_if_needed(
        user,
        action="anomaly.high_dispute_rate",
        triggered=dispute_rate > 20,
        detail={"dispute_rate_week": dispute_rate, "threshold": 20},
    )
    return {
        "login_fail_spike": failed_logins > 20,
        "high_dispute_rate": dispute_rate > 20,
        "failed_logins_24h": failed_logins,
        "global_unknown_logins_24h": global_unknown_logins,
        "dispute_rate_week": dispute_rate,
    }


def _log_anomaly_if_needed(user, action, triggered, detail):
    if not triggered:
        return
    recent_cutoff = datetime.utcnow() - timedelta(hours=1)
    already_logged = AuditLog.query.filter(
        AuditLog.site_id == user.site_id,
        AuditLog.action == action,
        AuditLog.created_at >= recent_cutoff,
    ).first()
    if already_logged:
        return
    log_action(user.id, action, "anomaly", detail)
    db.session.commit()
