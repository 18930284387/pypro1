from datetime import datetime, timedelta

from sqlalchemy import func

from ..models import Dispute, Review, Trainee, TrainingNote, Transaction


def build_kpi(filters, user):
    start = _parse_date(filters.get("start"), "start")
    end = _parse_date(filters.get("end"), "end")
    if start and end and start > end:
        raise ValueError("start cannot be later than end")

    location_id = _parse_int(filters.get("location_id"), "location_id")
    instructor_id = _parse_int(filters.get("instructor_id"), "instructor_id")
    category = (filters.get("category") or "").strip()

    tx_query = Transaction.query.filter(Transaction.site_id == user.site_id)
    review_query = Review.query.filter(Review.site_id == user.site_id)
    note_query = TrainingNote.query.filter(TrainingNote.site_id == user.site_id)

    if start:
        tx_query = tx_query.filter(Transaction.tx_date >= start)
        review_query = review_query.filter(
            Review.created_at >= datetime.combine(start, datetime.min.time())
        )
        note_query = note_query.filter(
            TrainingNote.created_at >= datetime.combine(start, datetime.min.time())
        )
    if end:
        tx_query = tx_query.filter(Transaction.tx_date <= end)
        review_query = review_query.filter(
            Review.created_at <= datetime.combine(end, datetime.max.time())
        )
        note_query = note_query.filter(
            TrainingNote.created_at <= datetime.combine(end, datetime.max.time())
        )
    if location_id:
        tx_query = tx_query.filter(Transaction.location_id == location_id)
        review_query = review_query.join(
            Trainee, Review.trainee_id == Trainee.id
        ).filter(Trainee.location_id == location_id)
        note_query = note_query.join(
            Trainee, TrainingNote.trainee_id == Trainee.id
        ).filter(Trainee.location_id == location_id)
    if instructor_id:
        review_query = review_query.filter(Review.instructor_id == instructor_id)
        note_query = note_query.filter(TrainingNote.instructor_id == instructor_id)
    if category:
        tx_query = tx_query.filter(Transaction.category == category)

    approved_reviews = review_query.filter(Review.status == "approved")
    avg_score = (
        approved_reviews.with_entities(func.avg(Review.overall_score)).scalar() or 0
    )

    resolved_reviews = review_query.filter(
        Review.status.in_(["approved", "rejected", "hidden"])
    )
    turnaround_hours = [
        (r.updated_at - r.created_at).total_seconds() / 3600
        for r in resolved_reviews.all()
        if r.updated_at and r.created_at and r.updated_at >= r.created_at
    ]
    approval_turnaround_hours = (
        round(sum(turnaround_hours) / len(turnaround_hours), 2)
        if turnaround_hours
        else 0
    )

    total_trainees_query = Trainee.query.filter(Trainee.site_id == user.site_id)
    if location_id:
        total_trainees_query = total_trainees_query.filter(
            Trainee.location_id == location_id
        )
    if instructor_id:
        total_trainees_query = total_trainees_query.filter(
            Trainee.instructor_id == instructor_id
        )
    total_trainees = total_trainees_query.count()

    active_trainee_count = (
        note_query.with_entities(
            func.count(func.distinct(TrainingNote.trainee_id))
        ).scalar()
        or 0
    )
    coach_utilization = round(active_trainee_count / max(1, total_trainees) * 100, 2)

    review_group = (
        approved_reviews.with_entities(Review.trainee_id, func.count(Review.id))
        .group_by(Review.trainee_id)
        .all()
    )
    reviewed_trainee_count = len(review_group)
    retained_count = sum(1 for _, c in review_group if c >= 2)
    retraining_count = sum(1 for _, c in review_group if c >= 3)
    retention_rate = round(retained_count / max(1, reviewed_trainee_count) * 100, 2)
    retraining_rate = round(retraining_count / max(1, reviewed_trainee_count) * 100, 2)

    dispute_query = Dispute.query.filter(
        Dispute.site_id == user.site_id,
        Dispute.created_at >= datetime.utcnow() - timedelta(days=30),
    )
    if instructor_id or location_id:
        dispute_query = dispute_query.join(Review, Dispute.review_id == Review.id)
    if instructor_id:
        dispute_query = dispute_query.filter(Review.instructor_id == instructor_id)
    if location_id:
        dispute_query = dispute_query.join(
            Trainee, Review.trainee_id == Trainee.id
        ).filter(Trainee.location_id == location_id)
    dispute_count = dispute_query.count()

    return {
        "approval_turnaround_hours": approval_turnaround_hours,
        "coach_utilization": coach_utilization,
        "retention_rate": retention_rate,
        "retraining_rate": retraining_rate,
        "community_activity": approved_reviews.count(),
        "avg_score": round(float(avg_score), 2),
        "dispute_rate": round(
            dispute_count / max(1, approved_reviews.count()) * 100, 2
        ),
        "income_total": float(
            round(
                sum(
                    t.amount
                    for t in tx_query.filter(
                        Transaction.tx_type == "income", Transaction.status == "active"
                    )
                ),
                2,
            )
        ),
        "expense_total": float(
            round(
                sum(
                    t.amount
                    for t in tx_query.filter(
                        Transaction.tx_type == "expense", Transaction.status == "active"
                    )
                ),
                2,
            )
        ),
    }


def _parse_date(raw_value, field_name):
    if raw_value in (None, ""):
        return None
    try:
        return datetime.strptime(raw_value, "%Y-%m-%d").date()
    except ValueError as exc:
        raise ValueError(f"Invalid {field_name}, expected YYYY-MM-DD") from exc


def _parse_int(raw_value, field_name):
    if raw_value in (None, ""):
        return None
    try:
        value = int(raw_value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid {field_name}") from exc
    if value <= 0:
        raise ValueError(f"Invalid {field_name}")
    return value
