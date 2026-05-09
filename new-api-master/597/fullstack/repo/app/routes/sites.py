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
from ..models import Location, Site, User
from ..services.audit_service import log_action
from ..services.auth_service import validate_password_rule

sites_bp = Blueprint("sites", __name__, url_prefix="/sites")


@sites_bp.get("")
@login_required
@permission_required("users.manage")
def list_sites():
    if g.current_user.site_id != current_app.config["GLOBAL_GOVERNANCE_SITE_ID"]:
        return "Forbidden", 403
    sites = Site.query.order_by(Site.id.asc()).all()
    return render_template("sites/list.html", sites=sites)


@sites_bp.post("")
@login_required
@permission_required("users.manage")
def create_site():
    if g.current_user.site_id != current_app.config["GLOBAL_GOVERNANCE_SITE_ID"]:
        return "Forbidden", 403
    name = (request.form.get("name") or "").strip()
    admin_username = (request.form.get("admin_username") or "").strip()
    admin_password = request.form.get("admin_password") or ""

    if not name or not admin_username or not admin_password:
        flash("Site name, admin username and admin password are required.", "error")
        return redirect(url_for("sites.list_sites"))
    if not validate_password_rule(admin_password):
        flash(
            "Admin password must be >= 12 chars and include number + symbol.", "error"
        )
        return redirect(url_for("sites.list_sites"))
    if User.query.filter_by(username=admin_username).first():
        flash("Admin username already exists.", "error")
        return redirect(url_for("sites.list_sites"))
    if Site.query.filter_by(name=name).first():
        flash("Site name already exists.", "error")
        return redirect(url_for("sites.list_sites"))

    site = Site(name=name)
    db.session.add(site)
    db.session.flush()

    admin = User(
        site_id=site.id,
        username=admin_username,
        full_name=f"{name} Admin",
        role="Admin",
        is_active=True,
        created_by_id=g.current_user.id,
        updated_by_id=g.current_user.id,
    )
    admin.set_password(admin_password)
    db.session.add(admin)
    for loc_name in ("North Campus", "South Campus", "West Campus"):
        db.session.add(Location(site_id=site.id, name=loc_name))
    log_action(
        g.current_user.id,
        "sites.create",
        "system",
        f"site={site.id}; admin={admin.username}",
    )
    db.session.commit()
    flash("Site created successfully.", "success")
    return redirect(url_for("sites.list_sites"))
