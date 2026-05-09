import re
from datetime import date, datetime
from io import BytesIO

import pytest

from app.extensions import db
from app.models import (
    AuditLog,
    DuplicateDecision,
    DisputeStatement,
    Dispute,
    ImportBatch,
    ImportRowError,
    Location,
    MonthlyClosure,
    ReportSchedule,
    Review,
    Site,
    TaskItem,
    Trainee,
    Transaction,
    TransactionVersion,
    User,
)
from app.services.finance_service import (
    make_fingerprint,
    reverse_transaction,
    update_transaction,
    void_transaction,
)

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


def test_real_login_chain_and_healthz(app, client, login_via_http):
    with app.app_context():
        _create_user("admin_real_login", "Admin", password="StrongPass@88888")
        db.session.commit()

    login_via_http("admin_real_login", "StrongPass@88888")
    dashboard_resp = client.get("/")
    assert dashboard_resp.status_code == 200

    health_resp = client.get("/healthz")
    assert health_resp.status_code == 200
    assert health_resp.get_json() == {"status": "ok"}


def test_finance_void_close_month_and_dedupe_check(app, client, login):
    with app.app_context():
        admin = _create_user("admin_finance_paths", "Admin")
        loc = Location(name="Finance Core Campus")
        db.session.add(loc)
        db.session.flush()
        tx = _create_transaction(admin.id, loc.id, date(2026, 4, 3))
        db.session.commit()
        admin_id = admin.id
        tx_id = tx.id
        loc_id = loc.id

    login(admin_id)
    page = client.get("/finance")
    csrf_token = _extract_csrf_token(page.data)

    void_resp = client.post(
        f"/finance/{tx_id}/void",
        data={"csrf_token": csrf_token, "reason": "invalid entry"},
    )
    assert void_resp.status_code == 302

    with app.app_context():
        tx = db.session.get(Transaction, tx_id)
        assert tx.status == "void"
        latest_version = (
            TransactionVersion.query.filter_by(transaction_id=tx_id)
            .order_by(TransactionVersion.id.desc())
            .first()
        )
        assert latest_version is not None
        assert latest_version.site_id == tx.site_id

    close_resp = client.post(
        "/finance/close-month",
        data={
            "csrf_token": csrf_token,
            "year": "2026",
            "month": "4",
            "location_id": str(loc_id),
        },
    )
    assert close_resp.status_code == 302

    with app.app_context():
        closure = MonthlyClosure.query.filter_by(
            year=2026, month=4, location_id=loc_id
        ).first()
        assert closure is not None

    dedupe_resp = client.post(
        "/finance/dedupe-check",
        data={
            "csrf_token": csrf_token,
            "payer_payee": "Student X",
            "amount": "1000",
            "tx_date": "2026-04-03",
            "location_id": str(loc_id),
            "payment_method": "cash",
        },
    )
    assert dedupe_resp.status_code == 200
    assert dedupe_resp.get_json()["exact_count"] >= 1


@pytest.mark.parametrize(
    "year,month",
    [(1999, 1), (2101, 1), (2026, 0), (2026, 13)],
)
def test_close_month_rejects_invalid_period(app, client, login, year, month):
    with app.app_context():
        admin = _create_user(f"admin_close_month_{year}_{month}", "Admin")
        loc = Location(name=f"Close Month Guard {year}-{month}")
        db.session.add(loc)
        db.session.commit()
        admin_id = admin.id
        loc_id = loc.id

    login(admin_id)
    page = client.get("/finance")
    csrf_token = _extract_csrf_token(page.data)
    resp = client.post(
        "/finance/close-month",
        data={
            "csrf_token": csrf_token,
            "year": str(year),
            "month": str(month),
            "location_id": str(loc_id),
        },
    )
    assert resp.status_code == 400


