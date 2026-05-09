from flask import (
    Blueprint,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    url_for,
)

from ..decorators import login_required, permission_required
from ..extensions import db
from ..models import EventSubscription, Notification, User
from ..services.audit_service import log_action
from ..services.notification_service import (
    list_event_catalog,
    push_notification,
    set_summary_mode,
    update_subscription,
)

notifications_bp = Blueprint("notifications", __name__, url_prefix="/notifications")


@notifications_bp.get("")
@login_required
def center():
    items = (
        Notification.query.filter_by(
            site_id=g.current_user.site_id, user_id=g.current_user.id
        )
        .order_by(Notification.id.desc())
        .limit(200)
        .all()
    )
    event_catalog = list_event_catalog()
    subs = {
        s.event_type: s.is_enabled
        for s in EventSubscription.query.filter_by(
            site_id=g.current_user.site_id, user_id=g.current_user.id
        ).all()
    }
    return render_template(
        "notifications/list.html",
        items=items,
        event_catalog=event_catalog,
        subscriptions=subs,
    )


@notifications_bp.post("/mark-read/<int:item_id>")
@login_required
def mark_read(item_id):
    item = db.session.get(Notification, item_id)
    if (
        item
        and item.site_id == g.current_user.site_id
        and item.user_id == g.current_user.id
    ):
        item.is_read = True
        db.session.commit()
    return redirect(url_for("notifications.center"))


@notifications_bp.post("/demo-send")
@login_required
@permission_required("notifications.manage")
def demo_send():
    try:
        target = db.session.get(User, int(request.form["user_id"]))
    except (TypeError, ValueError) as exc:
        current_app.logger.warning(
            "route_error action=notifications.demo_send site_id=%s user_id=%s error=%s",
            getattr(g.current_user, "site_id", None),
            getattr(g.current_user, "id", None),
            str(exc),
        )
        flash("Invalid target user.", "error")
        return redirect(url_for("notifications.center"))

    if not target or target.site_id != g.current_user.site_id:
        flash("Target user not found.", "error")
        return redirect(url_for("notifications.center"))

    reason = (request.form.get("reason") or "").strip()
    if not reason:
        flash("Reason is required when sending internal notifications.", "error")
        return redirect(url_for("notifications.center"))

    event_type = request.form.get("event_type", "report.generated")
    push_notification(
        g.current_user,
        target,
        event_type,
        request.form.get("title", "System Event"),
        request.form.get("content", "new task"),
        limit_per_hour=current_app.config["NOTIFICATION_LIMIT_PER_HOUR"],
    )
    log_action(
        g.current_user.id,
        "notifications.demo_send",
        "notifications",
        f"target={target.id}; event={event_type}; reason={reason}",
    )
    db.session.commit()
    return redirect(url_for("notifications.center"))


@notifications_bp.post("/subscriptions")
@login_required
def update_my_subscription():
    event_type = (request.form.get("event_type") or "").strip()
    if not event_type:
        return "Bad Request", 400
    enabled = request.form.get("enabled") == "on"
    try:
        update_subscription(g.current_user, g.current_user, event_type, enabled)
    except ValueError as exc:
        flash(str(exc), "error")
        return "Bad Request", 400
    return redirect(url_for("notifications.center"))


@notifications_bp.post("/summary-mode")
@login_required
def update_summary_mode():
    enabled = request.form.get("enabled") == "on"
    set_summary_mode(g.current_user, g.current_user, enabled)
    return redirect(url_for("notifications.center"))
