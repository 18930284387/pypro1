import csv
import io
from datetime import datetime, timedelta
from pathlib import Path

from flask import current_app

from ..extensions import db
from ..models import ReportSchedule, Review, Transaction
from .audit_service import log_action


CSV_FORMULA_PREFIXES = ("=", "+", "-", "@")
TRANSACTION_HEADERS = [
    "id",
    "tx_type",
    "payer_payee",
    "amount",
    "tx_date",
    "location_id",
    "payment_method",
    "status",
]
REVIEW_HEADERS = [
    "id",
    "trainee_id",
    "instructor_id",
    "overall_score",
    "status",
    "created_at",
]


def _sanitize_csv_cell(value):
    text = "" if value is None else str(value)
    if text.startswith(CSV_FORMULA_PREFIXES):
        return "'" + text
    return text


def _render_csv(headers, rows):
    output = io.StringIO(newline="")
    writer = csv.writer(output, quoting=csv.QUOTE_MINIMAL)
    writer.writerow(headers)
    for row in rows:
        writer.writerow([_sanitize_csv_cell(value) for value in row])
    return output.getvalue()


def transactions_csv_content(rows):
    return _render_csv(
        TRANSACTION_HEADERS,
        [
            [
                tx.id,
                tx.tx_type,
                tx.payer_payee,
                tx.amount,
                tx.tx_date,
                tx.location_id,
                tx.payment_method,
                tx.status,
            ]
            for tx in rows
        ],
    )


def reviews_csv_content(rows):
    return _render_csv(
        REVIEW_HEADERS,
        [
            [
                review.id,
                review.trainee_id,
                review.instructor_id,
                review.overall_score,
                review.status,
                review.created_at,
            ]
            for review in rows
        ],
    )


def generate_transactions_csv(actor):
    export_dir = Path(current_app.config["EXPORT_DIR"]) / f"site_{actor.site_id}"
    export_dir.mkdir(parents=True, exist_ok=True)
    name = f"transactions_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.csv"
    target = export_dir / name

    rows = (
        Transaction.query.filter_by(site_id=actor.site_id)
        .order_by(Transaction.id.desc())
        .all()
    )
    target.write_text(transactions_csv_content(rows), encoding="utf-8")
    return name


def generate_reviews_csv(actor):
    export_dir = Path(current_app.config["EXPORT_DIR"]) / f"site_{actor.site_id}"
    export_dir.mkdir(parents=True, exist_ok=True)
    name = f"reviews_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.csv"
    target = export_dir / name

    rows = (
        Review.query.filter_by(site_id=actor.site_id).order_by(Review.id.desc()).all()
    )
    target.write_text(reviews_csv_content(rows), encoding="utf-8")
    return name


def run_due_report_schedules(actor=None, now=None):
    now = now or datetime.utcnow()
    if actor is None:
        return []

    due = (
        ReportSchedule.query.filter(
            ReportSchedule.site_id == actor.site_id,
            ReportSchedule.is_enabled.is_(True),
            ReportSchedule.next_run_at <= now,
        )
        .order_by(ReportSchedule.id.asc())
        .all()
    )
    generated = []
    for schedule in due:
        if schedule.report_type == "transactions":
            name = generate_transactions_csv(actor)
        elif schedule.report_type == "reviews":
            name = generate_reviews_csv(actor)
        else:
            continue
        generated.append({"schedule_id": schedule.id, "file": name})
        schedule.next_run_at = _next_run(schedule.next_run_at, schedule.frequency)
        schedule.updated_by_id = actor.id if actor else None
        db.session.add(schedule)
        log_action(
            actor.id if actor else None,
            "reports.schedule.run",
            "exports",
            f"schedule={schedule.id}; type={schedule.report_type}; file={name}",
        )
    db.session.commit()
    return generated


def _next_run(anchor, frequency):
    if frequency == "daily":
        return anchor + timedelta(days=1)
    if frequency == "weekly":
        return anchor + timedelta(days=7)
    if frequency == "monthly":
        return anchor + timedelta(days=30)
    raise ValueError("invalid schedule frequency")
