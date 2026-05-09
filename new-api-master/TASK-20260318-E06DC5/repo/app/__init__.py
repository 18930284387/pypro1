from pathlib import Path

from flask import Flask

from .config import Config
from .extensions import csrf, db, migrate
from .immutability import ensure_append_only_triggers
from .routes.audit import audit_bp
from .routes.auth import auth_bp
from .routes.dashboard import dashboard_bp
from .routes.exports import exports_bp
from .routes.files import files_bp
from .routes.finance import finance_bp
from .routes.notifications import notifications_bp
from .routes.reviews import reviews_bp
from .routes.sites import sites_bp
from .routes.system import system_bp
from .routes.tasks import tasks_bp
from .routes.trainees import trainees_bp
from .routes.users import users_bp
from .security import init_security_hooks


def create_app(config_class=Config):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_class)

    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    _require_secure_secret_key(app)
    _require_secure_bootstrap_credentials(app)

    app.config["UPLOAD_DIR"].mkdir(parents=True, exist_ok=True)
    app.config["EXPORT_DIR"].mkdir(parents=True, exist_ok=True)

    base = Path(app.root_path).parent
    (base / "instance").mkdir(exist_ok=True)
    (base / "instance" / "uploads").mkdir(parents=True, exist_ok=True)
    (base / "instance" / "exports").mkdir(parents=True, exist_ok=True)

    db.init_app(app)
    migrate.init_app(app, db)
    csrf.init_app(app)

    with app.app_context():
        from . import models  # noqa: F401

        ensure_append_only_triggers()

    init_security_hooks(app)

    app.register_blueprint(auth_bp)
    app.register_blueprint(users_bp)
    app.register_blueprint(sites_bp)
    app.register_blueprint(trainees_bp)
    app.register_blueprint(finance_bp)
    app.register_blueprint(files_bp)
    app.register_blueprint(exports_bp)
    app.register_blueprint(notifications_bp)
    app.register_blueprint(tasks_bp)
    app.register_blueprint(reviews_bp)
    app.register_blueprint(audit_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(system_bp)

    return app


def _require_secure_secret_key(app):
    secret_key = (app.config.get("SECRET_KEY") or "").strip()
    if not secret_key:
        raise RuntimeError("SECRET_KEY environment variable is required")
    if app.config.get("TESTING"):
        return
    weak_keys = {
        "dev",
        "development",
        "test",
        "test-secret",
        "secret",
        "changeme",
        "change-this-secret-key-0123456789-abcdef",
    }
    if len(secret_key) < 32 or secret_key.lower() in weak_keys:
        raise RuntimeError("SECRET_KEY is too weak")


def _require_secure_bootstrap_credentials(app):
    if app.config.get("TESTING"):
        return
    from .services.auth_service import validate_password_rule

    admin_username = (app.config.get("BOOTSTRAP_ADMIN_USERNAME") or "").strip()
    admin_password = (app.config.get("BOOTSTRAP_ADMIN_PASSWORD") or "").strip()
    demo_password = (app.config.get("DEMO_DEFAULT_PASSWORD") or "").strip()
    if not admin_username:
        raise RuntimeError("BOOTSTRAP_ADMIN_USERNAME environment variable is required")
    if not admin_password:
        raise RuntimeError("BOOTSTRAP_ADMIN_PASSWORD environment variable is required")
    if not demo_password:
        raise RuntimeError("DEMO_DEFAULT_PASSWORD environment variable is required")
    weak_passwords = {
        "AdminInit@12345",
        "DemoInit@12345",
        "Bootstrap@55667",
        "DemoPass@55667",
        "password",
        "password123!",
        "changeme123!",
    }
    if admin_password in weak_passwords or demo_password in weak_passwords:
        raise RuntimeError("Weak default bootstrap credentials are not allowed")
    if not validate_password_rule(admin_password):
        raise RuntimeError("BOOTSTRAP_ADMIN_PASSWORD does not satisfy password policy")
    if not validate_password_rule(demo_password):
        raise RuntimeError("DEMO_DEFAULT_PASSWORD does not satisfy password policy")
