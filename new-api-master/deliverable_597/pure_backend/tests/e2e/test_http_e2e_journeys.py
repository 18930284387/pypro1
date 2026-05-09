import json
import re
import socket
import threading
import tempfile
from pathlib import Path
from urllib import parse, request
from http import cookiejar

import pytest
from flask_migrate import upgrade
from werkzeug.serving import make_server

from app import create_app
from app.config import Config
from app.extensions import db
from app.models import Location, Site, User


pytestmark = pytest.mark.e2e


def _extract_csrf_token(html_text):
    match = re.search(r'name="csrf_token" value="([^"]+)"', html_text)
    if not match:
        raise AssertionError("csrf token not found")
    return match.group(1)


def _build_url(base_url, path):
    return f"{base_url}{path}"


def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture()
def live_server():
    tmp_root = Path(tempfile.mkdtemp(prefix="e2e-http-"))

    class TestConfig(Config):
        TESTING = False
        SECRET_KEY = "e2e-secret-key-0123456789-abcdef"
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{(tmp_root / 'test.db').as_posix()}"
        SQLALCHEMY_TRACK_MODIFICATIONS = False
        WTF_CSRF_ENABLED = True
        BOOTSTRAP_ADMIN_USERNAME = "e2e_bootstrap"
        BOOTSTRAP_ADMIN_PASSWORD = "BootAdmin@55667"
        DEMO_DEFAULT_PASSWORD = "DemoUser@55667"
        UPLOAD_DIR = tmp_root / "uploads"
        EXPORT_DIR = tmp_root / "exports"
        SENSITIVE_WORDS_FILE = tmp_root / "sensitive_words.txt"

    app = create_app(TestConfig)
    with app.app_context():
        upgrade(directory=str((Path(__file__).resolve().parents[2] / "migrations")))
        admin = User(
            username="e2e_admin",
            full_name="E2E Admin",
            role="Admin",
            is_active=True,
            is_blacklisted=False,
        )
        admin.set_password("StrongPass@55667")
        if not db.session.get(Site, 1):
            db.session.add(Site(id=1, name="E2E Site"))
            db.session.commit()
        db.session.add(admin)
        db.session.add(Location(name="E2E Campus"))
        db.session.commit()

    port = _free_port()
    server = make_server("127.0.0.1", port, app)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        thread.join(timeout=3)


@pytest.fixture()
def browser_like_client():
    jar = cookiejar.CookieJar()
    opener = request.build_opener(request.HTTPCookieProcessor(jar))

    def _call(url, method="GET", form=None):
        data = None
        headers = {}
        if form is not None:
            data = parse.urlencode(form).encode("utf-8")
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        req = request.Request(url=url, data=data, method=method, headers=headers)
        with opener.open(req, timeout=10) as resp:
            return resp.status, resp.read().decode("utf-8"), dict(resp.headers.items())

    return _call


def test_e2e_login_then_access_core_pages(live_server, browser_like_client):
    status, body, _ = browser_like_client(_build_url(live_server, "/healthz"))
    assert status == 200
    assert json.loads(body)["status"] == "ok"

    status, body, _ = browser_like_client(_build_url(live_server, "/auth/login"))
    assert status == 200
    csrf_token = _extract_csrf_token(body)

    status, _, headers = browser_like_client(
        _build_url(live_server, "/auth/login"),
        method="POST",
        form={
            "csrf_token": csrf_token,
            "username": "e2e_admin",
            "password": "StrongPass@55667",
        },
    )
    assert status == 200
    assert headers.get("Content-Type", "").startswith("text/html")

    status, dashboard, _ = browser_like_client(_build_url(live_server, "/"))
    assert status == 200
    assert "Dashboard" in dashboard

    status, tasks, _ = browser_like_client(_build_url(live_server, "/tasks"))
    assert status == 200
    assert "Task Center" in tasks


def test_e2e_finance_and_export_journey(live_server, browser_like_client):
    _, login_body, _ = browser_like_client(_build_url(live_server, "/auth/login"))
    login_token = _extract_csrf_token(login_body)
    browser_like_client(
        _build_url(live_server, "/auth/login"),
        method="POST",
        form={
            "csrf_token": login_token,
            "username": "e2e_admin",
            "password": "StrongPass@55667",
        },
    )

    _, finance_page, _ = browser_like_client(_build_url(live_server, "/finance/new"))
    finance_csrf = _extract_csrf_token(finance_page)

    dedupe_status, dedupe_body, _ = browser_like_client(
        _build_url(live_server, "/finance/dedupe-check"),
        method="POST",
        form={
            "csrf_token": finance_csrf,
            "payer_payee": "E2E Student",
            "amount": "1200",
            "tx_date": "2026-04-01",
            "location_id": "1",
            "payment_method": "cash",
        },
    )
    assert dedupe_status == 200
    assert "exact_count" in dedupe_body

    _, exports_page, _ = browser_like_client(_build_url(live_server, "/exports"))
    exports_csrf = _extract_csrf_token(exports_page)
    status, _, _ = browser_like_client(
        _build_url(live_server, "/exports/generate/transactions"),
        method="POST",
        form={"csrf_token": exports_csrf},
    )
    assert status == 200

    status, exports_center, _ = browser_like_client(_build_url(live_server, "/exports"))
    assert status == 200
    assert "transactions_" in exports_center
