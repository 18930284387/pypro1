import re
from io import BytesIO
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from app.extensions import db
from app.models import (
    AuditLog,
    DuplicateDecision,
    Dispute,
    ImportBatch,
    Location,
    MonthlyClosure,
    Notification,
    Review,
    ReviewLike,
    ReviewReport,
    Site,
    Trainee,
    Transaction,
    User,
)
from app.services.finance_service import make_fingerprint

pytestmark = pytest.mark.integration


def _create_user(username, role, password="StrongPass@12345", **kwargs):
    user = User(
        site_id=kwargs.get("site_id", 1),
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
        raise AssertionError("csrf token not found in response body")
    return match.group(1)


def _create_transaction(staff_id, location_id, tx_date):
    tx_data = {
        "tx_type": "income",
        "payer_payee": "Student X",
        "amount": 1000.0,
        "tx_date": tx_date,
        "location_id": location_id,
        "payment_method": "cash",
    }
    tx = Transaction(
        tx_type="income",
        payer_payee="Student X",
        amount=1000.0,
        tx_date=tx_date,
        location_id=location_id,
        handler_id=staff_id,
        payment_method="cash",
        category="tuition",
        description="seed",
        status="active",
        fingerprint=make_fingerprint(tx_data),
        version=1,
        created_by_id=staff_id,
        updated_by_id=staff_id,
    )
    db.session.add(tx)
    db.session.flush()
    return tx


def test_instructor_review_create_blocks_cross_scope(app, client, login):
    with app.app_context():
        inst_a = _create_user("inst_scope_a", "Instructor")
        inst_b = _create_user("inst_scope_b", "Instructor")
        loc = Location(name="Scope Campus")
        db.session.add(loc)
        db.session.flush()
        trainee = Trainee(
            full_name="Student Scope",
            phone="13800001001",
            instructor_id=inst_b.id,
            location_id=loc.id,
        )
        db.session.add(trainee)
        db.session.commit()
        inst_a_id = inst_a.id
        inst_b_id = inst_b.id
        trainee_id = trainee.id

    login(inst_a_id)
    form = client.get("/reviews/new")
    csrf_token = _extract_csrf_token(form.data)
    resp = client.post(
        "/reviews",
        data={
            "csrf_token": csrf_token,
            "trainee_id": trainee_id,
            "instructor_id": inst_b_id,
            "professionalism": 5,
            "punctuality": 5,
            "vehicle_condition": 5,
            "overall_score": 5,
            "content": "scope test",
        },
    )
    assert resp.status_code == 400
    assert b"Instructors can only create reviews for themselves" in resp.data

    with app.app_context():
        assert Review.query.count() == 0


def test_staff_review_create_requires_trainee_instructor_alignment(app, client, login):
    with app.app_context():
        staff = _create_user("staff_scope", "Staff")
        inst_a = _create_user("inst_align_a", "Instructor")
        inst_b = _create_user("inst_align_b", "Instructor")
        loc = Location(name="Align Campus")
        db.session.add(loc)
        db.session.flush()
        trainee = Trainee(
            full_name="Student Align",
            phone="13800001002",
            instructor_id=inst_a.id,
            location_id=loc.id,
        )
        db.session.add(trainee)
        db.session.commit()
        staff_id = staff.id
        inst_b_id = inst_b.id
        trainee_id = trainee.id

    login(staff_id)
    form = client.get("/reviews/new")
    csrf_token = _extract_csrf_token(form.data)
    resp = client.post(
        "/reviews",
        data={
            "csrf_token": csrf_token,
            "trainee_id": trainee_id,
            "instructor_id": inst_b_id,
            "professionalism": 4,
            "punctuality": 4,
            "vehicle_condition": 4,
            "overall_score": 4,
            "content": "alignment test",
        },
    )
    assert resp.status_code == 400
    assert b"Trainee is not assigned to selected instructor" in resp.data

    with app.app_context():
        assert Review.query.count() == 0


def test_customer_internal_review_create_is_forbidden(app, client, login):
    with app.app_context():
        customer = _create_user("customer_internal", "Customer")
        instructor = _create_user("inst_customer_scope", "Instructor")
        loc = Location(name="Customer Scope Campus")
        db.session.add(loc)
        db.session.flush()
        trainee = Trainee(
            full_name="Student Customer Scope",
            phone="13800001021",
            instructor_id=instructor.id,
            location_id=loc.id,
        )
        db.session.add(trainee)
        db.session.commit()
        customer_id = customer.id
        instructor_id = instructor.id
        trainee_id = trainee.id

    login(customer_id)
    form = client.get("/reviews/new")
    csrf_token = _extract_csrf_token(form.data)
    resp = client.post(
        "/reviews",
        data={
            "csrf_token": csrf_token,
            "trainee_id": trainee_id,
            "instructor_id": instructor_id,
            "professionalism": 5,
            "punctuality": 5,
            "vehicle_condition": 5,
            "overall_score": 5,
            "content": "customer internal path should fail",
        },
    )
    assert resp.status_code == 400
    assert b"Customers must submit reviews via public channel" in resp.data


def test_customer_review_list_only_shows_own_reviews(app, client, login):
    with app.app_context():
        customer_a = _create_user("customer_list_a", "Customer")
        customer_b = _create_user("customer_list_b", "Customer")
        instructor = _create_user("inst_customer_list", "Instructor")
        loc = Location(name="Customer List Scope Campus")
        db.session.add(loc)
        db.session.flush()
        trainee = Trainee(
            full_name="Customer List Student",
            phone="13800001041",
            instructor_id=instructor.id,
            location_id=loc.id,
        )
        db.session.add(trainee)
        db.session.flush()
        db.session.add(
            Review(
                trainee_id=trainee.id,
                instructor_id=instructor.id,
                author_id=customer_a.id,
                professionalism=5,
                punctuality=5,
                vehicle_condition=5,
                overall_score=5,
                content="customer a review",
                status="approved",
                created_by_id=customer_a.id,
                updated_by_id=customer_a.id,
            )
        )
        db.session.add(
            Review(
                trainee_id=trainee.id,
                instructor_id=instructor.id,
                author_id=customer_b.id,
                professionalism=4,
                punctuality=4,
                vehicle_condition=4,
                overall_score=4,
                content="customer b review",
                status="approved",
                created_by_id=customer_b.id,
                updated_by_id=customer_b.id,
            )
        )
        db.session.commit()
        customer_id = customer_a.id

    login(customer_id)
    resp = client.get("/reviews")
    assert resp.status_code == 200
    assert b"customer a review" in resp.data
    assert b"customer b review" not in resp.data


def test_finance_update_rejects_closed_target_month(app, client, login):
    with app.app_context():
        staff = _create_user("staff_fin_edit", "Staff")
        loc = Location(name="Finance Edit Campus")
        db.session.add(loc)
        db.session.flush()

        tx = _create_transaction(staff.id, loc.id, date(2026, 3, 1))
        db.session.add(
            MonthlyClosure(
                year=2026,
                month=4,
                location_id=loc.id,
                created_by_id=staff.id,
                updated_by_id=staff.id,
            )
        )
        db.session.commit()
        staff_id = staff.id
        tx_id = tx.id
        loc_id = loc.id

    login(staff_id)
    form = client.get(f"/finance/{tx_id}/edit")
    csrf_token = _extract_csrf_token(form.data)
    resp = client.post(
        f"/finance/{tx_id}",
        data={
            "csrf_token": csrf_token,
            "tx_type": "income",
            "payer_payee": "Student X",
            "amount": "1200",
            "tx_date": "2026-04-02",
            "location_id": str(loc_id),
            "handler_id": str(staff_id),
            "payment_method": "cash",
            "category": "tuition",
            "description": "closed target month",
            "reason": "adjust",
        },
    )
    assert resp.status_code == 302

    with app.app_context():
        tx = db.session.get(Transaction, tx_id)
        assert tx.tx_date == date(2026, 3, 1)
        assert tx.version == 1


def test_finance_reverse_rejects_when_target_month_closed(app, client, login):
    today = date.today()
    with app.app_context():
        staff = _create_user("admin_fin_reverse", "Admin")
        loc = Location(name="Finance Reverse Campus")
        db.session.add(loc)
        db.session.flush()

        tx = _create_transaction(staff.id, loc.id, today - timedelta(days=40))
        db.session.add(
            MonthlyClosure(
                year=today.year,
                month=today.month,
                location_id=loc.id,
                created_by_id=staff.id,
                updated_by_id=staff.id,
            )
        )
        db.session.commit()
        staff_id = staff.id
        tx_id = tx.id

    login(staff_id)
    form = client.get("/finance")
    csrf_token = _extract_csrf_token(form.data)
    resp = client.post(
        f"/finance/{tx_id}/reverse",
        data={"csrf_token": csrf_token, "reason": "manual reverse"},
    )
    assert resp.status_code == 302

    with app.app_context():
        txs = Transaction.query.order_by(Transaction.id.asc()).all()
        assert len(txs) == 1
        tx = db.session.get(Transaction, tx_id)
        assert tx.status == "active"


def test_finance_reverse_rejects_when_source_month_closed(app, client, login):
    with app.app_context():
        staff = _create_user("admin_fin_reverse_source_closed", "Admin")
        loc = Location(name="Finance Reverse Source Closed Campus")
        db.session.add(loc)
        db.session.flush()

        tx = _create_transaction(staff.id, loc.id, date(2026, 3, 10))
        db.session.add(
            MonthlyClosure(
                year=2026,
                month=3,
                location_id=loc.id,
                created_by_id=staff.id,
                updated_by_id=staff.id,
            )
        )
        db.session.commit()
        staff_id = staff.id
        tx_id = tx.id

    login(staff_id)
    form = client.get("/finance")
    csrf_token = _extract_csrf_token(form.data)
    resp = client.post(
        f"/finance/{tx_id}/reverse",
        data={"csrf_token": csrf_token, "reason": "manual reverse"},
    )
    assert resp.status_code == 302

    with app.app_context():
        tx = db.session.get(Transaction, tx_id)
        assert tx.status == "active"


def test_login_lockout_after_failed_attempts(app, client):
    with app.app_context():
        user = _create_user("lock_user", "Staff", password="StrongPass@99999")
        db.session.commit()
        user_id = user.id

    for _ in range(app.config["LOGIN_MAX_FAILS"]):
        login_form = client.get("/auth/login")
        csrf_token = _extract_csrf_token(login_form.data)
        resp = client.post(
            "/auth/login",
            data={
                "csrf_token": csrf_token,
                "username": "lock_user",
                "password": "wrong-password",
            },
        )
        assert resp.status_code == 400

    locked_form = client.get("/auth/login")
    locked_csrf = _extract_csrf_token(locked_form.data)
    locked_resp = client.post(
        "/auth/login",
        data={
            "csrf_token": locked_csrf,
            "username": "lock_user",
            "password": "StrongPass@99999",
        },
    )
    assert locked_resp.status_code == 400
    assert b"Invalid username or password." in locked_resp.data

    with app.app_context():
        user = db.session.get(User, user_id)
        assert user.lock_until is not None


def test_session_timeout_redirects_to_login(app, client, login):
    with app.app_context():
        admin = _create_user("admin_timeout", "Admin")
        db.session.commit()
        admin_id = admin.id

    login(admin_id)
    with client.session_transaction() as sess:
        sess["last_seen"] = (datetime.utcnow() - timedelta(minutes=31)).isoformat()

    resp = client.get("/", follow_redirects=False)
    assert resp.status_code == 302
    assert "/auth/login" in resp.headers["Location"]


def test_protected_routes_require_login(client):
    protected_get_routes = [
        "/",
        "/users",
        "/trainees",
        "/finance",
        "/reviews/new",
        "/tasks",
        "/exports",
        "/audit",
    ]
    for route in protected_get_routes:
        resp = client.get(route, follow_redirects=False)
        assert resp.status_code == 302
        assert "/auth/login" in resp.headers["Location"]


def test_force_reset_unknown_user_returns_404(app, client, login):
    with app.app_context():
        admin = _create_user("admin_force_reset", "Admin")
        db.session.commit()
        admin_id = admin.id

    login(admin_id)
    form = client.get("/users/new")
    csrf_token = _extract_csrf_token(form.data)
    resp = client.post(
        "/users/999/force-reset",
        data={"csrf_token": csrf_token, "new_password": "ResetPass@12345"},
    )
    assert resp.status_code == 404


def test_notification_subscription_invalid_event_returns_400(app, client, login):
    with app.app_context():
        staff = _create_user("staff_notify", "Staff")
        db.session.commit()
        staff_id = staff.id

    login(staff_id)
    page = client.get("/notifications")
    csrf_token = _extract_csrf_token(page.data)
    resp = client.post(
        "/notifications/subscriptions",
        data={
            "csrf_token": csrf_token,
            "event_type": "unknown.event",
            "enabled": "on",
        },
    )
    assert resp.status_code == 400


def test_tasks_list_invalid_page_returns_400(app, client, login):
    with app.app_context():
        admin = _create_user("admin_tasks_page", "Admin")
        db.session.commit()
        admin_id = admin.id

    login(admin_id)
    resp = client.get("/tasks?page=invalid")
    assert resp.status_code == 400
    assert b"Invalid page" in resp.data


def test_tasks_create_invalid_due_at_returns_400(app, client, login):
    with app.app_context():
        admin = _create_user("admin_tasks_due", "Admin")
        db.session.commit()
        admin_id = admin.id

    login(admin_id)
    page = client.get("/tasks")
    csrf_token = _extract_csrf_token(page.data)
    resp = client.post(
        "/tasks",
        data={
            "csrf_token": csrf_token,
            "title": "invalid due",
            "priority": "medium",
            "description": "invalid datetime",
            "due_at": "not-a-date",
        },
    )
    assert resp.status_code == 400
    assert b"Invalid due_at format" in resp.data


def test_finance_csv_export_sanitizes_formula_cells(app, client, login):
    with app.app_context():
        staff = _create_user("staff_csv", "Staff")
        loc = Location(name="CSV Campus")
        db.session.add(loc)
        db.session.flush()
        tx_data = {
            "tx_type": "income",
            "payer_payee": "=2+3",
            "amount": 88.8,
            "tx_date": date(2026, 1, 2),
            "location_id": loc.id,
            "payment_method": "cash",
        }
        tx = Transaction(
            tx_type="income",
            payer_payee=tx_data["payer_payee"],
            amount=tx_data["amount"],
            tx_date=tx_data["tx_date"],
            location_id=tx_data["location_id"],
            handler_id=staff.id,
            payment_method=tx_data["payment_method"],
            category="tuition",
            description="csv security",
            status="active",
            fingerprint=make_fingerprint(tx_data),
            version=1,
            created_by_id=staff.id,
            updated_by_id=staff.id,
        )
        db.session.add(tx)
        db.session.commit()
        staff_id = staff.id

    login(staff_id)
    resp = client.get("/finance/export.csv")
    assert resp.status_code == 200
    csv_text = resp.data.decode("utf-8")
    assert "'=2+3" in csv_text


def test_export_download_enforces_domain_permissions(app, client, login):
    with app.app_context():
        staff = _create_user("staff_export", "Staff")
        instructor = _create_user("inst_export", "Instructor")
        db.session.commit()
        staff_id = staff.id
        instructor_id = instructor.id

        export_dir = Path(app.config["EXPORT_DIR"]) / f"site_{staff.site_id}"
        export_dir.mkdir(parents=True, exist_ok=True)
        tx_file = "transactions_20260401_010101.csv"
        rv_file = "reviews_20260401_010101.csv"
        (export_dir / tx_file).write_text("id\\n1\\n", encoding="utf-8")
        (export_dir / rv_file).write_text("id\\n1\\n", encoding="utf-8")

    login(instructor_id)
    center = client.get("/exports")
    assert center.status_code == 403

    denied_tx = client.get(f"/exports/download/{tx_file}")
    denied_rv = client.get(f"/exports/download/{rv_file}")
    assert denied_tx.status_code == 403
    assert denied_rv.status_code == 403

    login(staff_id)
    allowed_tx = client.get(f"/exports/download/{tx_file}")
    allowed_rv = client.get(f"/exports/download/{rv_file}")
    assert allowed_tx.status_code == 200
    assert allowed_rv.status_code == 200


def test_create_dispute_requires_related_user_or_moderator(app, client, login):
    with app.app_context():
        author = _create_user("staff_dispute_author", "Staff")
        owner = _create_user("inst_dispute_owner", "Instructor")
        outsider = _create_user("inst_dispute_out", "Instructor")
        loc = Location(name="Dispute Campus")
        db.session.add(loc)
        db.session.flush()

        trainee = Trainee(
            full_name="Student Dispute",
            phone="13800001003",
            instructor_id=owner.id,
            location_id=loc.id,
        )
        db.session.add(trainee)
        db.session.flush()

        review = Review(
            trainee_id=trainee.id,
            instructor_id=owner.id,
            author_id=author.id,
            professionalism=5,
            punctuality=4,
            vehicle_condition=4,
            overall_score=4,
            content="review for dispute scope",
            status="approved",
            created_by_id=author.id,
            updated_by_id=author.id,
        )
        db.session.add(review)
        db.session.commit()
        author_id = author.id
        outsider_id = outsider.id
        review_id = review.id

    login(outsider_id)
    outsider_page = client.get("/reviews")
    outsider_csrf = _extract_csrf_token(outsider_page.data)
    denied = client.post(
        "/reviews/disputes",
        data={
            "csrf_token": outsider_csrf,
            "review_id": review_id,
            "statement": "outsider should be forbidden",
        },
    )
    assert denied.status_code == 403

    with app.app_context():
        assert Dispute.query.count() == 0

    login(author_id)
    author_page = client.get("/reviews")
    author_csrf = _extract_csrf_token(author_page.data)
    allowed = client.post(
        "/reviews/disputes",
        data={
            "csrf_token": author_csrf,
            "review_id": review_id,
            "statement": "author dispute",
        },
    )
    assert allowed.status_code == 302

    with app.app_context():
        assert Dispute.query.count() == 1


def test_dashboard_invalid_filters_return_400(app, client, login):
    with app.app_context():
        admin = _create_user("admin_dashboard_filter", "Admin")
        db.session.commit()
        admin_id = admin.id

    login(admin_id)
    bad_start = client.get("/api/kpi?start=not-a-date")
    assert bad_start.status_code == 400

    bad_location = client.get("/drilldown/income_total?location_id=abc")
    assert bad_location.status_code == 400

    invalid_range = client.get("/?start=2026-04-10&end=2026-04-01")
    assert invalid_range.status_code == 400


def test_trainee_reassign_update_flow(app, client, login):
    with app.app_context():
        staff = _create_user("staff_trainee_edit", "Staff")
        instructor_a = _create_user("inst_trainee_a", "Instructor")
        instructor_b = _create_user("inst_trainee_b", "Instructor")
        loc_a = Location(name="Trainee Campus A")
        loc_b = Location(name="Trainee Campus B")
        db.session.add_all([loc_a, loc_b])
        db.session.flush()

        trainee = Trainee(
            full_name="Student Reassign",
            phone="13800001004",
            instructor_id=instructor_a.id,
            location_id=loc_a.id,
            created_by_id=staff.id,
            updated_by_id=staff.id,
        )
        db.session.add(trainee)
        db.session.commit()
        staff_id = staff.id
        trainee_id = trainee.id
        instructor_b_id = instructor_b.id
        loc_b_id = loc_b.id

    login(staff_id)
    edit_page = client.get(f"/trainees/{trainee_id}/edit")
    csrf_token = _extract_csrf_token(edit_page.data)
    resp = client.post(
        f"/trainees/{trainee_id}",
        data={
            "csrf_token": csrf_token,
            "full_name": "Student Reassign Updated",
            "phone": "13800001009",
            "instructor_id": str(instructor_b_id),
            "location_id": str(loc_b_id),
        },
    )
    assert resp.status_code == 302

    with app.app_context():
        trainee = db.session.get(Trainee, trainee_id)
        assert trainee.instructor_id == instructor_b_id
        assert trainee.location_id == loc_b_id


def test_trainee_create_rejects_invalid_instructor_or_location(app, client, login):
    with app.app_context():
        staff = _create_user("staff_trainee_create_guard", "Staff")
        instructor = _create_user("inst_trainee_create_guard", "Instructor")
        loc = Location(name="Trainee Create Guard Campus")
        db.session.add(loc)
        db.session.commit()
        staff_id = staff.id
        instructor_id = instructor.id
        loc_id = loc.id

    login(staff_id)
    page = client.get("/trainees/new")
    csrf_token = _extract_csrf_token(page.data)
    bad_instructor = client.post(
        "/trainees",
        data={
            "csrf_token": csrf_token,
            "full_name": "Student Invalid Instructor",
            "phone": "13800001011",
            "instructor_id": "999999",
            "location_id": str(loc_id),
        },
    )
    assert bad_instructor.status_code == 400

    page = client.get("/trainees/new")
    csrf_token = _extract_csrf_token(page.data)
    bad_location = client.post(
        "/trainees",
        data={
            "csrf_token": csrf_token,
            "full_name": "Student Invalid Location",
            "phone": "13800001012",
            "instructor_id": str(instructor_id),
            "location_id": "999999",
        },
    )
    assert bad_location.status_code == 400

    with app.app_context():
        assert Trainee.query.count() == 0


def test_review_report_returns_404_when_review_missing(app, client, login):
    with app.app_context():
        staff = _create_user("staff_report_missing", "Staff")
        db.session.commit()
        staff_id = staff.id

    login(staff_id)
    page = client.get("/reviews")
    csrf_token = _extract_csrf_token(page.data)
    resp = client.post(
        "/reviews/999999/report",
        data={"csrf_token": csrf_token, "reason": "missing review report"},
    )
    assert resp.status_code == 404


def test_finance_create_rejects_invalid_handler_or_location(app, client, login):
    with app.app_context():
        staff = _create_user("staff_fin_create_guard", "Staff")
        loc = Location(name="Finance Create Guard Campus")
        db.session.add(loc)
        db.session.commit()
        staff_id = staff.id
        loc_id = loc.id

    login(staff_id)
    page = client.get("/finance/new")
    csrf_token = _extract_csrf_token(page.data)
    bad_handler = client.post(
        "/finance",
        data={
            "csrf_token": csrf_token,
            "tx_type": "income",
            "payer_payee": "Student Guard",
            "amount": "1888",
            "tx_date": "2026-04-01",
            "location_id": str(loc_id),
            "handler_id": "999999",
            "payment_method": "cash",
            "category": "tuition",
            "description": "invalid handler",
        },
    )
    assert bad_handler.status_code == 302

    page = client.get("/finance/new")
    csrf_token = _extract_csrf_token(page.data)
    bad_location = client.post(
        "/finance",
        data={
            "csrf_token": csrf_token,
            "tx_type": "income",
            "payer_payee": "Student Guard",
            "amount": "1888",
            "tx_date": "2026-04-01",
            "location_id": "999999",
            "handler_id": str(staff_id),
            "payment_method": "cash",
            "category": "tuition",
            "description": "invalid location",
        },
    )
    assert bad_location.status_code == 302

    with app.app_context():
        assert Transaction.query.count() == 0


def test_finance_create_rejects_invalid_tx_type(app, client, login):
    with app.app_context():
        staff = _create_user("staff_fin_invalid_type", "Staff")
        loc = Location(name="Finance Type Guard Campus")
        db.session.add(loc)
        db.session.commit()
        staff_id = staff.id
        loc_id = loc.id

    login(staff_id)
    page = client.get("/finance/new")
    csrf_token = _extract_csrf_token(page.data)
    resp = client.post(
        "/finance",
        data={
            "csrf_token": csrf_token,
            "tx_type": "transfer",
            "payer_payee": "Student Invalid Type",
            "amount": "1288",
            "tx_date": "2026-04-01",
            "location_id": str(loc_id),
            "handler_id": str(staff_id),
            "payment_method": "cash",
            "category": "tuition",
            "description": "invalid tx_type",
        },
    )
    assert resp.status_code == 302

    with app.app_context():
        assert Transaction.query.count() == 0


def test_tasks_create_rejects_invalid_assignee(app, client, login):
    with app.app_context():
        admin = _create_user("admin_task_bad_assignee", "Admin")
        db.session.commit()
        admin_id = admin.id

    login(admin_id)
    page = client.get("/tasks")
    csrf_token = _extract_csrf_token(page.data)
    resp = client.post(
        "/tasks",
        data={
            "csrf_token": csrf_token,
            "title": "invalid assignee test",
            "priority": "medium",
            "description": "assignee guard",
            "assignee_id": "999999",
        },
    )
    assert resp.status_code == 400
    assert b"Assignee not found" in resp.data


def test_dashboard_supports_new_kpi_drilldown_metrics(app, client, login):
    with app.app_context():
        admin = _create_user("admin_dashboard_new_metrics", "Admin")
        db.session.commit()
        admin_id = admin.id

    login(admin_id)
    for metric in ["approval_turnaround_hours", "retention_rate", "retraining_rate"]:
        resp = client.get(f"/drilldown/{metric}")
        assert resp.status_code == 200


def test_users_create_rejects_invalid_role(app, client, login):
    with app.app_context():
        admin = _create_user("admin_invalid_role_create", "Admin")
        db.session.commit()
        admin_id = admin.id

    login(admin_id)
    form = client.get("/users/new")
    csrf_token = _extract_csrf_token(form.data)
    resp = client.post(
        "/users",
        data={
            "csrf_token": csrf_token,
            "username": "bad_role_user",
            "full_name": "Bad Role User",
            "role": "SuperAdmin",
            "password": "StrongPass@12345",
        },
    )
    assert resp.status_code == 400

    with app.app_context():
        assert User.query.filter_by(username="bad_role_user").first() is None


def test_users_update_rejects_invalid_role(app, client, login):
    with app.app_context():
        admin = _create_user("admin_invalid_role_update", "Admin")
        target = _create_user("target_invalid_role_update", "Staff")
        db.session.commit()
        admin_id = admin.id
        target_id = target.id

    login(admin_id)
    form = client.get(f"/users/{target_id}/edit")
    csrf_token = _extract_csrf_token(form.data)
    resp = client.post(
        f"/users/{target_id}",
        data={
            "csrf_token": csrf_token,
            "full_name": "Target User Updated",
            "role": "RoleNotAllowed",
            "is_active": "on",
        },
    )
    assert resp.status_code == 400

    with app.app_context():
        target = db.session.get(User, target_id)
        assert target.role == "Staff"


def test_users_create_duplicate_username_returns_400(app, client, login):
    with app.app_context():
        admin = _create_user("admin_user_duplicate", "Admin")
        existing = _create_user("existing_user_dup", "Staff")
        db.session.commit()
        admin_id = admin.id
        existing_username = existing.username

    login(admin_id)
    form = client.get("/users/new")
    csrf_token = _extract_csrf_token(form.data)
    resp = client.post(
        "/users",
        data={
            "csrf_token": csrf_token,
            "username": existing_username,
            "full_name": "Duplicate Candidate",
            "role": "Staff",
            "password": "StrongPass@12345",
        },
    )
    assert resp.status_code == 400

    with app.app_context():
        assert User.query.filter_by(username=existing_username).count() == 1


def test_review_like_returns_404_for_missing_review(app, client, login):
    with app.app_context():
        staff = _create_user("staff_like_missing_review", "Staff")
        db.session.commit()
        staff_id = staff.id

    login(staff_id)
    page = client.get("/reviews")
    csrf_token = _extract_csrf_token(page.data)
    resp = client.post(
        "/reviews/999999/like",
        data={"csrf_token": csrf_token},
    )
    assert resp.status_code == 404


def test_customer_cannot_like_or_report_reviews(app, client, login):
    with app.app_context():
        customer = _create_user("customer_review_mutation", "Customer")
        staff = _create_user("staff_review_mutation", "Staff")
        instructor = _create_user("inst_review_mutation", "Instructor")
        loc = Location(name="Review Mutation Campus")
        db.session.add(loc)
        db.session.flush()
        trainee = Trainee(
            full_name="Review Mutation Trainee",
            phone="13800001077",
            instructor_id=instructor.id,
            location_id=loc.id,
        )
        db.session.add(trainee)
        db.session.flush()
        review = Review(
            trainee_id=trainee.id,
            instructor_id=instructor.id,
            author_id=staff.id,
            professionalism=5,
            punctuality=5,
            vehicle_condition=5,
            overall_score=5,
            content="mutable review",
            status="approved",
            created_by_id=staff.id,
            updated_by_id=staff.id,
        )
        db.session.add(review)
        db.session.commit()
        customer_id = customer.id
        review_id = review.id

    login(customer_id)
    page = client.get("/reviews/new")
    csrf_token = _extract_csrf_token(page.data)

    like_resp = client.post(
        f"/reviews/{review_id}/like",
        data={"csrf_token": csrf_token},
    )
    assert like_resp.status_code == 403

    report_resp = client.post(
        f"/reviews/{review_id}/report",
        data={"csrf_token": csrf_token, "reason": "not allowed"},
    )
    assert report_resp.status_code == 403

    with app.app_context():
        assert ReviewLike.query.count() == 0
        assert ReviewReport.query.count() == 0


def test_dashboard_and_tasks_hx_request_return_partials(app, client, login):
    with app.app_context():
        admin = _create_user("admin_hx_partial", "Admin")
        db.session.commit()
        admin_id = admin.id

    login(admin_id)
    dashboard = client.get("/", headers={"HX-Request": "true"})
    assert dashboard.status_code == 200
    dashboard_html = dashboard.data.decode("utf-8")
    assert '<div class="kpi-grid">' in dashboard_html
    assert "<html" not in dashboard_html.lower()

    tasks = client.get("/tasks", headers={"HX-Request": "true"})
    assert tasks.status_code == 200
    tasks_html = tasks.data.decode("utf-8")
    assert "<table>" in tasks_html
    assert "Task Center" not in tasks_html


def test_htmx_lite_sets_hx_request_header(app):
    js_path = Path(app.root_path) / "static" / "htmx-lite.js"
    script = js_path.read_text(encoding="utf-8")
    assert '"HX-Request": "true"' in script
    assert 'headers["HX-Target"] = targetSel' in script


def test_notifications_demo_send_requires_manage_permission(app, client, login):
    with app.app_context():
        admin = _create_user("admin_notify_demo", "Admin")
        staff = _create_user("staff_notify_demo", "Staff")
        db.session.commit()
        admin_id = admin.id
        staff_id = staff.id

    login(staff_id)
    staff_page = client.get("/notifications")
    staff_csrf = _extract_csrf_token(staff_page.data)
    denied = client.post(
        "/notifications/demo-send",
        data={
            "csrf_token": staff_csrf,
            "user_id": str(admin_id),
            "event_type": "report.generated",
            "title": "demo",
            "content": "demo content",
            "reason": "permission check",
        },
    )
    assert denied.status_code == 403

    login(admin_id)
    admin_page = client.get("/notifications")
    admin_csrf = _extract_csrf_token(admin_page.data)
    allowed = client.post(
        "/notifications/demo-send",
        data={
            "csrf_token": admin_csrf,
            "user_id": str(staff_id),
            "event_type": "report.generated",
            "title": "demo",
            "content": "demo content",
            "reason": "admin trigger",
        },
    )
    assert allowed.status_code == 302

    with app.app_context():
        assert Notification.query.filter_by(user_id=staff_id).count() == 1


def test_finance_import_preview_and_confirm_creates_transaction(app, client, login):
    with app.app_context():
        staff = _create_user("staff_import_confirm", "Staff")
        loc = Location(name="Import Confirm Campus")
        db.session.add(loc)
        db.session.commit()
        staff_id = staff.id
        loc_id = loc.id

    login(staff_id)
    finance_page = client.get("/finance")
    csrf_token = _extract_csrf_token(finance_page.data)
    csv_content = (
        "tx_type,payer_payee,amount,tx_date,location_id,handler_id,payment_method,category,description\n"
        f"income,Import Student,1200,2026-04-01,{loc_id},{staff_id},cash,tuition,import test\n"
    )
    preview = client.post(
        "/finance/import/preview",
        data={
            "csrf_token": csrf_token,
            "file": (BytesIO(csv_content.encode("utf-8")), "import.csv"),
        },
        content_type="multipart/form-data",
    )
    assert preview.status_code == 200
    batch_match = re.search(
        r'name="batch_id" value="(\d+)"', preview.data.decode("utf-8")
    )
    assert batch_match is not None
    batch_id = batch_match.group(1)

    confirm = client.post(
        "/finance/import/confirm",
        data={"csrf_token": csrf_token, "batch_id": batch_id},
    )
    assert confirm.status_code == 200
    assert b"Imported: 1" in confirm.data

    with app.app_context():
        assert Transaction.query.count() == 1


def test_finance_import_confirm_records_duplicate_decision(app, client, login):
    with app.app_context():
        staff = _create_user("staff_import_dedupe", "Staff")
        loc = Location(name="Import Dedupe Campus")
        db.session.add(loc)
        db.session.flush()

        existing_data = {
            "tx_type": "income",
            "payer_payee": "Import Dedupe Student",
            "amount": 900.0,
            "tx_date": date(2026, 4, 1),
            "location_id": loc.id,
            "payment_method": "cash",
        }
        existing = Transaction(
            tx_type=existing_data["tx_type"],
            payer_payee=existing_data["payer_payee"],
            amount=existing_data["amount"],
            tx_date=existing_data["tx_date"],
            location_id=existing_data["location_id"],
            handler_id=staff.id,
            payment_method=existing_data["payment_method"],
            category="tuition",
            description="existing duplicate",
            status="active",
            fingerprint=make_fingerprint(existing_data),
            version=1,
            created_by_id=staff.id,
            updated_by_id=staff.id,
        )
        db.session.add(existing)
        db.session.commit()
        staff_id = staff.id
        loc_id = loc.id
        existing_tx_id = existing.id

    login(staff_id)
    finance_page = client.get("/finance")
    csrf_token = _extract_csrf_token(finance_page.data)
    csv_content = (
        "tx_type,payer_payee,amount,tx_date,location_id,handler_id,payment_method,category,description\n"
        f"income,Import Dedupe Student,900,2026-04-01,{loc_id},{staff_id},cash,tuition,duplicate row\n"
    )
    preview = client.post(
        "/finance/import/preview",
        data={
            "csrf_token": csrf_token,
            "file": (BytesIO(csv_content.encode("utf-8")), "import.csv"),
        },
        content_type="multipart/form-data",
    )
    assert preview.status_code == 200

    batch_match = re.search(
        r'name="batch_id" value="(\d+)"', preview.data.decode("utf-8")
    )
    assert batch_match is not None
    batch_id = batch_match.group(1)

    confirm = client.post(
        "/finance/import/confirm",
        data={
            "csrf_token": csrf_token,
            "batch_id": batch_id,
            "duplicate_decision": "merge",
            "merge_target_tx_id": str(existing_tx_id),
        },
    )
    assert confirm.status_code == 200

    with app.app_context():
        assert DuplicateDecision.query.filter_by(context="import").count() == 1


def test_finance_import_confirm_rejects_invalid_merge_target(app, client, login):
    with app.app_context():
        staff = _create_user("staff_import_invalid_merge_target", "Staff")
        loc = Location(name="Import Invalid Merge Target Campus")
        db.session.add(loc)
        db.session.flush()

        existing_data = {
            "tx_type": "income",
            "payer_payee": "Import Invalid Merge",
            "amount": 700.0,
            "tx_date": date(2026, 4, 2),
            "location_id": loc.id,
            "payment_method": "cash",
        }
        db.session.add(
            Transaction(
                tx_type=existing_data["tx_type"],
                payer_payee=existing_data["payer_payee"],
                amount=existing_data["amount"],
                tx_date=existing_data["tx_date"],
                location_id=existing_data["location_id"],
                handler_id=staff.id,
                payment_method=existing_data["payment_method"],
                category="tuition",
                description="existing duplicate",
                status="active",
                fingerprint=make_fingerprint(existing_data),
                version=1,
                created_by_id=staff.id,
                updated_by_id=staff.id,
            )
        )
        db.session.commit()
        staff_id = staff.id
        loc_id = loc.id

    login(staff_id)
    finance_page = client.get("/finance")
    csrf_token = _extract_csrf_token(finance_page.data)
    csv_content = (
        "tx_type,payer_payee,amount,tx_date,location_id,handler_id,payment_method,category,description\n"
        f"income,Import Invalid Merge,700,2026-04-02,{loc_id},{staff_id},cash,tuition,duplicate row\n"
    )
    preview = client.post(
        "/finance/import/preview",
        data={
            "csrf_token": csrf_token,
            "file": (BytesIO(csv_content.encode("utf-8")), "import.csv"),
        },
        content_type="multipart/form-data",
    )
    assert preview.status_code == 200

    batch_match = re.search(
        r'name="batch_id" value="(\d+)"', preview.data.decode("utf-8")
    )
    assert batch_match is not None
    batch_id = batch_match.group(1)

    confirm = client.post(
        "/finance/import/confirm",
        data={
            "csrf_token": csrf_token,
            "batch_id": batch_id,
            "duplicate_decision": "merge",
            "merge_target_tx_id": "999999",
        },
    )
    assert confirm.status_code == 422
    assert confirm.is_json
    assert confirm.get_json()["code"] == "invalid_merge_target"
    assert "merge_target_tx_id not found" in confirm.get_json()["error"]

    with app.app_context():
        batch = db.session.get(ImportBatch, int(batch_id))
        assert batch.status == "preview"
        assert DuplicateDecision.query.filter_by(batch_id=int(batch_id)).count() == 0


def test_finance_import_confirm_rejects_cross_site_merge_target(app, client, login):
    with app.app_context():
        if not db.session.get(Site, 2):
            db.session.add(Site(id=2, name="Site B"))
            db.session.flush()

        staff_a = User(
            username="staff_import_cross_site_a",
            full_name="staff_import_cross_site_a",
            role="Staff",
            site_id=1,
            is_active=True,
        )
        staff_a.set_password("StrongPass@12345")
        staff_b = User(
            username="staff_import_cross_site_b",
            full_name="staff_import_cross_site_b",
            role="Staff",
            site_id=2,
            is_active=True,
        )
        staff_b.set_password("StrongPass@12345")
        db.session.add(staff_a)
        db.session.add(staff_b)
        db.session.flush()

        loc_a = Location(name="Import Cross Site A Campus", site_id=1)
        loc_b = Location(name="Import Cross Site B Campus", site_id=2)
        db.session.add(loc_a)
        db.session.add(loc_b)
        db.session.flush()

        existing_data = {
            "tx_type": "income",
            "payer_payee": "Cross Site Merge Student",
            "amount": 700.0,
            "tx_date": date(2026, 4, 2),
            "location_id": loc_a.id,
            "payment_method": "cash",
        }
        db.session.add(
            Transaction(
                site_id=1,
                tx_type=existing_data["tx_type"],
                payer_payee=existing_data["payer_payee"],
                amount=existing_data["amount"],
                tx_date=existing_data["tx_date"],
                location_id=existing_data["location_id"],
                handler_id=staff_a.id,
                payment_method=existing_data["payment_method"],
                category="tuition",
                description="existing duplicate",
                status="active",
                fingerprint=make_fingerprint(existing_data),
                version=1,
                created_by_id=staff_a.id,
                updated_by_id=staff_a.id,
            )
        )
        cross_site_target = Transaction(
            site_id=2,
            tx_type="income",
            payer_payee="Cross Site Target",
            amount=500,
            tx_date=date(2026, 4, 3),
            location_id=loc_b.id,
            handler_id=staff_b.id,
            payment_method="cash",
            category="tuition",
            description="site b target",
            status="active",
            fingerprint="cross-site-target",
            version=1,
            created_by_id=staff_b.id,
            updated_by_id=staff_b.id,
        )
        db.session.add(cross_site_target)
        db.session.commit()
        staff_a_id = staff_a.id
        loc_a_id = loc_a.id
        cross_site_target_id = cross_site_target.id

    login(staff_a_id)
    finance_page = client.get("/finance")
    csrf_token = _extract_csrf_token(finance_page.data)
    csv_content = (
        "tx_type,payer_payee,amount,tx_date,location_id,handler_id,payment_method,category,description\n"
        f"income,Cross Site Merge Student,700,2026-04-02,{loc_a_id},{staff_a_id},cash,tuition,duplicate row\n"
    )
    preview = client.post(
        "/finance/import/preview",
        data={
            "csrf_token": csrf_token,
            "file": (BytesIO(csv_content.encode("utf-8")), "import.csv"),
        },
        content_type="multipart/form-data",
    )
    assert preview.status_code == 200

    batch_match = re.search(
        r'name="batch_id" value="(\d+)"', preview.data.decode("utf-8")
    )
    assert batch_match is not None
    batch_id = batch_match.group(1)

    confirm = client.post(
        "/finance/import/confirm",
        data={
            "csrf_token": csrf_token,
            "batch_id": batch_id,
            "duplicate_decision": "merge",
            "merge_target_tx_id": str(cross_site_target_id),
        },
    )
    assert confirm.status_code == 422
    assert confirm.is_json
    assert confirm.get_json()["code"] == "invalid_merge_target"


def test_finance_import_confirm_rejects_legacy_dedupe_confirmed_param(
    app, client, login
):
    with app.app_context():
        staff = _create_user("staff_import_legacy_dedupe", "Staff")
        loc = Location(name="Import Legacy Dedupe Campus")
        db.session.add(loc)
        db.session.flush()

        existing_data = {
            "tx_type": "income",
            "payer_payee": "Legacy Dedupe Student",
            "amount": 650.0,
            "tx_date": date(2026, 4, 11),
            "location_id": loc.id,
            "payment_method": "cash",
        }
        db.session.add(
            Transaction(
                tx_type=existing_data["tx_type"],
                payer_payee=existing_data["payer_payee"],
                amount=existing_data["amount"],
                tx_date=existing_data["tx_date"],
                location_id=existing_data["location_id"],
                handler_id=staff.id,
                payment_method=existing_data["payment_method"],
                category="tuition",
                description="existing duplicate",
                status="active",
                fingerprint=make_fingerprint(existing_data),
                version=1,
                created_by_id=staff.id,
                updated_by_id=staff.id,
            )
        )
        db.session.commit()
        staff_id = staff.id
        loc_id = loc.id

    login(staff_id)
    finance_page = client.get("/finance")
    csrf_token = _extract_csrf_token(finance_page.data)
    csv_content = (
        "tx_type,payer_payee,amount,tx_date,location_id,handler_id,payment_method,category,description\n"
        f"income,Legacy Dedupe Student,650,2026-04-11,{loc_id},{staff_id},cash,tuition,duplicate row\n"
    )
    preview = client.post(
        "/finance/import/preview",
        data={
            "csrf_token": csrf_token,
            "file": (BytesIO(csv_content.encode("utf-8")), "import.csv"),
        },
        content_type="multipart/form-data",
    )
    assert preview.status_code == 200

    batch_match = re.search(
        r'name="batch_id" value="(\d+)"', preview.data.decode("utf-8")
    )
    assert batch_match is not None
    batch_id = batch_match.group(1)

    confirm = client.post(
        "/finance/import/confirm",
        data={
            "csrf_token": csrf_token,
            "batch_id": batch_id,
            "dedupe_confirmed": "yes",
        },
    )
    assert confirm.status_code == 400
    assert confirm.is_json
    assert confirm.get_json()["code"] == "invalid_request"
    assert "dedupe_confirmed is not supported" in confirm.get_json()["error"]


def test_public_review_ip_rate_limit_blocks_identity_rotation(app, client):
    with app.app_context():
        instructor = _create_user("inst_public_ip_limit", "Instructor")
        loc = Location(name="Public IP Limit Campus")
        db.session.add(loc)
        db.session.flush()
        trainee = Trainee(
            full_name="Student Public IP Limit",
            phone="13800001051",
            instructor_id=instructor.id,
            location_id=loc.id,
        )
        db.session.add(trainee)
        db.session.commit()
        trainee_id = trainee.id
        instructor_id = instructor.id

    app.config["PUBLIC_REVIEW_SUBMIT_TOKEN"] = "public-token-rate-limit"
    app.config["PUBLIC_REVIEW_IP_RATE_LIMIT_PER_HOUR"] = 1

    public_form = client.get("/reviews/public")
    csrf_token = _extract_csrf_token(public_form.data)

    first = client.post(
        "/reviews/public",
        data={
            "csrf_token": csrf_token,
            "submit_token": "public-token-rate-limit",
            "customer_key": "alpha-customer",
            "trainee_id": str(trainee_id),
            "instructor_id": str(instructor_id),
            "professionalism": "5",
            "punctuality": "5",
            "vehicle_condition": "5",
            "overall_score": "5",
            "content": "first public review",
        },
    )
    assert first.status_code == 201

    second = client.post(
        "/reviews/public",
        data={
            "csrf_token": csrf_token,
            "submit_token": "public-token-rate-limit",
            "customer_key": "beta-customer",
            "trainee_id": str(trainee_id),
            "instructor_id": str(instructor_id),
            "professionalism": "5",
            "punctuality": "5",
            "vehicle_condition": "5",
            "overall_score": "5",
            "content": "second public review",
        },
    )
    assert second.status_code == 429


def test_public_review_rate_limit_ignores_spoofed_x_forwarded_for_by_default(
    app, client
):
    with app.app_context():
        instructor = _create_user("inst_public_ip_spoof", "Instructor")
        loc = Location(name="Public IP Spoof Campus")
        db.session.add(loc)
        db.session.flush()
        trainee = Trainee(
            full_name="Student Public IP Spoof",
            phone="13800001052",
            instructor_id=instructor.id,
            location_id=loc.id,
        )
        db.session.add(trainee)
        db.session.commit()
        trainee_id = trainee.id
        instructor_id = instructor.id

    app.config["PUBLIC_REVIEW_SUBMIT_TOKEN"] = "public-token-ip-spoof"
    app.config["PUBLIC_REVIEW_IP_RATE_LIMIT_PER_HOUR"] = 1
    app.config["TRUST_PROXY_HEADERS"] = False

    public_form = client.get("/reviews/public")
    csrf_token = _extract_csrf_token(public_form.data)

    first = client.post(
        "/reviews/public",
        headers={"X-Forwarded-For": "203.0.113.10"},
        data={
            "csrf_token": csrf_token,
            "submit_token": "public-token-ip-spoof",
            "customer_key": "spoof-a",
            "trainee_id": str(trainee_id),
            "instructor_id": str(instructor_id),
            "professionalism": "5",
            "punctuality": "5",
            "vehicle_condition": "5",
            "overall_score": "5",
            "content": "first spoof attempt",
        },
    )
    assert first.status_code == 201

    second = client.post(
        "/reviews/public",
        headers={"X-Forwarded-For": "198.51.100.20"},
        data={
            "csrf_token": csrf_token,
            "submit_token": "public-token-ip-spoof",
            "customer_key": "spoof-b",
            "trainee_id": str(trainee_id),
            "instructor_id": str(instructor_id),
            "professionalism": "5",
            "punctuality": "5",
            "vehicle_condition": "5",
            "overall_score": "5",
            "content": "second spoof attempt",
        },
    )
    assert second.status_code == 429


def test_public_review_rate_limit_ignores_spoofed_header_when_remote_not_trusted(
    app, client
):
    with app.app_context():
        instructor = _create_user("inst_public_ip_trust_check", "Instructor")
        loc = Location(name="Public IP Trust Check Campus")
        db.session.add(loc)
        db.session.flush()
        trainee = Trainee(
            full_name="Student Public IP Trust Check",
            phone="13800001053",
            instructor_id=instructor.id,
            location_id=loc.id,
        )
        db.session.add(trainee)
        db.session.commit()
        trainee_id = trainee.id
        instructor_id = instructor.id

    app.config["PUBLIC_REVIEW_SUBMIT_TOKEN"] = "public-token-trust-check"
    app.config["PUBLIC_REVIEW_IP_RATE_LIMIT_PER_HOUR"] = 1
    app.config["TRUST_PROXY_HEADERS"] = True
    app.config["TRUSTED_PROXY_CIDRS"] = ["10.0.0.0/8"]

    public_form = client.get("/reviews/public")
    csrf_token = _extract_csrf_token(public_form.data)

    first = client.post(
        "/reviews/public",
        headers={"X-Forwarded-For": "203.0.113.30"},
        data={
            "csrf_token": csrf_token,
            "submit_token": "public-token-trust-check",
            "customer_key": "trust-a",
            "trainee_id": str(trainee_id),
            "instructor_id": str(instructor_id),
            "professionalism": "5",
            "punctuality": "5",
            "vehicle_condition": "5",
            "overall_score": "5",
            "content": "first trust check",
        },
    )
    assert first.status_code == 201

    second = client.post(
        "/reviews/public",
        headers={"X-Forwarded-For": "198.51.100.40"},
        data={
            "csrf_token": csrf_token,
            "submit_token": "public-token-trust-check",
            "customer_key": "trust-b",
            "trainee_id": str(trainee_id),
            "instructor_id": str(instructor_id),
            "professionalism": "5",
            "punctuality": "5",
            "vehicle_condition": "5",
            "overall_score": "5",
            "content": "second trust check",
        },
    )
    assert second.status_code == 429


def test_public_review_rate_limit_rejects_multi_hop_forwarded_chain(app, client):
    with app.app_context():
        instructor = _create_user("inst_public_ip_multi_hop", "Instructor")
        loc = Location(name="Public IP Multi Hop Campus")
        db.session.add(loc)
        db.session.flush()
        trainee = Trainee(
            full_name="Student Public IP Multi Hop",
            phone="13800001054",
            instructor_id=instructor.id,
            location_id=loc.id,
        )
        db.session.add(trainee)
        db.session.commit()
        trainee_id = trainee.id
        instructor_id = instructor.id

    app.config["PUBLIC_REVIEW_SUBMIT_TOKEN"] = "public-token-multi-hop"
    app.config["PUBLIC_REVIEW_IP_RATE_LIMIT_PER_HOUR"] = 1
    app.config["TRUST_PROXY_HEADERS"] = True
    app.config["TRUSTED_PROXY_CIDRS"] = ["127.0.0.0/8"]

    public_form = client.get("/reviews/public")
    csrf_token = _extract_csrf_token(public_form.data)

    first = client.post(
        "/reviews/public",
        environ_overrides={"REMOTE_ADDR": "127.0.0.1"},
        headers={"X-Forwarded-For": "203.0.113.30, 198.51.100.10"},
        data={
            "csrf_token": csrf_token,
            "submit_token": "public-token-multi-hop",
            "customer_key": "multi-hop-a",
            "trainee_id": str(trainee_id),
            "instructor_id": str(instructor_id),
            "professionalism": "5",
            "punctuality": "5",
            "vehicle_condition": "5",
            "overall_score": "5",
            "content": "first multi hop attempt",
        },
    )
    assert first.status_code == 201

    second = client.post(
        "/reviews/public",
        environ_overrides={"REMOTE_ADDR": "127.0.0.1"},
        headers={"X-Forwarded-For": "198.51.100.40, 203.0.113.50"},
        data={
            "csrf_token": csrf_token,
            "submit_token": "public-token-multi-hop",
            "customer_key": "multi-hop-b",
            "trainee_id": str(trainee_id),
            "instructor_id": str(instructor_id),
            "professionalism": "5",
            "punctuality": "5",
            "vehicle_condition": "5",
            "overall_score": "5",
            "content": "second multi hop attempt",
        },
    )
    assert second.status_code == 429


def test_public_review_rate_limit_uses_single_hop_forwarded_ip_when_remote_trusted(
    app, client
):
    with app.app_context():
        instructor = _create_user("inst_public_ip_single_hop", "Instructor")
        loc = Location(name="Public IP Single Hop Campus")
        db.session.add(loc)
        db.session.flush()
        trainee = Trainee(
            full_name="Student Public IP Single Hop",
            phone="13800001055",
            instructor_id=instructor.id,
            location_id=loc.id,
        )
        db.session.add(trainee)
        db.session.commit()
        trainee_id = trainee.id
        instructor_id = instructor.id

    app.config["PUBLIC_REVIEW_SUBMIT_TOKEN"] = "public-token-single-hop"
    app.config["PUBLIC_REVIEW_IP_RATE_LIMIT_PER_HOUR"] = 1
    app.config["TRUST_PROXY_HEADERS"] = True
    app.config["TRUSTED_PROXY_CIDRS"] = ["127.0.0.0/8"]

    public_form = client.get("/reviews/public")
    csrf_token = _extract_csrf_token(public_form.data)

    first = client.post(
        "/reviews/public",
        environ_overrides={"REMOTE_ADDR": "127.0.0.1"},
        headers={"X-Forwarded-For": "203.0.113.11"},
        data={
            "csrf_token": csrf_token,
            "submit_token": "public-token-single-hop",
            "customer_key": "single-hop-a",
            "trainee_id": str(trainee_id),
            "instructor_id": str(instructor_id),
            "professionalism": "5",
            "punctuality": "5",
            "vehicle_condition": "5",
            "overall_score": "5",
            "content": "first single hop attempt",
        },
    )
    assert first.status_code == 201

    second = client.post(
        "/reviews/public",
        environ_overrides={"REMOTE_ADDR": "127.0.0.1"},
        headers={"X-Forwarded-For": "198.51.100.12"},
        data={
            "csrf_token": csrf_token,
            "submit_token": "public-token-single-hop",
            "customer_key": "single-hop-b",
            "trainee_id": str(trainee_id),
            "instructor_id": str(instructor_id),
            "professionalism": "5",
            "punctuality": "5",
            "vehicle_condition": "5",
            "overall_score": "5",
            "content": "second single hop attempt",
        },
    )
    assert second.status_code == 201


def test_public_review_site_scoped_token_enforced(app, client):
    with app.app_context():
        if not db.session.get(Site, 2):
            db.session.add(Site(id=2, name="Site B"))
            db.session.flush()

        instructor_a = _create_user("inst_public_token_site_a", "Instructor", site_id=1)
        instructor_b = _create_user("inst_public_token_site_b", "Instructor", site_id=2)
        loc_a = Location(name="Public Token Site A Campus", site_id=1)
        loc_b = Location(name="Public Token Site B Campus", site_id=2)
        db.session.add_all([loc_a, loc_b])
        db.session.flush()
        trainee_a = Trainee(
            site_id=1,
            full_name="Public Token Student A",
            phone="13800001071",
            instructor_id=instructor_a.id,
            location_id=loc_a.id,
        )
        trainee_b = Trainee(
            site_id=2,
            full_name="Public Token Student B",
            phone="13800001072",
            instructor_id=instructor_b.id,
            location_id=loc_b.id,
        )
        db.session.add_all([trainee_a, trainee_b])
        db.session.commit()
        trainee_a_id = trainee_a.id
        instructor_a_id = instructor_a.id
        trainee_b_id = trainee_b.id
        instructor_b_id = instructor_b.id

    app.config["PUBLIC_REVIEW_SUBMIT_TOKEN"] = "legacy-fallback"
    app.config["PUBLIC_REVIEW_SITE_TOKENS"] = {"1": "site-token-a", "2": "site-token-b"}

    public_form = client.get("/reviews/public")
    csrf_token = _extract_csrf_token(public_form.data)

    wrong_site_token = client.post(
        "/reviews/public",
        data={
            "csrf_token": csrf_token,
            "submit_token": "site-token-b",
            "customer_key": "token-mismatch-a",
            "trainee_id": str(trainee_a_id),
            "instructor_id": str(instructor_a_id),
            "professionalism": "5",
            "punctuality": "5",
            "vehicle_condition": "5",
            "overall_score": "5",
            "content": "wrong site token",
        },
    )
    assert wrong_site_token.status_code == 403

    valid_site_token = client.post(
        "/reviews/public",
        data={
            "csrf_token": csrf_token,
            "submit_token": "site-token-a",
            "customer_key": "token-match-a",
            "trainee_id": str(trainee_a_id),
            "instructor_id": str(instructor_a_id),
            "professionalism": "5",
            "punctuality": "5",
            "vehicle_condition": "5",
            "overall_score": "5",
            "content": "correct site token",
        },
    )
    assert valid_site_token.status_code == 201

    valid_site_b_token = client.post(
        "/reviews/public",
        data={
            "csrf_token": csrf_token,
            "submit_token": "site-token-b",
            "customer_key": "token-match-b",
            "trainee_id": str(trainee_b_id),
            "instructor_id": str(instructor_b_id),
            "professionalism": "5",
            "punctuality": "5",
            "vehicle_condition": "5",
            "overall_score": "5",
            "content": "correct site token b",
        },
    )
    assert valid_site_b_token.status_code == 201


def test_public_review_fails_closed_when_site_token_missing(app, client):
    with app.app_context():
        instructor = _create_user("inst_public_token_missing", "Instructor", site_id=1)
        loc = Location(name="Public Token Missing Campus", site_id=1)
        db.session.add(loc)
        db.session.flush()
        trainee = Trainee(
            site_id=1,
            full_name="Public Token Missing Student",
            phone="13800001075",
            instructor_id=instructor.id,
            location_id=loc.id,
        )
        db.session.add(trainee)
        db.session.commit()
        trainee_id = trainee.id
        instructor_id = instructor.id

    app.config["PUBLIC_REVIEW_SITE_TOKENS"] = {}
    app.config["PUBLIC_REVIEW_SUBMIT_TOKEN"] = "legacy-global-token"
    app.config["ALLOW_GLOBAL_PUBLIC_REVIEW_TOKEN"] = False

    public_form = client.get("/reviews/public")
    csrf_token = _extract_csrf_token(public_form.data)
    resp = client.post(
        "/reviews/public",
        data={
            "csrf_token": csrf_token,
            "submit_token": "legacy-global-token",
            "customer_key": "missing-site-token",
            "trainee_id": str(trainee_id),
            "instructor_id": str(instructor_id),
            "professionalism": "5",
            "punctuality": "5",
            "vehicle_condition": "5",
            "overall_score": "5",
            "content": "must fail closed",
        },
    )
    assert resp.status_code == 403


def test_public_review_rate_limit_isolated_per_site(app, client):
    with app.app_context():
        if not db.session.get(Site, 2):
            db.session.add(Site(id=2, name="Site B"))
            db.session.flush()

        instructor_a = _create_user("inst_public_rl_site_a", "Instructor", site_id=1)
        instructor_b = _create_user("inst_public_rl_site_b", "Instructor", site_id=2)
        loc_a = Location(name="Public RL Site A Campus", site_id=1)
        loc_b = Location(name="Public RL Site B Campus", site_id=2)
        db.session.add_all([loc_a, loc_b])
        db.session.flush()
        trainee_a = Trainee(
            site_id=1,
            full_name="Public RL Student A",
            phone="13800001073",
            instructor_id=instructor_a.id,
            location_id=loc_a.id,
        )
        trainee_b = Trainee(
            site_id=2,
            full_name="Public RL Student B",
            phone="13800001074",
            instructor_id=instructor_b.id,
            location_id=loc_b.id,
        )
        db.session.add_all([trainee_a, trainee_b])
        db.session.commit()
        trainee_a_id = trainee_a.id
        instructor_a_id = instructor_a.id
        trainee_b_id = trainee_b.id
        instructor_b_id = instructor_b.id

    app.config["PUBLIC_REVIEW_SITE_TOKENS"] = {
        "1": "rate-limit-site-a",
        "2": "rate-limit-site-b",
    }
    app.config["PUBLIC_REVIEW_SUBMIT_TOKEN"] = ""
    app.config["PUBLIC_REVIEW_IP_RATE_LIMIT_PER_HOUR"] = 1

    public_form = client.get("/reviews/public")
    csrf_token = _extract_csrf_token(public_form.data)

    first_site_a = client.post(
        "/reviews/public",
        environ_overrides={"REMOTE_ADDR": "198.51.100.99"},
        data={
            "csrf_token": csrf_token,
            "submit_token": "rate-limit-site-a",
            "customer_key": "rl-a-1",
            "trainee_id": str(trainee_a_id),
            "instructor_id": str(instructor_a_id),
            "professionalism": "5",
            "punctuality": "5",
            "vehicle_condition": "5",
            "overall_score": "5",
            "content": "first site a",
        },
    )
    assert first_site_a.status_code == 201

    second_site_a = client.post(
        "/reviews/public",
        environ_overrides={"REMOTE_ADDR": "198.51.100.99"},
        data={
            "csrf_token": csrf_token,
            "submit_token": "rate-limit-site-a",
            "customer_key": "rl-a-2",
            "trainee_id": str(trainee_a_id),
            "instructor_id": str(instructor_a_id),
            "professionalism": "5",
            "punctuality": "5",
            "vehicle_condition": "5",
            "overall_score": "5",
            "content": "second site a blocked",
        },
    )
    assert second_site_a.status_code == 429

    first_site_b_same_ip = client.post(
        "/reviews/public",
        environ_overrides={"REMOTE_ADDR": "198.51.100.99"},
        data={
            "csrf_token": csrf_token,
            "submit_token": "rate-limit-site-b",
            "customer_key": "rl-b-1",
            "trainee_id": str(trainee_b_id),
            "instructor_id": str(instructor_b_id),
            "professionalism": "5",
            "punctuality": "5",
            "vehicle_condition": "5",
            "overall_score": "5",
            "content": "first site b allowed",
        },
    )
    assert first_site_b_same_ip.status_code == 201


def test_login_failure_messages_do_not_expose_account_state(app, client):
    with app.app_context():
        inactive = _create_user("login_inactive_state", "Staff", is_active=False)
        blacklisted = _create_user(
            "login_blacklisted_state", "Staff", is_blacklisted=True
        )
        locked = _create_user("login_locked_state", "Staff")
        locked.lock_until = datetime.utcnow() + timedelta(minutes=10)
        db.session.commit()

    for username in (
        "non_existing_login_state",
        "login_inactive_state",
        "login_blacklisted_state",
        "login_locked_state",
    ):
        login_form = client.get("/auth/login")
        csrf_token = _extract_csrf_token(login_form.data)
        resp = client.post(
            "/auth/login",
            data={
                "csrf_token": csrf_token,
                "username": username,
                "password": "WrongPass@12345",
            },
        )
        assert resp.status_code == 400
        assert b"Invalid username or password." in resp.data


def test_finance_create_missing_fields_does_not_return_500(app, client, login):
    with app.app_context():
        staff = _create_user("staff_fin_missing_fields", "Staff")
        db.session.commit()
        staff_id = staff.id

    login(staff_id)
    page = client.get("/finance/new")
    csrf_token = _extract_csrf_token(page.data)
    resp = client.post(
        "/finance",
        data={
            "csrf_token": csrf_token,
            "tx_type": "income",
            "payer_payee": "Missing Fields Student",
        },
    )
    assert resp.status_code == 302


def test_finance_create_rolls_back_when_attachment_save_fails(
    app, client, login, monkeypatch
):
    with app.app_context():
        staff = _create_user("staff_fin_attachment_fail", "Staff")
        loc = Location(name="Finance Attachment Fail Campus")
        db.session.add(loc)
        db.session.commit()
        staff_id = staff.id
        loc_id = loc.id

    import app.routes.finance as finance_routes

    def _fail_attachment(*args, **kwargs):
        raise ValueError("attachment write failed")

    monkeypatch.setattr(finance_routes, "save_attachment", _fail_attachment)

    login(staff_id)
    page = client.get("/finance/new")
    csrf_token = _extract_csrf_token(page.data)
    resp = client.post(
        "/finance",
        data={
            "csrf_token": csrf_token,
            "tx_type": "income",
            "payer_payee": "Attachment Failure Student",
            "amount": "820",
            "tx_date": "2026-04-18",
            "location_id": str(loc_id),
            "handler_id": str(staff_id),
            "payment_method": "cash",
            "category": "tuition",
            "description": "must rollback",
            "attachment": (BytesIO(b"pdf"), "proof.pdf"),
        },
        content_type="multipart/form-data",
    )
    assert resp.status_code == 302

    with app.app_context():
        assert (
            Transaction.query.filter_by(
                payer_payee="Attachment Failure Student"
            ).count()
            == 0
        )


def test_login_success_writes_audit_log(app, client):
    with app.app_context():
        _create_user("audit_login_user", "Staff", password="StrongPass@56789")
        db.session.commit()

    login_form = client.get("/auth/login")
    csrf_token = _extract_csrf_token(login_form.data)
    resp = client.post(
        "/auth/login",
        data={
            "csrf_token": csrf_token,
            "username": "audit_login_user",
            "password": "StrongPass@56789",
        },
    )
    assert resp.status_code == 302

    with app.app_context():
        log = (
            AuditLog.query.filter_by(action="login.success")
            .order_by(AuditLog.id.desc())
            .first()
        )
        assert log is not None
        assert "ip=" in log.detail


def test_public_review_rejects_non_numeric_or_out_of_range_scores(app, client):
    with app.app_context():
        instructor = _create_user("inst_public_review_validation", "Instructor")
        loc = Location(name="Public Review Validation Campus")
        db.session.add(loc)
        db.session.flush()
        trainee = Trainee(
            full_name="Student Public Validation",
            phone="13800001031",
            instructor_id=instructor.id,
            location_id=loc.id,
        )
        db.session.add(trainee)
        db.session.commit()
        trainee_id = trainee.id
        instructor_id = instructor.id

    app.config["PUBLIC_REVIEW_SUBMIT_TOKEN"] = "public-token"

    public_form = client.get("/reviews/public")
    csrf_token = _extract_csrf_token(public_form.data)

    non_numeric = client.post(
        "/reviews/public",
        data={
            "csrf_token": csrf_token,
            "submit_token": "public-token",
            "customer_key": "customer-a",
            "trainee_id": str(trainee_id),
            "instructor_id": str(instructor_id),
            "professionalism": "abc",
            "punctuality": "5",
            "vehicle_condition": "5",
            "overall_score": "5",
            "content": "invalid non numeric",
        },
    )
    assert non_numeric.status_code == 400

    out_of_range = client.post(
        "/reviews/public",
        data={
            "csrf_token": csrf_token,
            "submit_token": "public-token",
            "customer_key": "customer-b",
            "trainee_id": str(trainee_id),
            "instructor_id": str(instructor_id),
            "professionalism": "6",
            "punctuality": "5",
            "vehicle_condition": "5",
            "overall_score": "5",
            "content": "invalid out of range",
        },
    )
    assert out_of_range.status_code == 400


def test_finance_create_merge_with_invalid_target_does_not_persist_transaction(
    app, client, login
):
    with app.app_context():
        staff = _create_user("staff_create_merge_invalid_target", "Staff")
        loc = Location(name="Create Merge Invalid Target Campus")
        db.session.add(loc)
        db.session.flush()
        _create_transaction(staff.id, loc.id, date(2026, 4, 15))
        db.session.commit()
        staff_id = staff.id
        loc_id = loc.id

    login(staff_id)
    page = client.get("/finance/new")
    csrf_token = _extract_csrf_token(page.data)
    resp = client.post(
        "/finance",
        data={
            "csrf_token": csrf_token,
            "tx_type": "income",
            "payer_payee": "Student X",
            "amount": "1000",
            "tx_date": "2026-04-15",
            "location_id": str(loc_id),
            "handler_id": str(staff_id),
            "payment_method": "cash",
            "category": "tuition",
            "description": "duplicate merge invalid target",
            "dedupe_decision": "merge",
            "merge_target_tx_id": "999999",
        },
    )
    assert resp.status_code == 302

    with app.app_context():
        assert Transaction.query.count() == 1


def test_notification_summary_mode_aggregates_notifications(app):
    from app.services.notification_service import push_notification

    with app.app_context():
        actor = _create_user("admin_summary_mode", "Admin")
        target = _create_user("staff_summary_mode", "Staff")
        target.notification_summary_mode = True
        db.session.commit()

        push_notification(
            actor,
            target,
            "report.generated",
            "Report Ready",
            "first",
            limit_per_hour=5,
        )
        push_notification(
            actor,
            target,
            "task.updated",
            "Task Updated",
            "second",
            limit_per_hour=5,
        )

        messages = (
            Notification.query.filter_by(user_id=target.id)
            .order_by(Notification.id.asc())
            .all()
        )
        assert len(messages) == 1
        assert messages[0].event_type == "summary"
        assert "- report.generated: Report Ready" in messages[0].content
        assert "- task.updated: Task Updated" in messages[0].content


def test_notification_rate_limit_caps_messages(app):
    from app.services.notification_service import push_notification

    with app.app_context():
        actor = _create_user("admin_notify_limit", "Admin")
        target = _create_user("staff_notify_limit", "Staff")
        target.notification_summary_mode = False
        db.session.commit()

        for idx in range(6):
            push_notification(
                actor,
                target,
                "report.generated",
                f"title-{idx}",
                f"content-{idx}",
                limit_per_hour=5,
            )

        assert Notification.query.filter_by(user_id=target.id).count() == 5