def test_finance_reverse_keeps_transaction_version_site_integrity(app, client, login):
    with app.app_context():
        if not db.session.get(Site, 2):
            db.session.add(Site(id=2, name="Site B"))
            db.session.flush()
        admin = _create_user("admin_reverse_site_integrity", "Admin", site_id=2)
        loc = Location(name="Reverse Site Integrity Campus", site_id=2)
        db.session.add(loc)
        db.session.flush()
        tx = _create_transaction(admin.id, loc.id, date(2026, 4, 10))
        tx.site_id = 2
        db.session.commit()
        admin_id = admin.id
        tx_id = tx.id

    login(admin_id)
    page = client.get("/finance")
    csrf_token = _extract_csrf_token(page.data)

    reverse_resp = client.post(
        f"/finance/{tx_id}/reverse",
        data={"csrf_token": csrf_token, "reason": "operator correction"},
    )
    assert reverse_resp.status_code == 302

    with app.app_context():
        tx = db.session.get(Transaction, tx_id)
        assert tx.status == "reversed"
        latest_version = (
            TransactionVersion.query.filter_by(transaction_id=tx_id)
            .order_by(TransactionVersion.id.desc())
            .first()
        )
        assert latest_version is not None
        assert latest_version.site_id == tx.site_id


def test_finance_service_mutations_reject_cross_site_actor(app):
    with app.app_context():
        if not db.session.get(Site, 2):
            db.session.add(Site(id=2, name="Site B"))
            db.session.flush()

        admin_a = _create_user("admin_service_site_a", "Admin", site_id=1)
        admin_b = _create_user("admin_service_site_b", "Admin", site_id=2)
        loc_a = Location(name="Service Guard Campus A", site_id=1)
        db.session.add(loc_a)
        db.session.flush()

        tx = _create_transaction(admin_a.id, loc_a.id, date(2026, 4, 11))
        tx.site_id = 1
        db.session.commit()

        with pytest.raises(ValueError, match="Cross-site transaction access denied"):
            update_transaction(
                admin_b,
                tx,
                {
                    "tx_type": tx.tx_type,
                    "payer_payee": tx.payer_payee,
                    "amount": tx.amount,
                    "tx_date": tx.tx_date,
                    "location_id": tx.location_id,
                    "handler_id": tx.handler_id,
                    "payment_method": tx.payment_method,
                    "category": tx.category,
                    "description": tx.description,
                },
                "cross-site update",
                commit=False,
            )

        with pytest.raises(ValueError, match="Cross-site transaction access denied"):
            void_transaction(admin_b, tx, "cross-site void")

        with pytest.raises(ValueError, match="Cross-site transaction access denied"):
            reverse_transaction(admin_b, tx, "cross-site reverse")


def test_exports_generate_transactions_and_reviews(app, client, login):
    with app.app_context():
        admin = _create_user("admin_exports_paths", "Admin")
        loc = Location(name="Export Campus")
        instructor = _create_user("inst_exports_paths", "Instructor")
        db.session.add(loc)
        db.session.flush()
        trainee = Trainee(
            full_name="Export Student",
            phone="13800001234",
            instructor_id=instructor.id,
            location_id=loc.id,
        )
        db.session.add(trainee)
        db.session.flush()
        review = Review(
            trainee_id=trainee.id,
            instructor_id=instructor.id,
            author_id=admin.id,
            professionalism=5,
            punctuality=5,
            vehicle_condition=5,
            overall_score=5,
            content="Export baseline review",
            status="approved",
            created_by_id=admin.id,
            updated_by_id=admin.id,
        )
        db.session.add(review)
        db.session.commit()
        admin_id = admin.id

    login(admin_id)
    page = client.get("/exports")
    csrf_token = _extract_csrf_token(page.data)

    tx_resp = client.post(
        "/exports/generate/transactions",
        data={"csrf_token": csrf_token},
    )
    rv_resp = client.post(
        "/exports/generate/reviews",
        data={"csrf_token": csrf_token},
    )
    assert tx_resp.status_code == 302
    assert rv_resp.status_code == 302

    with app.app_context():
        task_count = TaskItem.query.filter_by(
            source_event_type="report.generated"
        ).count()
        assert task_count >= 2


