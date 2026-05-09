import json

from flask import g, has_app_context

from ..extensions import db
from ..models import AuditLog, User
from ..security import get_client_ip


def log_action(*args):
    """
    Compatible with two call patterns:
    - log_action(action, category, detail)
    - log_action(actor_id, action, category, detail)
    """
    actor_id = (
        getattr(getattr(g, "current_user", None), "id", None)
        if has_app_context()
        else None
    )
    if len(args) == 3:
        action, category, detail = args
    elif len(args) == 4:
        actor_id, action, category, detail = args
    else:
        raise ValueError("Invalid number of arguments for log_action")

    current_user = getattr(g, "current_user", None) if has_app_context() else None
    site_id = getattr(current_user, "site_id", None)
    if site_id is None and actor_id is not None:
        actor = db.session.get(User, actor_id)
        site_id = getattr(actor, "site_id", None)

    entry = AuditLog(
        site_id=site_id,
        actor_id=actor_id,
        action=action,
        category=category,
        detail=json.dumps(detail, ensure_ascii=False)
        if isinstance(detail, dict)
        else str(detail),
        ip=get_client_ip(),
    )
    db.session.add(entry)
