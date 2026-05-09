from datetime import date, datetime, timedelta
from io import BytesIO
from pathlib import Path
import re

import sqlalchemy as sa
from flask_migrate import upgrade

from app.extensions import db
from app.models import (
    Attachment,
    AuditLog,
    Location,
    ReportSchedule,
    Review,
    Site,
    Trainee,
    Transaction,
    User,
)
from app.services.finance_service import make_fingerprint


def _create_user(username, role, site_id=1, password="StrongPass@12345"):
    user = User(
        site_id=site_id,
        username=username,
        full_name=username,
        role=role,
        is_active=True,
    )
    user.set_password(password)
    db.session.add(user)
    db.session.flush()
    return user


def _extract_csrf_token(html_bytes):
    import re

    html = html_bytes.decode("utf-8")
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match is not None
    return match.group(1)


def test_migration_upgrade_creates_site_columns(app):
    with app.app_context():
        db.drop_all()
        db.session.execute(sa.text("DROP TABLE IF EXISTS alembic_version"))
        db.session.commit()

        upgrade(directory=str((Path(__file__).resolve().parents[1] / "migrations")))

        inspector = sa.inspect(db.engine)
        assert "sites" in inspector.get_table_names()
        tenant_tables = [
            "users",
            "locations",
            "trainees",
            "training_notes",
            "monthly_closures",
            "transactions",
            "transaction_versions",
            "attachments",
            "import_batches",
            "import_row_errors",
            "import_row_staging",
            "duplicate_decisions",
            "notifications",
            "report_schedules",
            "task_items",
            "task_action_logs",
            "event_subscriptions",
            "reviews",
            "review_likes",
            "review_reports",
            "disputes",
            "dispute_statements",
            "arbitration_records",
            "moderation_logs",
            "audit_logs",
        ]
        for table_name in tenant_tables:
            columns = [c["name"] for c in inspector.get_columns(table_name)]
            assert "site_id" in columns


def test_clean_startup_upgrade_seed_and_smoke_query(app):
    from app.services.seed_service import seed_base_data

    with app.app_context():
        db.drop_all()
        db.session.execute(sa.text("DROP TABLE IF EXISTS alembic_version"))
        db.session.commit()

        upgrade(directory=str((Path(__file__).resolve().parents[1] / "migrations")))
        app.config["BOOTSTRAP_ADMIN_USERNAME"] = "seed_admin"
        app.config["BOOTSTRAP_ADMIN_FULL_NAME"] = None
        app.config["BOOTSTRAP_ADMIN_PASSWORD"] = "SeedAdmin@55667"
        seed_base_data()

        default_site = db.session.get(Site, 1)
        assert default_site is not None
        assert default_site.name

        inspector = sa.inspect(db.engine)
        assert "sites" in inspector.get_table_names()
        assert "users" in inspector.get_table_names()
        assert "transactions" in inspector.get_table_names()
        assert "audit_logs" in inspector.get_table_names()

        user_count = db.session.execute(
            sa.text("SELECT COUNT(*) FROM users")
        ).scalar_one()
        assert user_count >= 1
        orphan_user_count = db.session.execute(
            sa.text(
                """
                SELECT COUNT(*)
                FROM users u
                LEFT JOIN sites s ON s.id = u.site_id
                WHERE u.site_id IS NULL OR s.id IS NULL
                """
            )
        ).scalar_one()
        assert orphan_user_count == 0


def test_finance_export_csv_is_site_scoped(app, client, login):
    with app.app_context():
        if not db.session.get(Site, 2):
            db.session.add(Site(id=2, name="Site B"))
            db.session.flush()

        admin_a = _create_user("admin_export_site_a", "Admin", site_id=1)
        staff_a = _create_user("staff_export_site_a", "Staff", site_id=1)
        staff_b = _create_user("staff_export_site_b", "Staff", site_id=2)
        loc_a = Location(name="Export Site A Campus", site_id=1)
        loc_b = Location(name="Export Site B Campus", site_id=2)
        db.session.add(loc_a)
        db.session.add(loc_b)
        db.session.flush()

        db.session.add(
            Transaction(
                site_id=1,
                tx_type="income",
                payer_payee="Site A Payer",
                amount=100,
                tx_date=date(2026, 4, 1),
                location_id=loc_a.id,
                handler_id=staff_a.id,
                payment_method="cash",
                category="tuition",
                description="a",
                status="active",
                fingerprint="a",
                version=1,
                created_by_id=staff_a.id,
                updated_by_id=staff_a.id,
            )
        )
        db.session.add(
            Transaction(
                site_id=2,
                tx_type="income",
                payer_payee="Site B Payer",
                amount=200,
                tx_date=date(2026, 4, 2),
                location_id=loc_b.id,
                handler_id=staff_b.id,
                payment_method="cash",
                category="tuition",
                description="b",
                status="active",
                fingerprint="b",
                version=1,
                created_by_id=staff_b.id,
                updated_by_id=staff_b.id,
            )
        )
        db.session.commit()
        admin_a_id = admin_a.id

    login(admin_a_id)
    resp = client.get("/finance/export.csv")
    assert resp.status_code == 200
    body = resp.data.decode("utf-8")
    assert "Site A Payer" in body
    assert "Site B Payer" not in body