def test_tasks_assign_status_and_notes_routes(app, client, login):
    with app.app_context():
        admin = _create_user("admin_task_paths", "Admin")
        assignee = _create_user("staff_task_paths", "Staff")
        db.session.commit()
        admin_id = admin.id
        assignee_id = assignee.id

    login(admin_id)
    list_page = client.get("/tasks")
    csrf_token = _extract_csrf_token(list_page.data)

    create_resp = client.post(
        "/tasks",
        data={
            "csrf_token": csrf_token,
            "title": "Critical task route coverage",
            "priority": "high",
            "description": "ensure status/assign/notes are covered",
            "due_at": "2026-04-10T12:00",
        },
    )
    assert create_resp.status_code == 302

    with app.app_context():
        task = TaskItem.query.order_by(TaskItem.id.desc()).first()
        task_id = task.id

    detail_page = client.get(f"/tasks/{task_id}")
    csrf_token = _extract_csrf_token(detail_page.data)

    assign_resp = client.post(
        f"/tasks/{task_id}/assign",
        data={
            "csrf_token": csrf_token,
            "assignee_id": str(assignee_id),
            "note": "handoff",
        },
    )
    assert assign_resp.status_code == 302

    status_resp = client.post(
        f"/tasks/{task_id}/status",
        data={"csrf_token": csrf_token, "status": "in_progress", "note": "picked"},
    )
    assert status_resp.status_code == 302

    note_resp = client.post(
        f"/tasks/{task_id}/notes",
        data={"csrf_token": csrf_token, "note": "progress logged"},
    )
    assert note_resp.status_code == 302


def test_review_moderate_and_dispute_arbitrate_routes(app, client, login):
    with app.app_context():
        admin = _create_user("admin_review_paths", "Admin")
        instructor = _create_user("inst_review_paths", "Instructor")
        loc = Location(name="Review Campus")
        db.session.add(loc)
        db.session.flush()
        trainee = Trainee(
            full_name="Review Student",
            phone="13800009998",
            instructor_id=instructor.id,
            location_id=loc.id,
        )
        db.session.add(trainee)
        db.session.flush()

        review = Review(
            trainee_id=trainee.id,
            instructor_id=instructor.id,
            author_id=instructor.id,
            professionalism=3,
            punctuality=3,
            vehicle_condition=3,
            overall_score=3,
            content="needs moderation",
            status="pending",
            created_by_id=instructor.id,
            updated_by_id=instructor.id,
        )
        db.session.add(review)
        db.session.flush()

        dispute = Dispute(
            review_id=review.id,
            statement="please recheck",
            status="open",
            created_by_id=instructor.id,
            updated_by_id=instructor.id,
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
        data={"csrf_token": csrf_token, "action": "approve", "reason": "verified"},
    )
    assert moderate_resp.status_code == 302

    arbitrate_resp = client.post(
        f"/reviews/disputes/{dispute_id}/arbitrate",
        data={"csrf_token": csrf_token, "decision": "accepted", "notes": "resolved"},
    )
    assert arbitrate_resp.status_code == 302

    with app.app_context():
        review = db.session.get(Review, review_id)
        dispute = db.session.get(Dispute, dispute_id)
        assert review.status == "approved"
        assert dispute.status == "closed"


def test_users_blacklist_route_and_audit_page(app, client, login):
    with app.app_context():
        admin = _create_user("admin_user_paths", "Admin")
        target = _create_user("staff_user_paths", "Staff")
        db.session.add(
            AuditLog(
                site_id=admin.site_id,
                actor_id=admin.id,
                action="login.invalid",
                category="security",
                detail="manual seed for audit page",
                ip="127.0.0.1",
                created_at=datetime.utcnow(),
            )
        )
        db.session.commit()
        admin_id = admin.id
        target_id = target.id

    login(admin_id)
    page = client.get("/users/new")
    csrf_token = _extract_csrf_token(page.data)

    blacklist_resp = client.post(
        f"/users/{target_id}/blacklist",
        data={
            "csrf_token": csrf_token,
            "action": "blacklist",
            "reason": "policy breach",
        },
    )
    assert blacklist_resp.status_code == 302

    with app.app_context():
        user = db.session.get(User, target_id)
        assert user.is_blacklisted is True

    audit_resp = client.get("/audit")
    assert audit_resp.status_code == 200
    assert b"Invalid logins in 24h" in audit_resp.data


