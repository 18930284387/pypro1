from pathlib import Path
from datetime import datetime

from flask import (
    Blueprint,
    abort,
    current_app,
    g,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)

from ..decorators import login_required, permission_required
from ..extensions import db
from ..models import ReportSchedule
from ..permissions import has_permission
from ..services.audit_service import log_action
from ..services.export_service import generate_reviews_csv, generate_transactions_csv
from ..services.export_service import run_due_report_schedules
from ..services.notification_service import broadcast_notification
from ..services.task_service import create_task_from_event

exports_bp = Blueprint("exports", __name__, url_prefix="/exports")


@exports_bp.get("")
@login_required
@permission_required("exports.access")
def center():
    export_dir = (
        Path(current_app.config["EXPORT_DIR"]) / f"site_{g.current_user.site_id}"
    )
    export_dir.mkdir(parents=True, exist_ok=True)
    files = sorted(
        [
            p.name
            for p in export_dir.iterdir()
            if p.is_file() and _can_access_export(g.current_user, p.name)
        ],
        reverse=True,
    )
    schedules = (
        ReportSchedule.query.filter_by(site_id=g.current_user.site_id)
        .order_by(ReportSchedule.id.desc())
        .limit(100)
        .all()
    )
    return render_template("exports/center.html", files=files, schedules=schedules)


@exports_bp.post("/generate/transactions")
@login_required
@permission_required("finance.view")
def generate_transactions():
    name = generate_transactions_csv(g.current_user)
    broadcast_notification(
        g.current_user,
        "report.generated",
        "Financial report generated",
        f"A transaction export file has been generated: {name}",
        limit_per_hour=current_app.config["NOTIFICATION_LIMIT_PER_HOUR"],
    )
    create_task_from_event(
        g.current_user,
        "Validate transaction export report",
        f"New transaction report {name} is ready. Please complete spot checks.",
        "report.generated",
        f"export:{name}",
        priority="medium",
    )
    return redirect(url_for("exports.center"))


@exports_bp.post("/generate/reviews")
@login_required
@permission_required("reviews.view_all")
def generate_reviews():
    name = generate_reviews_csv(g.current_user)
    broadcast_notification(
        g.current_user,
        "report.generated",
        "Reputation report generated",
        f"A review export file has been generated: {name}",
        limit_per_hour=current_app.config["NOTIFICATION_LIMIT_PER_HOUR"],
    )
    create_task_from_event(
        g.current_user,
        "Validate review export report",
        f"New review report {name} is ready. Please complete spot checks.",
        "report.generated",
        f"export:{name}",
        priority="medium",
    )
    return redirect(url_for("exports.center"))


@exports_bp.get("/download/<path:filename>")
@login_required
@permission_required("exports.access")
def download(filename):
    if ".." in filename or filename.startswith("/") or filename.startswith("\\"):
        abort(400)
    if not _can_access_export(g.current_user, filename):
        abort(403)
    export_dir = (
        Path(current_app.config["EXPORT_DIR"]) / f"site_{g.current_user.site_id}"
    )
    full = export_dir / filename
    if not full.exists() or not full.is_file():
        abort(404)
    return send_from_directory(export_dir, filename, as_attachment=True)


@exports_bp.post("/schedules")
@login_required
@permission_required("exports.schedule.manage")
def create_schedule():
    report_type = (request.form.get("report_type") or "").strip()
    frequency = (request.form.get("frequency") or "").strip()
    if report_type not in {"transactions", "reviews"}:
        abort(400)
    if frequency not in {"daily", "weekly", "monthly"}:
        abort(400)
    schedule = ReportSchedule(
        site_id=g.current_user.site_id,
        report_type=report_type,
        frequency=frequency,
        next_run_at=datetime.utcnow(),
        is_enabled=True,
        created_by_id=g.current_user.id,
        updated_by_id=g.current_user.id,
    )
    db.session.add(schedule)
    db.session.flush()
    log_action(
        g.current_user.id,
        "reports.schedule.create",
        "exports",
        f"schedule={schedule.id}; type={report_type}; frequency={frequency}",
    )
    db.session.commit()
    broadcast_notification(
        g.current_user,
        "report.scheduled",
        "Report schedule created",
        f"Schedule #{schedule.id}: {report_type} ({frequency})",
        roles=["Admin", "Staff", "Auditor"],
        limit_per_hour=current_app.config["NOTIFICATION_LIMIT_PER_HOUR"],
    )
    return redirect(url_for("exports.center"))


@exports_bp.post("/schedules/run-due")
@login_required
@permission_required("exports.schedule.manage")
def run_due_schedules_route():
    run_due_report_schedules(actor=g.current_user)
    return redirect(url_for("exports.center"))


def _can_access_export(user, filename):
    if not filename.lower().endswith(".csv"):
        return False
    if filename.startswith("transactions_"):
        return has_permission(user, "exports.transactions.download")
    if filename.startswith("reviews_"):
        return has_permission(user, "exports.reviews.download")
    return False
