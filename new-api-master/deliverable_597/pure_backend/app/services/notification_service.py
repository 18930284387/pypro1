from datetime import datetime, timedelta

from ..extensions import db
from ..models import EventSubscription, Notification, User
from .audit_service import log_action


EVENT_CATALOG = {
    "registration.approved": "Registration Approved",
    "registration.returned": "Registration Returned",
    "document.reviewed": "Document Reviewed",
    "dispute.assigned": "Dispute Assigned",
    "dispute.handled": "Dispute Handled",
    "report.generated": "Report Generated",
    "report.scheduled": "Report Scheduled",
    "task.updated": "Task Updated",
}

SUMMARY_EVENT_TYPE = "summary"


def list_event_catalog():
    return EVENT_CATALOG.copy()


def can_send_notification(user_id, limit_per_hour, site_id=None):
    start = datetime.utcnow() - timedelta(hours=1)
    query = Notification.query.filter(
        Notification.user_id == user_id,
        Notification.created_at >= start,
    )
    if site_id is not None:
        query = query.filter(Notification.site_id == site_id)
    count = query.count()
    return count < limit_per_hour


def is_event_enabled(user_id, event_type, site_id=None):
    sub = EventSubscription.query.filter_by(
        user_id=user_id, event_type=event_type, site_id=site_id
    ).first()
    if sub is None:
        return True
    return sub.is_enabled


def update_subscription(actor, target_user, event_type, enabled):
    if event_type not in EVENT_CATALOG:
        raise ValueError("Unknown event type")

    if actor and actor.site_id != target_user.site_id:
        raise ValueError("Forbidden")

    sub = EventSubscription.query.filter_by(
        user_id=target_user.id, event_type=event_type, site_id=target_user.site_id
    ).first()
    if sub is None:
        sub = EventSubscription(
            site_id=target_user.site_id,
            user_id=target_user.id,
            event_type=event_type,
            is_enabled=enabled,
        )
        db.session.add(sub)
    else:
        sub.is_enabled = enabled
    log_action(
        actor.id if actor else None,
        "notifications.subscription.update",
        "notifications",
        f"target={target_user.id}; event={event_type}; enabled={enabled}",
    )
    db.session.commit()
    return sub


def set_summary_mode(actor, target_user, enabled):
    if actor and actor.site_id != target_user.site_id:
        raise ValueError("Forbidden")
    target_user.notification_summary_mode = enabled
    db.session.add(target_user)
    log_action(
        actor.id if actor else None,
        "notifications.summary_mode.update",
        "notifications",
        f"target={target_user.id}; enabled={enabled}",
    )
    db.session.commit()
    return target_user


def push_notification(actor, user, event_type, title, content, limit_per_hour):
    if event_type != SUMMARY_EVENT_TYPE and not is_event_enabled(
        user.id, event_type, user.site_id
    ):
        return None

    if getattr(user, "notification_summary_mode", False):
        start = datetime.utcnow() - timedelta(hours=1)
        summary = Notification.query.filter(
            Notification.site_id == user.site_id,
            Notification.user_id == user.id,
            Notification.event_type == SUMMARY_EVENT_TYPE,
            Notification.created_at >= start,
        ).first()
        if summary:
            summary.content = f"{summary.content}\n- {event_type}: {title}"
            summary.updated_by_id = actor.id if actor else None
            db.session.commit()
            return summary

        if not can_send_notification(user.id, limit_per_hour, site_id=user.site_id):
            return None

        summary_title = "Hourly Notification Summary"
        summary_content = f"- {event_type}: {title}"
        summary_message = Notification(
            site_id=user.site_id,
            user_id=user.id,
            event_type=SUMMARY_EVENT_TYPE,
            title=summary_title,
            content=summary_content,
            created_by_id=actor.id if actor else None,
            updated_by_id=actor.id if actor else None,
        )
        db.session.add(summary_message)
        log_action(
            actor.id if actor else None,
            "notifications.push",
            "notifications",
            f"target={user.id}; event={SUMMARY_EVENT_TYPE}",
        )
        db.session.commit()
        return summary_message

    if not can_send_notification(user.id, limit_per_hour, site_id=user.site_id):
        return None
    message = Notification(
        site_id=user.site_id,
        user_id=user.id,
        event_type=event_type,
        title=title,
        content=content,
        created_by_id=actor.id if actor else None,
        updated_by_id=actor.id if actor else None,
    )
    db.session.add(message)
    log_action(
        actor.id if actor else None,
        "notifications.push",
        "notifications",
        f"target={user.id}; event={event_type}",
    )
    db.session.commit()
    return message


def broadcast_notification(
    actor,
    event_type,
    title,
    content,
    roles=None,
    user_ids=None,
    exclude_user_id=None,
    limit_per_hour=5,
):
    query = User.query.filter_by(is_active=True)
    if actor:
        query = query.filter_by(site_id=actor.site_id)
    if roles:
        query = query.filter(User.role.in_(roles))
    if user_ids:
        query = query.filter(User.id.in_(user_ids))

    delivered = 0
    for user in query.all():
        if exclude_user_id and user.id == exclude_user_id:
            continue
        sent = push_notification(
            actor, user, event_type, title, content, limit_per_hour=limit_per_hour
        )
        if sent:
            delivered += 1
    return delivered