def test_reverse_rejects_closed_source_month_and_requires_reason(app, client, login):
    with app.app_context():
        admin = _create_user("admin_reverse_rule", "Admin")
        loc = Location(name="Reverse Rule Campus")
        db.session.add(loc)
        db.session.flush()
        tx = _create_transaction(admin.id, loc.id, date(2026, 1, 15))
        db.session.add(
            MonthlyClosure(
                year=2026,
                month=1,
                location_id=loc.id,
                created_by_id=admin.id,
                updated_by_id=admin.id,
            )
        )
        db.session.commit()
        admin_id = admin.id
        tx_id = tx.id

    login(admin_id)
    page = client.get("/finance")
    csrf_token = _extract_csrf_token(page.data)

    bad = client.post(
        f"/finance/{tx_id}/reverse",
        data={"csrf_token": csrf_token, "reason": "   "},
    )
    assert bad.status_code == 302

    ok = client.post(
        f"/finance/{tx_id}/reverse",
        data={"csrf_token": csrf_token, "reason": "offset after closure"},
    )
    assert ok.status_code == 302

    with app.app_context():
        reversed_rows = Transaction.query.filter_by(reverse_of_tx_id=tx_id).all()
        assert len(reversed_rows) == 0


def test_dashboard_supports_category_filter(app, client, login):
    with app.app_context():
        admin = _create_user("admin_dashboard_category", "Admin")
        loc = Location(name="Dashboard Category Campus")
        db.session.add(loc)
        db.session.flush()
        tx_a = _create_transaction(admin.id, loc.id, date(2026, 4, 3))
        tx_a.category = "tuition"
        tx_b = _create_transaction(admin.id, loc.id, date(2026, 4, 4))
        tx_b.category = "materials"
        db.session.commit()
        admin_id = admin.id

    login(admin_id)
    tuition = client.get("/api/kpi?category=tuition")
    materials = client.get("/api/kpi?category=materials")
    assert tuition.status_code == 200
    assert materials.status_code == 200
    assert tuition.get_json()["income_total"] == 1000.0
    assert materials.get_json()["income_total"] == 1000.0


def test_create_tx_requires_explicit_dedupe_decision(app, client, login):
    with app.app_context():
        admin = _create_user("admin_dedupe_decision", "Admin")
        loc = Location(name="Dedupe Decision Campus")
        db.session.add(loc)
        db.session.flush()
        _create_transaction(admin.id, loc.id, date(2026, 4, 8))
        db.session.commit()
        admin_id = admin.id
        loc_id = loc.id

    login(admin_id)
    form = client.get("/finance/new")
    csrf_token = _extract_csrf_token(form.data)

    bad = client.post(
        "/finance",
        data={
            "csrf_token": csrf_token,
            "tx_type": "income",
            "payer_payee": "Student X",
            "amount": "1000",
            "tx_date": "2026-04-08",
            "location_id": str(loc_id),
            "handler_id": str(admin_id),
            "payment_method": "cash",
            "category": "tuition",
            "description": "duplicate",
        },
    )
    assert bad.status_code == 302

    with app.app_context():
        assert (
            Transaction.query.filter_by(
                payer_payee="Student X", description="duplicate"
            ).count()
            == 0
        )

    ok = client.post(
        "/finance",
        data={
            "csrf_token": csrf_token,
            "tx_type": "income",
            "payer_payee": "Student X",
            "amount": "1000",
            "tx_date": "2026-04-08",
            "location_id": str(loc_id),
            "handler_id": str(admin_id),
            "payment_method": "cash",
            "category": "tuition",
            "description": "duplicate with decision",
            "dedupe_decision": "keep",
        },
    )
    assert ok.status_code == 302

    with app.app_context():
        created = Transaction.query.filter_by(
            description="duplicate with decision"
        ).first()
        assert created is not None
        decision = DuplicateDecision.query.filter_by(
            context="create", transaction_id=created.id
        ).first()
        assert decision is not None
        assert decision.decision == "keep"