def test_cross_site_review_attachment_denied_for_privileged(app, client, login):
    with app.app_context():
        if not db.session.get(Site, 2):
            db.session.add(Site(id=2, name="Site B"))
            db.session.flush()

        admin_a = _create_user("admin_attachment_a", "Admin", site_id=1)
        instructor_b = _create_user("inst_attachment_b", "Instructor", site_id=2)
        staff_b = _create_user("staff_attachment_b", "Staff", site_id=2)
        loc_b = Location(name="Attachment Site B Campus", site_id=2)
        db.session.add(loc_b)
        db.session.flush()
        trainee_b = Trainee(
            site_id=2,
            full_name="Attachment Site B Trainee",
            phone="13800003011",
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
        db.session.flush()

        file_path = Path(app.config["UPLOAD_DIR"]) / "cross-site-review.txt"
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text("x", encoding="utf-8")

        attachment = Attachment(
            site_id=2,
            entity_type="review",
            entity_id=review_b.id,
            version=1,
            original_name="cross-site-review.txt",
            stored_path=str(file_path),
            mime_type="text/plain",
            size_bytes=1,
            created_by_id=staff_b.id,
            updated_by_id=staff_b.id,
        )
        db.session.add(attachment)
        db.session.commit()
        admin_a_id = admin_a.id
        attachment_id = attachment.id

    login(admin_a_id)
    resp = client.get(f"/files/attachments/{attachment_id}/download")
    assert resp.status_code == 403


def test_audit_page_is_site_scoped(app, client, login):
    with app.app_context():
        if not db.session.get(Site, 2):
            db.session.add(Site(id=2, name="Site B"))
            db.session.flush()

        admin_a = _create_user("admin_audit_a", "Admin", site_id=1)
        staff_b = _create_user("staff_audit_b", "Staff", site_id=2)
        db.session.add(
            AuditLog(
                site_id=1,
                actor_id=admin_a.id,
                action="audit.a",
                category="audit",
                detail="site-a-detail",
            )
        )
        db.session.add(
            AuditLog(
                site_id=2,
                actor_id=staff_b.id,
                action="audit.b",
                category="audit",
                detail="site-b-detail",
            )
        )
        db.session.commit()
        admin_a_id = admin_a.id

    login(admin_a_id)
    resp = client.get("/audit")
    assert resp.status_code == 200
    body = resp.data.decode("utf-8")
    assert "site-a-detail" in body
    assert "site-b-detail" not in body


def test_unknown_login_audit_not_attributed_to_tenant_site(app, client, login):
    with app.app_context():
        admin_a = _create_user("admin_unknown_audit_a", "Admin", site_id=1)
        db.session.commit()
        admin_a_id = admin_a.id

    login_form = client.get("/auth/login")
    csrf_token = _extract_csrf_token(login_form.data)
    resp = client.post(
        "/auth/login",
        data={
            "csrf_token": csrf_token,
            "username": "unknown_audit_user",
            "password": "wrong-password",
        },
    )
    assert resp.status_code == 400

    with app.app_context():
        unknown_log = (
            AuditLog.query.filter(
                AuditLog.action == "login.invalid",
                AuditLog.detail.like("%unknown user=unknown_audit_user%"),
            )
            .order_by(AuditLog.id.desc())
            .first()
        )
        assert unknown_log is not None
        assert unknown_log.site_id is None

    login(admin_a_id)
    audit_page = client.get("/audit")
    assert audit_page.status_code == 200
    assert b"unknown_audit_user" not in audit_page.data
    assert b"Global unknown logins in 24h: 1" in audit_page.data

    dashboard_page = client.get("/")
    assert dashboard_page.status_code == 200
    assert b"Global unknown logins (24h): 1" in dashboard_page.data


def test_global_unknown_login_metric_hidden_without_audit_permission(
    app, client, login
):
    with app.app_context():
        staff = _create_user("staff_unknown_metric_hidden", "Staff", site_id=1)
        db.session.add(
            AuditLog(
                site_id=None,
                actor_id=None,
                action="login.invalid",
                category="security",
                detail="unknown user=someone",
            )
        )
        db.session.commit()
        staff_id = staff.id

    login(staff_id)
    resp = client.get("/")
    assert resp.status_code == 200
    assert b"Global unknown logins (24h):" not in resp.data


def test_export_scheduler_runs_only_actor_site_jobs(app):
    from app.services.export_service import run_due_report_schedules

    with app.app_context():
        if not db.session.get(Site, 2):
            db.session.add(Site(id=2, name="Site B"))
            db.session.flush()

        admin_a = _create_user("admin_scheduler_a", "Admin", site_id=1)
        admin_b = _create_user("admin_scheduler_b", "Admin", site_id=2)

        schedule_a = ReportSchedule(
            site_id=1,
            report_type="transactions",
            frequency="daily",
            next_run_at=datetime.utcnow() - timedelta(hours=1),
            is_enabled=True,
            created_by_id=admin_a.id,
            updated_by_id=admin_a.id,
        )
        schedule_b = ReportSchedule(
            site_id=2,
            report_type="reviews",
            frequency="daily",
            next_run_at=datetime.utcnow() - timedelta(hours=1),
            is_enabled=True,
            created_by_id=admin_b.id,
            updated_by_id=admin_b.id,
        )
        db.session.add(schedule_a)
        db.session.add(schedule_b)
        db.session.commit()

        result = run_due_report_schedules(actor=admin_a)
        processed = {item["schedule_id"] for item in result}
        assert schedule_a.id in processed
        assert schedule_b.id not in processed


def test_finance_import_merge_rejects_cross_site_target(app, client, login):
    with app.app_context():
        if not db.session.get(Site, 2):
            db.session.add(Site(id=2, name="Site B"))
            db.session.flush()

        staff_a = _create_user("staff_merge_cross_a", "Staff", site_id=1)
        staff_b = _create_user("staff_merge_cross_b", "Staff", site_id=2)
        loc_a = Location(name="Merge Cross Site A Campus", site_id=1)
        loc_b = Location(name="Merge Cross Site B Campus", site_id=2)
        db.session.add(loc_a)
        db.session.add(loc_b)
        db.session.flush()

        existing_data = {
            "tx_type": "income",
            "payer_payee": "Cross Site Merge Candidate",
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
        target_b = Transaction(
            site_id=2,
            tx_type="income",
            payer_payee="Site B Target",
            amount=500,
            tx_date=date(2026, 4, 3),
            location_id=loc_b.id,
            handler_id=staff_b.id,
            payment_method="cash",
            category="tuition",
            description="site b target",
            status="active",
            fingerprint="cross-site-target-b",
            version=1,
            created_by_id=staff_b.id,
            updated_by_id=staff_b.id,
        )
        db.session.add(target_b)
        db.session.commit()
        staff_a_id = staff_a.id
        loc_a_id = loc_a.id
        target_b_id = target_b.id

    login(staff_a_id)
    finance_page = client.get("/finance")
    csrf_token = _extract_csrf_token(finance_page.data)
    csv_content = (
        "tx_type,payer_payee,amount,tx_date,location_id,handler_id,payment_method,category,description\n"
        f"income,Cross Site Merge Candidate,700,2026-04-02,{loc_a_id},{staff_a_id},cash,tuition,duplicate row\n"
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
            "merge_target_tx_id": str(target_b_id),
        },
    )
    assert confirm.status_code == 422
    assert confirm.is_json
    assert confirm.get_json()["code"] == "invalid_merge_target"


def test_export_scheduler_skips_disabled_schedule(app):
    from app.services.export_service import run_due_report_schedules

    with app.app_context():
        admin = _create_user("admin_scheduler_disabled", "Admin", site_id=1)
        disabled = ReportSchedule(
            site_id=1,
            report_type="transactions",
            frequency="daily",
            next_run_at=datetime.utcnow() - timedelta(hours=1),
            is_enabled=False,
            created_by_id=admin.id,
            updated_by_id=admin.id,
        )
        db.session.add(disabled)
        db.session.commit()

        result = run_due_report_schedules(actor=admin)
        processed = {item["schedule_id"] for item in result}
        assert disabled.id not in processed


def test_export_scheduler_skips_not_due_schedule(app):
    from app.services.export_service import run_due_report_schedules

    with app.app_context():
        admin = _create_user("admin_scheduler_future", "Admin", site_id=1)
        future = ReportSchedule(
            site_id=1,
            report_type="transactions",
            frequency="daily",
            next_run_at=datetime.utcnow() + timedelta(hours=2),
            is_enabled=True,
            created_by_id=admin.id,
            updated_by_id=admin.id,
        )
        db.session.add(future)
        db.session.commit()

        result = run_due_report_schedules(actor=admin)
        processed = {item["schedule_id"] for item in result}
        assert future.id not in processed
