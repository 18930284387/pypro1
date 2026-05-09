import re
from datetime import datetime, timedelta
from datetime import date

import pytest

from app import create_app
from app.config import Config
from app.extensions import db
from app.models import (
    AuditLog,
    Location,
    Review,
    Site,
    TaskItem,
    Trainee,
    Transaction,
    User,
)
from app.services.finance_service import make_fingerprint


pytestmark = pytest.mark.integration


def _extract_csrf_token(html_bytes):
    html = html_bytes.decode("utf-8")
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    if not match:
        raise AssertionError("csrf token not found in response body")
    return match.group(1)


def _create_user(username, role, site_id=1, password="StrongPass@12345", **kwargs):
    user = User(
        site_id=site_id,
        username=username,
        full_name=kwargs.get("full_name", username),
        role=role,
        is_active=kwargs.get("is_active", True),
        is_blacklisted=kwargs.get("is_blacklisted", False),
    )
    user.set_password(password)
    db.session.add(user)
    db.session.flush()
    return user


def test_app_fails_startup_without_secret_key():
    class MissingSecretConfig(Config):
        TESTING = False
        SECRET_KEY = None
        BOOTSTRAP_ADMIN_PASSWORD = "StrongAdmin@12345"
        DEMO_DEFAULT_PASSWORD = "DemoUsers@12345"

    with pytest.raises(RuntimeError):
        create_app(MissingSecretConfig)


def test_app_rejects_weak_secret_key():
    class WeakSecretConfig(Config):
        TESTING = False
        SECRET_KEY = "test-secret"
        BOOTSTRAP_ADMIN_PASSWORD = "StrongAdmin@12345"
        DEMO_DEFAULT_PASSWORD = "DemoUsers@12345"

    with pytest.raises(RuntimeError):
        create_app(WeakSecretConfig)


def test_blacklisted_user_cannot_login(app, client):
    with app.app_context():
        _create_user("blacklisted_login", "Staff", is_blacklisted=True)
        db.session.commit()

    login_form = client.get("/auth/login")
    csrf_token = _extract_csrf_token(login_form.data)
    resp = client.post(
        "/auth/login",
        data={
            "csrf_token": csrf_token,
            "username": "blacklisted_login",
            "password": "StrongPass@12345",
        },
    )
    assert resp.status_code == 400


def test_inactive_user_cannot_login(app, client):
    with app.app_context():
        _create_user("inactive_login", "Staff", is_active=False)
        db.session.commit()

    login_form = client.get("/auth/login")
    csrf_token = _extract_csrf_token(login_form.data)
    resp = client.post(
        "/auth/login",
        data={
            "csrf_token": csrf_token,
            "username": "inactive_login",
            "password": "StrongPass@12345",
        },
    )
    assert resp.status_code == 400


def test_denied_login_states_write_security_audit_logs(app, client):
    with app.app_context():
        _create_user("audit_inactive_login", "Staff", is_active=False)
        _create_user("audit_blacklisted_login", "Staff", is_blacklisted=True)
        locked = _create_user("audit_locked_login", "Staff")
        locked.lock_until = datetime.utcnow() + timedelta(minutes=10)
        db.session.commit()

    for username in (
        "audit_inactive_login",
        "audit_blacklisted_login",
        "audit_locked_login",
    ):
        login_form = client.get("/auth/login")
        csrf_token = _extract_csrf_token(login_form.data)
        resp = client.post(
            "/auth/login",
            data={
                "csrf_token": csrf_token,
                "username": username,
                "password": "StrongPass@12345",
            },
        )
        assert resp.status_code == 400

    with app.app_context():
        denied_logs = AuditLog.query.filter(AuditLog.action == "login.denied").all()
        details = [row.detail for row in denied_logs]
        assert any("inactive" in detail for detail in details)
        assert any("blacklisted" in detail for detail in details)
        assert any("locked" in detail for detail in details)


def test_login_audit_logs_do_not_include_password_values(app, client):
    with app.app_context():
        _create_user("audit_password_redaction", "Staff", password="StrongPass@12345")
        db.session.commit()

    attempted_password = "LeakMe@98765"
    login_form = client.get("/auth/login")
    csrf_token = _extract_csrf_token(login_form.data)
    resp = client.post(
        "/auth/login",
        data={
            "csrf_token": csrf_token,
            "username": "audit_password_redaction",
            "password": attempted_password,
        },
    )
    assert resp.status_code == 400

    with app.app_context():
        details = [
            row.detail
            for row in AuditLog.query.filter(
                AuditLog.action == "login.invalid",
                AuditLog.detail.like("%wrong password%"),
            ).all()
        ]
        assert details
        assert all(attempted_password not in detail for detail in details)