def test_create_tx_merge_decision_supports_duplicate_decision_alias(app, client, login):
    with app.app_context():
        admin = _create_user("admin_dedupe_merge_alias", "Admin")
        loc = Location(name="Dedupe Merge Alias Campus")
        db.session.add(loc)
        db.session.flush()
        existing = _create_transaction(admin.id, loc.id, date(2026, 4, 9))
        db.session.commit()
        admin_id = admin.id
        loc_id = loc.id
        existing_id = existing.id

    login(admin_id)
    form = client.get("/finance/new")
    csrf_token = _extract_csrf_token(form.data)

    ok = client.post(
        "/finance",
        data={
            "csrf_token": csrf_token,
            "tx_type": "income",
            "payer_payee": "Student X",
            "amount": "1000",
            "tx_date": "2026-04-09",
            "location_id": str(loc_id),
            "handler_id": str(admin_id),
            "payment_method": "cash",
            "category": "tuition",
            "description": "duplicate with merge alias",
            "duplicate_decision": "merge",
            "merge_target_tx_id": str(existing_id),
        },
    )
    assert ok.status_code == 302

    with app.app_context():
        created = Transaction.query.filter_by(
            description="duplicate with merge alias"
        ).first()
        assert created is None
        decision = DuplicateDecision.query.filter_by(
            context="create", decision="merge", target_tx_id=existing_id
        ).first()
        assert decision is not None
        assert decision.decision == "merge"
        assert decision.target_tx_id == existing_id
        assert decision.transaction_id is None


def test_create_tx_merge_rejects_cross_site_target(app, client, login):
    with app.app_context():
        if not db.session.get(Site, 2):
            db.session.add(Site(id=2, name="Site B"))
            db.session.flush()

        admin_a = _create_user("admin_dedupe_cross_site", "Admin", site_id=1)
        admin_b = _create_user("admin_dedupe_cross_site_b", "Admin", site_id=2)
        loc_a = Location(name="Dedupe Cross Site A", site_id=1)
        loc_b = Location(name="Dedupe Cross Site B", site_id=2)
        db.session.add_all([loc_a, loc_b])
        db.session.flush()

        _create_transaction(admin_a.id, loc_a.id, date(2026, 4, 10))
        target_b = _create_transaction(admin_b.id, loc_b.id, date(2026, 4, 10))
        db.session.commit()
        admin_a_id = admin_a.id
        loc_a_id = loc_a.id
        target_b_id = target_b.id

    login(admin_a_id)
    form = client.get("/finance/new")
    csrf_token = _extract_csrf_token(form.data)
    resp = client.post(
        "/finance",
        data={
            "csrf_token": csrf_token,
            "tx_type": "income",
            "payer_payee": "Student X",
            "amount": "1000",
            "tx_date": "2026-04-10",
            "location_id": str(loc_a_id),
            "handler_id": str(admin_a_id),
            "payment_method": "cash",
            "category": "tuition",
            "description": "cross-site merge must fail",
            "dedupe_decision": "merge",
            "merge_target_tx_id": str(target_b_id),
        },
    )
    assert resp.status_code == 302

    with app.app_context():
        assert (
            Transaction.query.filter_by(
                description="cross-site merge must fail"
            ).count()
            == 0
        )


@pytest.mark.parametrize("amount", ["0", "-10"])
def test_finance_create_rejects_non_positive_amount(app, client, login, amount):
    with app.app_context():
        admin = _create_user(
            f"admin_non_positive_{amount.replace('-', 'neg')}", "Admin"
        )
        loc = Location(name=f"Amount Guard {amount}")
        db.session.add(loc)
        db.session.commit()
        admin_id = admin.id
        loc_id = loc.id

    login(admin_id)
    page = client.get("/finance/new")
    csrf_token = _extract_csrf_token(page.data)
    resp = client.post(
        "/finance",
        data={
            "csrf_token": csrf_token,
            "tx_type": "income",
            "payer_payee": "Amount Guard",
            "amount": amount,
            "tx_date": "2026-04-12",
            "location_id": str(loc_id),
            "handler_id": str(admin_id),
            "payment_method": "cash",
            "category": "tuition",
            "description": f"invalid amount {amount}",
        },
    )
    assert resp.status_code == 302

    with app.app_context():
        assert (
            Transaction.query.filter_by(description=f"invalid amount {amount}").count()
            == 0
        )


