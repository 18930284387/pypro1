from datetime import datetime, timedelta

from flask import Blueprint, g, render_template

from ..decorators import login_required, permission_required
from ..models import AuditLog

audit_bp = Blueprint("audit", __name__, url_prefix="/audit")


@audit_bp.get("")
@login_required
@permission_required("audit.view")
def index():
    window = datetime.utcnow() - timedelta(hours=24)
    logs = (
        AuditLog.query.filter_by(site_id=g.current_user.site_id)
        .order_by(AuditLog.id.desc())
        .limit(300)
        .all()
    )
    login_failures = AuditLog.query.filter(
        AuditLog.site_id == g.current_user.site_id,
        AuditLog.category == "security",
        AuditLog.action == "login.invalid",
        AuditLog.created_at >= window,
    ).count()
    global_unknown_login_failures = AuditLog.query.filter(
        AuditLog.site_id.is_(None),
        AuditLog.category == "security",
        AuditLog.action == "login.invalid",
        AuditLog.created_at >= window,
    ).count()
    return render_template(
        "audit/list.html",
        logs=logs,
        login_failures=login_failures,
        global_unknown_login_failures=global_unknown_login_failures,
    )