def test_login_audit_uses_trusted_proxy_client_ip(app, client):
    app.config["TRUST_PROXY_HEADERS"] = True
    app.config["TRUSTED_PROXY_CIDRS"] = ["127.0.0.0/8"]

    with app.app_context():
        _create_user("audit_proxy_login", "Staff", password="StrongPass@12345")
        db.session.commit()

    login_form = client.get("/auth/login")
    csrf_token = _extract_csrf_token(login_form.data)
    resp = client.post(
        "/auth/login",
        environ_overrides={"REMOTE_ADDR": "127.0.0.1"},
        headers={"X-Forwarded-For": "203.0.113.88"},
        data={
            "csrf_token": csrf_token,
            "username": "audit_proxy_login",
            "password": "WrongPass@99999",
        },
    )
    assert resp.status_code == 400

    with app.app_context():
        audit = (
            AuditLog.query.filter(
                AuditLog.action == "login.invalid",
                AuditLog.detail.like("%wrong password%"),
            )
            .order_by(AuditLog.id.desc())
            .first()
        )
        assert audit is not None
        assert "ip=203.0.113.88" in audit.detail


def test_expired_lock_user_can_login(app, client):
    with app.app_context():
        user = _create_user("expired_lock_user", "Staff")
        user.lock_until = datetime.utcnow() - timedelta(minutes=1)
        db.session.commit()

    login_form = client.get("/auth/login")
    csrf_token = _extract_csrf_token(login_form.data)
    resp = client.post(
        "/auth/login",
        data={
            "csrf_token": csrf_token,
            "username": "expired_lock_user",
            "password": "StrongPass@12345",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302


def test_blacklisted_user_existing_session_is_blocked(app, client):
    with app.app_context():
        user = _create_user("blacklisted_session", "Staff", is_blacklisted=True)
        db.session.commit()
        user_id = user.id

    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["last_seen"] = ""

    resp = client.get("/", follow_redirects=False)
    assert resp.status_code == 403


def test_session_timeout_boundary_allows_exact_limit(app, client):
    with app.app_context():
        user = _create_user("boundary_timeout_user", "Staff")
        db.session.commit()
        user_id = user.id

    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["last_seen"] = (datetime.utcnow() - timedelta(minutes=30)).isoformat()

    resp = client.get("/", follow_redirects=True)
    assert resp.status_code == 200


def test_site_a_user_cannot_access_site_b_finance_edit(app, client, login):
    with app.app_context():
        site_b = Site(id=2, name="Site B")
        db.session.add(site_b)
        admin_a = _create_user("admin_site_a_fin", "Admin", site_id=1)
        staff_b = _create_user("staff_site_b_fin", "Staff", site_id=2)
        loc_b = Location(name="Site B Finance Campus", site_id=2)
        db.session.add(loc_b)
        db.session.flush()
        tx_data = {
            "payer_payee": "Site B Student",
            "amount": 900.0,
            "tx_date": date(2026, 4, 20),
            "location_id": loc_b.id,
            "payment_method": "cash",
        }
        tx_b = Transaction(
            site_id=2,
            tx_type="income",
            payer_payee=tx_data["payer_payee"],
            amount=tx_data["amount"],
            tx_date=tx_data["tx_date"],
            location_id=tx_data["location_id"],
            handler_id=staff_b.id,
            payment_method=tx_data["payment_method"],
            category="tuition",
            description="site b tx",
            status="active",
            fingerprint=make_fingerprint(tx_data),
            version=1,
            created_by_id=staff_b.id,
            updated_by_id=staff_b.id,
        )
        db.session.add(tx_b)
        db.session.commit()
        admin_a_id = admin_a.id
        tx_b_id = tx_b.id

    login(admin_a_id)
    resp = client.get(f"/finance/{tx_b_id}/edit")
    assert resp.status_code == 403


def test_site_a_user_cannot_view_site_b_trainee(app, client, login):
    with app.app_context():
        if not db.session.get(Site, 2):
            db.session.add(Site(id=2, name="Site B"))
            db.session.flush()
        admin_a = _create_user("admin_site_a_tr", "Admin", site_id=1)
        instructor_b = _create_user("inst_site_b_tr", "Instructor", site_id=2)
        loc_b = Location(name="Site B Trainee Campus", site_id=2)
        db.session.add(loc_b)
        db.session.flush()
        trainee_b = Trainee(
            site_id=2,
            full_name="Site B Trainee",
            phone="13800002001",
            instructor_id=instructor_b.id,
            location_id=loc_b.id,
        )
        db.session.add(trainee_b)
        db.session.commit()
        admin_a_id = admin_a.id
        trainee_b_id = trainee_b.id

    login(admin_a_id)
    resp = client.get(f"/trainees/{trainee_b_id}")
    assert resp.status_code == 404


def test_site_a_user_cannot_view_site_b_review(app, client, login):
    with app.app_context():
        if not db.session.get(Site, 2):
            db.session.add(Site(id=2, name="Site B"))
            db.session.flush()
        admin_a = _create_user("admin_site_a_review", "Admin", site_id=1)
        instructor_b = _create_user("inst_site_b_review", "Instructor", site_id=2)
        staff_b = _create_user("staff_site_b_review", "Staff", site_id=2)
        loc_b = Location(name="Site B Review Campus", site_id=2)
        db.session.add(loc_b)
        db.session.flush()
        trainee_b = Trainee(
            site_id=2,
            full_name="Site B Review Trainee",
            phone="13800002011",
            instructor_id=instructor_b.id,
            location_id=loc_b.id,
        )
        db.session.add(trainee_b)
        db.session.flush()
        review_b = Review(
            site_id=2,
            trainee_id=trainee_b.id,
            instructor_id=instructor_b.id,
            author_id=staff_b.id,
            professionalism=5,
            punctuality=5,
            vehicle_condition=5,
            overall_score=5,
            content="site b review",
            status="approved",
            created_by_id=staff_b.id,
            updated_by_id=staff_b.id,
        )
        db.session.add(review_b)
        db.session.commit()
        admin_a_id = admin_a.id

    login(admin_a_id)
    resp = client.get("/reviews")
    assert resp.status_code == 200
    assert b"site b review" not in resp.data


def test_site_a_user_cannot_mutate_site_b_task(app, client, login):
    with app.app_context():
        if not db.session.get(Site, 2):
            db.session.add(Site(id=2, name="Site B"))
            db.session.flush()
        admin_a = _create_user("admin_site_a_task", "Admin", site_id=1)
        staff_b = _create_user("staff_site_b_task", "Staff", site_id=2)
        task_b = TaskItem(
            site_id=2,
            title="Site B task",
            description="cross-site mutation test",
            priority="medium",
            status="pending",
            assignee_id=staff_b.id,
            created_by_id=staff_b.id,
            updated_by_id=staff_b.id,
        )
        db.session.add(task_b)
        db.session.commit()
        admin_a_id = admin_a.id
        task_b_id = task_b.id

    login(admin_a_id)
    page = client.get("/tasks")
    csrf_token = _extract_csrf_token(page.data)
    resp = client.post(
        f"/tasks/{task_b_id}/status",
        data={"csrf_token": csrf_token, "status": "resolved", "note": "x"},
    )
    assert resp.status_code == 404


def test_role_based_access_matrix_users_endpoint(app, client, login):
    with app.app_context():
        admin = _create_user("rbac_admin", "Admin", site_id=1)
        customer = _create_user("rbac_customer", "Customer", site_id=1)
        db.session.commit()
        admin_id = admin.id
        customer_id = customer.id

    login(customer_id)
    denied = client.get("/users")
    assert denied.status_code == 403

    login(admin_id)
    allowed = client.get("/users")
    assert allowed.status_code == 200


def test_app_rejects_default_bootstrap_credentials():
    class WeakCredConfig(Config):
        TESTING = False
        SECRET_KEY = "this-is-a-very-strong-secret-key-for-testing-12345"
        BOOTSTRAP_ADMIN_USERNAME = "admin"
        BOOTSTRAP_ADMIN_PASSWORD = "AdminInit@12345"
        DEMO_DEFAULT_PASSWORD = "DemoInit@12345"

    with pytest.raises(RuntimeError):
        create_app(WeakCredConfig)