def test_finance_update_rejects_non_positive_amount(app, client, login):
    with app.app_context():
        admin = _create_user("admin_update_non_positive", "Admin")
        loc = Location(name="Update Amount Guard")
        db.session.add(loc)
        db.session.flush()
        tx = _create_transaction(admin.id, loc.id, date(2026, 4, 12))
        db.session.commit()
        admin_id = admin.id
        tx_id = tx.id
        loc_id = loc.id

    login(admin_id)
    form = client.get(f"/finance/{tx_id}/edit")
    csrf_token = _extract_csrf_token(form.data)
    resp = client.post(
        f"/finance/{tx_id}",
        data={
            "csrf_token": csrf_token,
            "tx_type": "income",
            "payer_payee": "Student X",
            "amount": "0",
            "tx_date": "2026-04-12",
            "location_id": str(loc_id),
            "handler_id": str(admin_id),
            "payment_method": "cash",
            "category": "tuition",
            "description": "should fail",
            "reason": "invalid update",
        },
    )
    assert resp.status_code == 302

    with app.app_context():
        tx = db.session.get(Transaction, tx_id)
        assert float(tx.amount) == 1000.0


def test_finance_import_preview_rejects_non_positive_amount(app, client, login):
    with app.app_context():
        admin = _create_user("admin_import_non_positive", "Admin")
        loc = Location(name="Import Amount Guard")
        db.session.add(loc)
        db.session.commit()
        admin_id = admin.id
        loc_id = loc.id

    login(admin_id)
    finance_page = client.get("/finance")
    csrf_token = _extract_csrf_token(finance_page.data)
    csv_content = (
        "tx_type,payer_payee,amount,tx_date,location_id,handler_id,payment_method,category,description\n"
        f"income,Import Bad Amount,0,2026-04-12,{loc_id},{admin_id},cash,tuition,bad amount\n"
    )
    resp = client.post(
        "/finance/import/preview",
        data={
            "csrf_token": csrf_token,
            "file": (BytesIO(csv_content.encode("utf-8")), "import.csv"),
        },
        content_type="multipart/form-data",
    )
    assert resp.status_code == 200

    with app.app_context():
        batch = ImportBatch.query.order_by(ImportBatch.id.desc()).first()
        assert batch is not None
        assert batch.valid_rows == 0
        err = ImportRowError.query.filter_by(batch_id=batch.id).first()
        assert err is not None
        assert "invalid amount" in err.error_message


