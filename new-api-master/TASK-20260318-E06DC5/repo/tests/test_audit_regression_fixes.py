import re
from datetime import datetime, timedelta

import pytest

from app.extensions import db
from app.models import (
    AuditLog,
    Location,
    Review,
    ReviewLike,
    ReviewReport,
    Trainee,
    User,
)
from app.services.auth_service import authenticate

pytestmark = pytest.mark.integration


def _create_user(username, role, password="StrongPass@12345", **kwargs):
    user = User(
        username=username,
        full_name=kwargs.get("full_name", username),
        role=role,
        is_active=kwargs.get("is_active", True),
        is_blacklisted=kwargs.get("is_blacklisted", False),
        lock_until=kwargs.get("lock_until"),
    )
    user.set_password(password)
    db.session.add(user)
    db.session.flush()
    return user


def _extract_csrf_token(html_bytes):
    html = html_bytes.decode("utf-8")
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    if not match:
        raise AssertionError("csrf token not found in response body")
    return match.group(1)


def test_customer_cannot_like_or_report_review(app, client, login):
    with app.app_context():
        customer_a = _create_user("customer_like_forbidden_a", "Customer")
        customer_b = _create_user("customer_like_forbidden_b", "Customer")
        instructor = _create_user("inst_like_forbidden", "Instructor")
        location = Location(name="Customer Mutation Guard Campus")
        db.session.add(location)
        db.session.flush()
        trainee = Trainee(
            full_name="Student Mutation Guard",
            phone="13800002021",
            instructor_id=instructor.id,
            location_id=location.id,
        )
        db.session.add(trainee)
        db.session.flush()
        review = Review(
            trainee_id=trainee.id,
            instructor_id=instructor.id,
            author_id=customer_b.id,
            professionalism=4,
            punctuality=4,
            vehicle_condition=4,
            overall_score=4,
            content="customer b authored review",
            status="approved",
            created_by_id=customer_b.id,
            updated_by_id=customer_b.id,
        )
        db.session.add(review)
        db.session.commit()
        customer_id = customer_a.id
        review_id = review.id

    login(customer_id)
    page = client.get("/reviews")
    csrf_token = _extract_csrf_token(page.data)

    like_resp = client.post(
        f"/reviews/{review_id}/like",
        data={"csrf_token": csrf_token},
    )
    assert like_resp.status_code == 403

    report_resp = client.post(
        f"/reviews/{review_id}/report",
        data={"csrf_token": csrf_token, "reason": "abuse-check"},
    )
    assert report_resp.status_code == 403

    with app.app_context():
        assert ReviewLike.query.count() == 0
        assert ReviewReport.query.count() == 0


def test_dashboard_hx_request_returns_partial_template(app, client, login):
    with app.app_context():
        staff = _create_user("staff_hx_dashboard", "Staff")
        db.session.commit()
        staff_id = staff.id

    login(staff_id)
    resp = client.get("/", headers={"HX-Request": "true"})

    assert resp.status_code == 200
    assert b'<div class="kpi-grid">' in resp.data
    assert b"<!doctype html>" not in resp.data


def test_tasks_hx_request_returns_partial_template(app, client, login):
    with app.app_context():
        staff = _create_user("staff_hx_tasks", "Staff")
        db.session.commit()
        staff_id = staff.id

    login(staff_id)
    resp = client.get("/tasks", headers={"HX-Request": "true"})

    assert resp.status_code == 200
    assert b"<table>" in resp.data
    assert b"<!doctype html>" not in resp.data


@pytest.mark.parametrize(
    ("user_kwargs", "expected_error", "detail_marker"),
    [
        ({"lock_until": datetime.utcnow() + timedelta(minutes=5)}, "locked", "locked"),
        ({"is_active": False}, "inactive", "inactive"),
        ({"is_blacklisted": True}, "blacklisted", "blacklisted"),
    ],
)
def test_auth_denied_states_are_audit_logged(
    app, user_kwargs, expected_error, detail_marker
):
    with app.app_context():
        user = _create_user(
            f"audit_{expected_error}_user",
            "Staff",
            password="StrongPass@99887",
            **user_kwargs,
        )
        db.session.commit()
        user_id = user.id

        result_user, error = authenticate(
            user.username, "StrongPass@99887", ip="10.0.0.9"
        )
        assert result_user is None
        assert error == expected_error

        log = (
            AuditLog.query.filter_by(actor_id=user_id, action="login.denied")
            .order_by(AuditLog.id.desc())
            .first()
        )
        assert log is not None
        assert detail_marker in log.detail


def test_dashboard_logs_persistent_anomaly_with_throttle(app, client, login):
    with app.app_context():
        admin = _create_user("admin_anomaly_audit", "Admin")
        db.session.flush()
        for idx in range(21):
            db.session.add(
                AuditLog(
                    site_id=admin.site_id,
                    actor_id=admin.id,
                    action="login.invalid",
                    category="security",
                    detail=f"seed={idx}",
                    ip="127.0.0.1",
                    created_at=datetime.utcnow() - timedelta(minutes=5),
                )
            )
        db.session.commit()
        admin_id = admin.id

    login(admin_id)
    first = client.get("/")
    assert first.status_code == 200

    with app.app_context():
        first_count = AuditLog.query.filter_by(
            action="anomaly.login_fail_spike"
        ).count()
        assert first_count == 1

    second = client.get("/")
    assert second.status_code == 200

    with app.app_context():
        second_count = AuditLog.query.filter_by(
            action="anomaly.login_fail_spike"
        ).count()
        assert second_count == 1
