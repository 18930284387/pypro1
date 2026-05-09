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
from sqlalchemy.exc import IntegrityError

from ..decorators import login_required, permission_required
from ..extensions import db
from ..models import User
from ..permissions import ALLOWED_ROLES, is_valid_role
from ..services.auth_service import force_reset_password, validate_password_rule
from ..services.audit_service import log_action
from ..services.notification_service import push_notification
from ..services.task_service import create_task_from_event

users_bp = Blueprint("users", __name__, url_prefix="/users")


@users_bp.get("")
@login_required
@permission_required("users.manage")
def list_users():
    users = (
        User.query.filter_by(site_id=g.current_user.site_id)
        .order_by(User.id.desc())
        .all()
    )
    return render_template("users/list.html", users=users)


@users_bp.get("/new")
@login_required
@permission_required("users.manage")
def new_user_form():
    return render_template("users/form.html", user=None)


@users_bp.post("")
@login_required
@permission_required("users.manage")
def create_user():
    password = request.form.get("password", "")
    if not validate_password_rule(password):
        flash("Password must be >= 12 chars and include number + symbol", "error")
        return render_template("users/form.html", user=None), 400

    username = (request.form.get("username") or "").strip()
    full_name = (request.form.get("full_name") or "").strip()
    role = (request.form.get("role") or "").strip()
    if not username or not full_name:
        flash("Username and full name are required.", "error")
        return render_template("users/form.html", user=None), 400
    if not is_valid_role(role):
        flash(f"Invalid role. Allowed roles: {', '.join(ALLOWED_ROLES)}", "error")
        return render_template("users/form.html", user=None), 400
    if User.query.filter_by(username=username).first():
        flash("Username already exists.", "error")
        return render_template("users/form.html", user=None), 400

    user = User(
        site_id=g.current_user.site_id,
        username=username,
        full_name=full_name,
        role=role,
        is_active=True,
        created_by_id=g.current_user.id,
        updated_by_id=g.current_user.id,
    )
    user.set_password(password)
    db.session.add(user)
    log_action(g.current_user.id, "users.create", "users", f"target={user.username}")
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash("Username already exists.", "error")
        return render_template("users/form.html", user=None), 400

    push_notification(
        g.current_user,
        user,
        "registration.approved",
        "Account approved",
        "Your system account is now active. Sign in with the initial password and change it afterward.",
        limit_per_hour=current_app.config["NOTIFICATION_LIMIT_PER_HOUR"],
    )
    create_task_from_event(
        g.current_user,
        "Complete first login and password update",
        f"New account {user.username} has been approved. Please change your password after the first login.",
        "registration.approved",
        f"user:{user.id}",
        assignee_id=user.id,
        priority="medium",
    )
    return redirect(url_for("users.list_users"))


@users_bp.get("/<int:user_id>/edit")
@login_required
@permission_required("users.manage")
def edit_user_form(user_id):
    user = db.session.get(User, user_id)
    if not user or user.site_id != g.current_user.site_id:
        return "Not Found", 404
    return render_template("users/form.html", user=user)


@users_bp.post("/<int:user_id>")
@login_required
@permission_required("users.manage")
def update_user(user_id):
    user = db.session.get(User, user_id)
    if not user or user.site_id != g.current_user.site_id:
        return "Not Found", 404

    full_name = (request.form.get("full_name") or "").strip()
    role = (request.form.get("role") or "").strip()
    if not full_name:
        flash("Full name is required.", "error")
        return render_template("users/form.html", user=user), 400
    if not is_valid_role(role):
        flash(f"Invalid role. Allowed roles: {', '.join(ALLOWED_ROLES)}", "error")
        return render_template("users/form.html", user=user), 400

    user.full_name = full_name
    user.role = role
    user.is_active = request.form.get("is_active") == "on"
    user.updated_by_id = g.current_user.id
    log_action(g.current_user.id, "users.update", "users", f"target={user.username}")
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash("Failed to update user due to data conflict.", "error")
        return render_template("users/form.html", user=user), 400
    return redirect(url_for("users.list_users"))


@users_bp.post("/<int:user_id>/blacklist")
@login_required
@permission_required("users.manage")
def toggle_blacklist(user_id):
    user = db.session.get(User, user_id)
    if not user or user.site_id != g.current_user.site_id:
        return "Not Found", 404

    target_state = request.form.get("action") == "blacklist"
    reason = (request.form.get("reason") or "").strip()
    if not reason:
        flash("Please provide a reason for blacklist changes.", "error")
        return redirect(url_for("users.list_users"))

    if user.id == g.current_user.id and target_state:
        flash("You cannot blacklist your own account.", "error")
        return redirect(url_for("users.list_users"))

    user.is_blacklisted = target_state
    user.updated_by_id = g.current_user.id
    log_action(
        g.current_user.id,
        "users.blacklist" if target_state else "users.unblacklist",
        "users",
        f"target={user.username}; reason={reason}",
    )
    db.session.commit()
    flash("Blacklist status updated.", "success")
    return redirect(url_for("users.list_users"))


@users_bp.post("/<int:user_id>/force-reset")
@login_required
@permission_required("users.force_reset_password")
def admin_force_reset(user_id):
    user = db.session.get(User, user_id)
    if not user or user.site_id != g.current_user.site_id:
        return "Not Found", 404
    try:
        force_reset_password(g.current_user, user, request.form["new_password"])
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(url_for("users.edit_user_form", user_id=user_id))