def test_finance_import_merge_does_not_create_duplicate_row(app, client, login):
    with app.app_context():
        admin = _create_user("admin_import_merge", "Admin")
        loc = Location(name="Import Merge Campus")
        db.session.add(loc)
        db.session.flush()
        target = _create_transaction(admin.id, loc.id, date(2026, 4, 13))
        db.session.commit()
        admin_id = admin.id
        loc_id = loc.id
        target_id = target.id

    login(admin_id)
    finance_page = client.get("/finance")
    csrf_token = _extract_csrf_token(finance_page.data)
    csv_content = (
        "tx_type,payer_payee,amount,tx_date,location_id,handler_id,payment_method,category,description\n"
        f"income,Student X,1000,2026-04-13,{loc_id},{admin_id},cash,tuition,duplicate import merge\n"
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
    m = re.search(r'name="batch_id" value="(\d+)"', preview.data.decode("utf-8"))
    assert m is not None
    batch_id = m.group(1)

    confirm = client.post(
        "/finance/import/confirm",
        data={
            "csrf_token": csrf_token,
            "batch_id": batch_id,
            "dedupe_decision": "merge",
            "merge_target_tx_id": str(target_id),
        },
    )
    assert confirm.status_code == 200

    with app.app_context():
        assert (
            Transaction.query.filter_by(description="duplicate import merge").count()
            == 0
        )
        decision = DuplicateDecision.query.filter_by(
            context="import", decision="merge", target_tx_id=target_id
        ).first()
        assert decision is not None


def test_finance_import_merge_rejects_cross_site_target(app, client, login):
    with app.app_context():
        if not db.session.get(Site, 2):
            db.session.add(Site(id=2, name="Site B"))
            db.session.flush()

        admin_a = _create_user("admin_import_merge_xsite_a", "Admin", site_id=1)
        admin_b = _create_user("admin_import_merge_xsite_b", "Admin", site_id=2)
        loc_a = Location(name="Import Merge XSite A", site_id=1)
        loc_b = Location(name="Import Merge XSite B", site_id=2)
        db.session.add_all([loc_a, loc_b])
        db.session.flush()
        _create_transaction(admin_a.id, loc_a.id, date(2026, 4, 13))
        target_b = _create_transaction(admin_b.id, loc_b.id, date(2026, 4, 13))
        target_b.site_id = 2
        db.session.commit()
        admin_a_id = admin_a.id
        loc_a_id = loc_a.id
        target_b_id = target_b.id

    login(admin_a_id)
    finance_page = client.get("/finance")
    csrf_token = _extract_csrf_token(finance_page.data)
    csv_content = (
        "tx_type,payer_payee,amount,tx_date,location_id,handler_id,payment_method,category,description\n"
        f"income,Student X,1000,2026-04-13,{loc_a_id},{admin_a_id},cash,tuition,duplicate import xsite\n"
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
    m = re.search(r'name="batch_id" value="(\d+)"', preview.data.decode("utf-8"))
    assert m is not None

    confirm = client.post(
        "/finance/import/confirm",
        data={
            "csrf_token": csrf_token,
            "batch_id": m.group(1),
            "dedupe_decision": "merge",
            "merge_target_tx_id": str(target_b_id),
        },
    )
    assert confirm.status_code == 422


def test_schedule_reports_and_dispute_followup_statement(app, client, login):
    with app.app_context():
        admin = _create_user("admin_schedule_dispute", "Admin")
        instructor = _create_user("inst_schedule_dispute", "Instructor")
        loc = Location(name="Schedule Dispute Campus")
        db.session.add(loc)
        db.session.flush()
        trainee = Trainee(
            full_name="Dispute Student",
            phone="13800005555",
            instructor_id=instructor.id,
            location_id=loc.id,
        )
        db.session.add(trainee)
        db.session.flush()
        review = Review(
            trainee_id=trainee.id,
            instructor_id=instructor.id,
            author_id=instructor.id,
            professionalism=4,
            punctuality=4,
            vehicle_condition=4,
            overall_score=4,
            content="review for dispute statement",
            status="approved",
            created_by_id=instructor.id,
            updated_by_id=instructor.id,
        )
        db.session.add(review)
        db.session.flush()
        dispute = Dispute(
            review_id=review.id,
            statement="initial dispute",
            status="open",
            created_by_id=instructor.id,
            updated_by_id=instructor.id,
        )
        db.session.add(dispute)
        db.session.commit()
        admin_id = admin.id
        dispute_id = dispute.id

    login(admin_id)
    exports_page = client.get("/exports")
    csrf_token = _extract_csrf_token(exports_page.data)

    create_schedule = client.post(
        "/exports/schedules",
        data={
            "csrf_token": csrf_token,
            "report_type": "transactions",
            "frequency": "daily",
        },
    )
    assert create_schedule.status_code == 302

    run_now = client.post(
        "/exports/schedules/run-due",
        data={"csrf_token": csrf_token},
    )
    assert run_now.status_code == 302

    with app.app_context():
        assert ReportSchedule.query.count() == 1

    review_page = client.get("/reviews")
    review_csrf = _extract_csrf_token(review_page.data)
    followup = client.post(
        f"/reviews/disputes/{dispute_id}/statements",
        data={"csrf_token": review_csrf, "content": "follow-up details"},
    )
    assert followup.status_code == 302
    with app.app_context():
        assert DisputeStatement.query.filter_by(dispute_id=dispute_id).count() == 1


def test_schedule_creation_persists_audit_when_notifications_noop(
    app, client, login, monkeypatch
):
    import app.routes.exports as exports_routes

    monkeypatch.setattr(
        exports_routes, "broadcast_notification", lambda *args, **kwargs: 0
    )

    with app.app_context():
        admin = _create_user("admin_schedule_audit_atomic", "Admin")
        db.session.commit()
        admin_id = admin.id

    login(admin_id)
    exports_page = client.get("/exports")
    csrf_token = _extract_csrf_token(exports_page.data)

    create_schedule = client.post(
        "/exports/schedules",
        data={
            "csrf_token": csrf_token,
            "report_type": "transactions",
            "frequency": "daily",
        },
    )
    assert create_schedule.status_code == 302

    with app.app_context():
        assert ReportSchedule.query.count() == 1
        audit = (
            AuditLog.query.filter_by(action="reports.schedule.create")
            .order_by(AuditLog.id.desc())
            .first()
        )
        assert audit is not None
        assert audit.actor_id == admin_id


def test_admin_can_provision_new_site_with_bootstrap_admin(app, client, login):
    with app.app_context():
        admin = _create_user("admin_site_provision", "Admin")
        db.session.commit()
        admin_id = admin.id

    login(admin_id)
    page = client.get("/sites")
    assert page.status_code == 200
    csrf_token = _extract_csrf_token(page.data)

    create = client.post(
        "/sites",
        data={
            "csrf_token": csrf_token,
            "name": "Branch Two",
            "admin_username": "branch2_admin",
            "admin_password": "BranchAdmin@55667",
        },
    )
    assert create.status_code == 302

    with app.app_context():
        site = Site.query.filter_by(name="Branch Two").first()
        assert site is not None
        site_admin = User.query.filter_by(username="branch2_admin").first()
        assert site_admin is not None
        assert site_admin.site_id == site.id
        assert site_admin.role == "Admin"
        locations = Location.query.filter_by(site_id=site.id).all()
        assert len(locations) >= 1
        site_admin_id = site_admin.id
        site_location_id = locations[0].id

    login(site_admin_id)
    trainee_form = client.get("/trainees/new")
    assert trainee_form.status_code == 200
    trainee_csrf = _extract_csrf_token(trainee_form.data)
    create_trainee = client.post(
        "/trainees",
        data={
            "csrf_token": trainee_csrf,
            "full_name": "Branch Two Student",
            "phone": "13800008888",
            "location_id": str(site_location_id),
            "instructor_id": "",
        },
    )
    assert create_trainee.status_code == 302

    finance_page = client.get("/finance")
    finance_csrf = _extract_csrf_token(finance_page.data)
    create_tx = client.post(
        "/finance",
        data={
            "csrf_token": finance_csrf,
            "tx_type": "income",
            "payer_payee": "Branch Two Student",
            "amount": "1200",
            "tx_date": "2026-04-09",
            "location_id": str(site_location_id),
            "handler_id": str(site_admin_id),
            "payment_method": "cash",
            "category": "tuition",
            "description": "branch two first tx",
        },
    )
    assert create_tx.status_code == 302

    with app.app_context():
        assert (
            Trainee.query.filter_by(
                site_id=site.id, full_name="Branch Two Student"
            ).count()
            == 1
        )
        assert (
            Transaction.query.filter_by(
                site_id=site.id,
                payer_payee="Branch Two Student",
            ).count()
            == 1
        )


def test_non_global_admin_cannot_access_site_management(app, client, login):
    with app.app_context():
        if not db.session.get(Site, 2):
            db.session.add(Site(id=2, name="Site B"))
            db.session.flush()
        admin_b = _create_user("admin_site_b_no_global", "Admin", site_id=2)
        db.session.commit()
        admin_b_id = admin_b.id

    login(admin_b_id)
    list_resp = client.get("/sites")
    assert list_resp.status_code == 403

    home = client.get("/")
    csrf_token = _extract_csrf_token(home.data)
    create_resp = client.post(
        "/sites",
        data={
            "csrf_token": csrf_token,
            "name": "Forbidden Site",
            "admin_username": "forbidden_admin",
            "admin_password": "Forbidden@55667",
        },
    )
    assert create_resp.status_code == 403


def test_location_name_can_repeat_across_sites(app):
    with app.app_context():
        if not db.session.get(Site, 2):
            db.session.add(Site(id=2, name="Site B"))
            db.session.flush()

        loc_a = Location(site_id=1, name="Central Campus")
        loc_b = Location(site_id=2, name="Central Campus")
        db.session.add(loc_a)
        db.session.add(loc_b)
        db.session.commit()

        assert loc_a.id is not None
        assert loc_b.id is not None
