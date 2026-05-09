import re
from datetime import datetime, timedelta

from flask import current_app

from ..extensions import db
from ..models import User
from .audit_service import log_action


PASSWORD_RULE = re.compile(r"^(?=.*\d)(?=.*[^A-Za-z0-9]).{12,}$")


def validate_password_rule(password):
    return bool(PASSWORD_RULE.match(password or ""))


def authenticate(username, password, ip="-"):
    user = User.query.filter_by(username=username).first()
    if not user:
        log_action(
            None, "login.invalid", "security", f"unknown user={username}; ip={ip}"
        )
        db.session.commit()
        return None, "invalid_credentials"

    now = datetime.utcnow()
    if user.lock_until and user.lock_until > now:
        log_action(user.id, "login.denied", "security", f"locked; ip={ip}")
        db.session.commit()
        return None, "locked"

    if not user.is_active:
        log_action(user.id, "login.denied", "security", f"inactive; ip={ip}")
        db.session.commit()
        return None, "inactive"

    if user.is_blacklisted:
        log_action(user.id, "login.denied", "security", f"blacklisted; ip={ip}")
        db.session.commit()
        return None, "blacklisted"

    if not getattr(user, "site_id", None):
        log_action(user.id, "login.denied", "security", f"missing site; ip={ip}")
        db.session.commit()
        return None, "inactive"

    if not user.check_password(password):
        user.failed_login_count += 1
        log_action(user.id, "login.invalid", "security", f"wrong password; ip={ip}")
        if user.failed_login_count >= current_app.config["LOGIN_MAX_FAILS"]:
            user.lock_until = now + timedelta(
                minutes=current_app.config["LOGIN_LOCK_MINUTES"]
            )
            log_action(
                user.id,
                "login.locked",
                "security",
                f"lock until {user.lock_until.isoformat()}",
            )
        db.session.commit()
        return None, "invalid_credentials"

    user.failed_login_count = 0
    user.lock_until = None
    user.last_login_at = now
    db.session.commit()
    log_action(user.id, "login.success", "security", f"ip={ip}")
    db.session.commit()
    return user, None


def force_reset_password(operator, target_user, new_password):
    if target_user is None:
        raise ValueError("Target user not found")
    if not validate_password_rule(new_password):
        raise ValueError("Password must be >= 12 chars and include number + symbol")
    target_user.set_password(new_password)
    target_user.failed_login_count = 0
    target_user.lock_until = None
    db.session.add(target_user)
    log_action(
        operator.id,
        "users.force_reset_password",
        "users",
        f"target={target_user.username}",
    )
    db.session.commit()
