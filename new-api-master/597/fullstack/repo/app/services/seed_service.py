from flask import current_app

from ..extensions import db
from ..models import Location, ReviewDimension, Site, User
from .auth_service import validate_password_rule


def seed_base_data():
    if not db.session.get(Site, 1):
        db.session.add(Site(id=1, name="Default Site"))

    for name in ["North Campus", "South Campus", "West Campus"]:
        exists = Location.query.filter_by(site_id=1, name=name).first()
        if not exists:
            db.session.add(Location(name=name, site_id=1))

    if ReviewDimension.query.count() == 0:
        db.session.add(ReviewDimension(key="professionalism", label="Professionalism"))
        db.session.add(ReviewDimension(key="punctuality", label="Punctuality"))
        db.session.add(
            ReviewDimension(key="vehicle_condition", label="Vehicle Condition")
        )
        db.session.add(ReviewDimension(key="overall_score", label="Overall Score"))

    if User.query.filter_by(role="Admin").count() == 0:
        username = (
            current_app.config.get("BOOTSTRAP_ADMIN_USERNAME") or "admin"
        ).strip()
        full_name = (
            current_app.config.get("BOOTSTRAP_ADMIN_FULL_NAME") or "System Admin"
        ).strip()
        password = current_app.config.get("BOOTSTRAP_ADMIN_PASSWORD")
        if not password:
            raise ValueError("BOOTSTRAP_ADMIN_PASSWORD is required")

        if not validate_password_rule(password):
            raise ValueError(
                "Bootstrap admin password does not satisfy password policy"
            )

        existing = User.query.filter_by(username=username).first()
        if existing and existing.role != "Admin":
            raise ValueError(
                "BOOTSTRAP_ADMIN_USERNAME already exists with non-admin role"
            )

        if existing is None:
            admin = User(
                site_id=1,
                username=username,
                full_name=full_name,
                role="Admin",
                is_active=True,
            )
            admin.set_password(password)
            db.session.add(admin)

    db.session.commit()
