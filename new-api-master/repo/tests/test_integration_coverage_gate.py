import re
from datetime import date

import pytest

from app.extensions import db
from app.models import (
    ArbitrationRecord,
    AuditLog,
    Dispute,
    Location,
    MonthlyClosure,
    Review,
    TaskActionLog,
    TaskItem,
    Trainee,
    Transaction,
    User,
)
from app.services.finance_service import make_fingerprint


pytestmark = pytest.mark.integration


def _create_user(username, role, password="StrongPass@12345", **kwargs):
    user = User(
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


def _extract_csrf_token(html_bytes):
    html = html_bytes.decode("utf-8")
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    if not match:
        raise AssertionError("csrf token not found")
    return match.group(1)


def _create_tx(staff_id, location_id, tx_date):
    payload = {
        "tx_type": "income",
        "payer_payee": "Student Journey",
        "amount": 500.0,
        "tx_date": tx_date,
        "location_id": location_id,
        "payment_method": "cash",
    }
    tx = Transaction(
        tx_type="income",
        payer_payee=payload["payer_payee"],
        amount=payload["amount"],
        tx_date=payload["tx_date"],
        location_id=location_id,
        handler_id=staff_id,
        payment_method="cash",
        category="tuition",
        description="integration",
        status="active",
        fingerprint=make_fingerprint(payload),
        version=1,
        created_by_id=staff_id,
        updated_by_id=staff_id,
    )
    db.session.add(tx)
    db.session.flush()
    return tx


def test_login_journey_uses_real_auth_chain(app, client):
    with app.app_context():
        admin = _create_user("real_login_admin", "Admin", password="StrongPass@77777")
        db.session.commit()
        admin_id = admin.id

    login_page = client.get("/auth/login")
    csrf_token = _extract_csrf_token(login_page.data)
    resp = client.post(
        "/auth/login",
        data={
            "csrf_token": csrf_token,
            "username": "real_login_admin",
            "password": "StrongPass@77777",
        },
    )
    assert resp.status_code == 302

    with client.session_transaction() as sess:
        assert sess.get("user_id") == admin_id

    dashboard = client.get("/")
    assert dashboard.status_code == 200


def test_finance_critical_routes_have_integration_coverage(app, client, login):
    with app.app_context():
        admin = _create_user("admin_fin_critical", "Admin")
        loc = Location(name="Finance Critical Campus")
        db.session.add(loc)
        db.session.flush()
        tx = _create_tx(admin.id, loc.id, date(2026, 2, 2))
        db.session.commit()
        admin_id = admin.id
        tx_id = tx.id
        loc_id = loc.id

    login(admin_id)
    finance_page = client.get("/finance")
    csrf_token = _extract_csrf_token(finance_page.data)

    dedupe = client.post(
        "/finance/dedupe-check",
        data={
            "csrf_token": csrf_token,
            "payer_payee": "Student Journey",
            "amount": "500",
            "tx_date": "2026-02-02",
            "location_id": str(loc_id),
            "payment_method": "cash",
        },
    )
    assert dedupe.status_code == 200
    assert b'"exact_count":1' in dedupe.data

    close_month = client.post(
        "/finance/close-month",
        data={
            "csrf_token": csrf_token,
            "year": "2026",
            "month": "3",
            "location_id": str(loc_id),
        },
    )
    assert close_month.status_code == 302

    void_resp = client.post(
        f"/finance/{tx_id}/void",
        data={"csrf_token": csrf_token, "reason": "manual void for integration"},
    )
    assert void_resp.status_code == 302

    with app.app_context():
        assert MonthlyClosure.query.filter_by(
            year=2026, month=3, location_id=loc_id
        ).first()
        tx = db.session.get(Transaction, tx_id)
        assert tx.status == "void"


def test_tasks_status_assign_notes_routes_are_covered(app, client, login):
    with app.app_context():
        admin = _create_user("admin_task_coverage", "Admin")
        assignee = _create_user("staff_task_coverage", "Staff")
        task = TaskItem(
            title="Route coverage task",
            description="seed",
            priority="medium",
            status="pending",
            created_by_id=admin.id,
            updated_by_id=admin.id,
        )
        db.session.add(task)
        db.session.commit()
        admin_id = admin.id
        assignee_id = assignee.id
        task_id = task.id

    login(admin_id)
    task_page = client.get(f"/tasks/{task_id}")
    csrf_token = _extract_csrf_token(task_page.data)

    assign_resp = client.post(
        f"/tasks/{task_id}/assign",
        data={
            "csrf_token": csrf_token,
            "assignee_id": str(assignee_id),
            "note": "assign route",
        },
    )
    assert assign_resp.status_code == 302

    status_resp = client.post(
        f"/tasks/{task_id}/status",
        data={"csrf_token": csrf_token, "status": "in_progress", "note": "start"},
    )
    assert status_resp.status_code == 302

    note_resp = client.post(
        f"/tasks/{task_id}/notes",
        data={"csrf_token": csrf_token, "note": "integration note"},
    )
    assert note_resp.status_code == 302

    with app.app_context():
        task = db.session.get(TaskItem, task_id)
        assert task.assignee_id == assignee_id
        assert task.status == "in_progress"
        actions = {
            row.action
            for row in TaskActionLog.query.filter_by(task_id=task_id)
            .order_by(TaskActionLog.id.asc())
            .all()
        }
        assert {"assign", "status", "note"}.issubset(actions)


def test_reviews_moderate_and_arbitrate_routes_are_covered(app, client, login):
    with app.app_context():
        admin = _create_user("admin_review_route", "Admin")
        author = _create_user("staff_review_route", "Staff")
        instructor = _create_user("inst_review_route", "Instructor")
        loc = Location(name="Review Route Campus")
        db.session.add(loc)
        db.session.flush()
        trainee = Trainee(
            full_name="Route Student",
            phone="13800001234",
            instructor_id=instructor.id,
            location_id=loc.id,
        )
        db.session.add(trainee)
        db.session.flush()
        review = Review(
            trainee_id=trainee.id,
            instructor_id=instructor.id,
            author_id=author.id,
            professionalism=5,
            punctuality=4,
            vehicle_condition=5,
            overall_score=5,
            content="integration moderation",
            status="pending",
            created_by_id=author.id,
            updated_by_id=author.id,
        )
        db.session.add(review)
        db.session.flush()
        dispute = Dispute(
            review_id=review.id,
            statement="needs review",
            status="open",
            created_by_id=author.id,
            updated_by_id=author.id,
        )
        db.session.add(dispute)
        db.session.commit()
        admin_id = admin.id
        review_id = review.id
        dispute_id = dispute.id

    login(admin_id)
    page = client.get("/reviews")
    csrf_token = _extract_csrf_token(page.data)

    moderate_resp = client.post(
        f"/reviews/{review_id}/moderate",
        data={"csrf_token": csrf_token, "action": "approve", "reason": "ok"},
    )
    assert moderate_resp.status_code == 302

    arbitrate_resp = client.post(
        f"/reviews/disputes/{dispute_id}/arbitrate",
        data={"csrf_token": csrf_token, "decision": "keep", "notes": "resolved"},
    )
    assert arbitrate_resp.status_code == 302

    with app.app_context():
        review = db.session.get(Review, review_id)
        dispute = db.session.get(Dispute, dispute_id)
        assert review.status == "approved"
        assert dispute.status == "closed"
        assert ArbitrationRecord.query.filter_by(dispute_id=dispute_id).count() == 1


def test_exports_generate_and_download_permissions_are_covered(app, client, login):
    with app.app_context():
        staff = _create_user("staff_export_route", "Staff")
        instructor = _create_user("inst_export_route", "Instructor")
        db.session.commit()
        staff_id = staff.id
        instructor_id = instructor.id

    login(staff_id)
    page = client.get("/exports")
    csrf_token = _extract_csrf_token(page.data)

    gen_tx = client.post(
        "/exports/generate/transactions",
        data={"csrf_token": csrf_token},
    )
    gen_rv = client.post(
        "/exports/generate/reviews",
        data={"csrf_token": csrf_token},
    )
    assert gen_tx.status_code == 302
    assert gen_rv.status_code == 302

    center = client.get("/exports")
    assert b"transactions_" in center.data
    assert b"reviews_" in center.data

    login(instructor_id)
    denied = client.get("/exports")
    assert denied.status_code == 403


def test_users_blacklist_and_system_healthz_routes_are_covered(app, client, login):
    with app.app_context():
        admin = _create_user("admin_blacklist_route", "Admin")
        target = _create_user("staff_blacklist_route", "Staff")
        db.session.commit()
        admin_id = admin.id
        target_id = target.id

    login(admin_id)
    users_page = client.get("/users")
    csrf_token = _extract_csrf_token(users_page.data)
    resp = client.post(
        f"/users/{target_id}/blacklist",
        data={"csrf_token": csrf_token, "action": "blacklist", "reason": "policy"},
    )
    assert resp.status_code == 302

    with app.app_context():
        target = db.session.get(User, target_id)
        assert target.is_blacklisted is True

    healthz = client.get("/healthz")
    assert healthz.status_code == 200
    assert healthz.json["status"] == "ok"


def test_audit_module_functional_validation_and_permission(app, client, login):
    with app.app_context():
        auditor = _create_user("auditor_audit_route", "Auditor")
        staff = _create_user("staff_audit_route", "Staff")
        db.session.add(
            AuditLog(
                site_id=staff.site_id,
                actor_id=staff.id,
                action="finance.create",
                category="finance",
                detail="tx=1",
                ip="127.0.0.1",
            )
        )
        db.session.commit()
        auditor_id = auditor.id
        staff_id = staff.id

    login(auditor_id)
    allowed = client.get("/audit")
    assert allowed.status_code == 200
    assert b"finance.create" in allowed.data

    login(staff_id)
    denied = client.get("/audit")
    assert denied.status_code == 403
