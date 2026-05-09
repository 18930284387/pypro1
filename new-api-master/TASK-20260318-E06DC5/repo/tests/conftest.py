from datetime import datetime
from pathlib import Path
import re
import shutil
import sys
import tempfile
from uuid import uuid4

import pytest
from flask_migrate import upgrade

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app import create_app
from app.config import Config
from app.extensions import db
from app.models import Site


@pytest.fixture()
def app():
    test_root = Path(tempfile.mkdtemp(prefix=f"pytest-app-{uuid4().hex}-"))

    class TestConfig(Config):
        TESTING = True
        SECRET_KEY = "test-secret"
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{(test_root / 'test.db').as_posix()}"
        SQLALCHEMY_TRACK_MODIFICATIONS = False

        WTF_CSRF_ENABLED = True
        WTF_CSRF_TIME_LIMIT = None

        UPLOAD_DIR = test_root / "uploads"
        EXPORT_DIR = test_root / "exports"

        PERMANENT_SESSION_LIFETIME_MINUTES = 30
        LOGIN_MAX_FAILS = 5
        LOGIN_LOCK_MINUTES = 15

        MAX_CONTENT_LENGTH = 10 * 1024 * 1024
        ALLOWED_ATTACHMENT_EXTENSIONS = {"jpg", "jpeg", "png", "pdf"}

        SENSITIVE_WORDS_FILE = test_root / "sensitive_words.txt"
        REVIEW_RATE_LIMIT_PER_HOUR = 3
        NOTIFICATION_LIMIT_PER_HOUR = 5
        DEDUPE_SIMILARITY_THRESHOLD = 0.92
        ALLOW_GLOBAL_PUBLIC_REVIEW_TOKEN = True

    flask_app = create_app(TestConfig)
    with flask_app.app_context():
        upgrade(directory=str(ROOT_DIR / "migrations"))
        if not db.session.get(Site, 1):
            db.session.add(Site(id=1, name="Default Site"))
            db.session.commit()

    try:
        yield flask_app
    finally:
        with flask_app.app_context():
            db.session.remove()
            db.engine.dispose()
        shutil.rmtree(test_root, ignore_errors=True)


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def login(client):
    def _login(user_id):
        with client.session_transaction() as sess:
            sess["user_id"] = user_id
            sess["last_seen"] = datetime.utcnow().isoformat()

    return _login


@pytest.fixture()
def login_via_http(client):
    def _login(username, password):
        login_page = client.get("/auth/login")
        html = login_page.data.decode("utf-8")
        match = re.search(r'name="csrf_token" value="([^"]+)"', html)
        if not match:
            raise AssertionError("csrf token not found in login page")

        resp = client.post(
            "/auth/login",
            data={
                "csrf_token": match.group(1),
                "username": username,
                "password": password,
            },
        )
        assert resp.status_code == 302
        return resp

    return _login
