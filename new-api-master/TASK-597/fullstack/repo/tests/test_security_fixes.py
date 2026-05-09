from io import BytesIO
from pathlib import Path
import re
from datetime import date

import pytest

from app.extensions import db
from app.models import Attachment, Location, Review, Trainee, Transaction, User
from app.services.finance_service import make_fingerprint
from sqlalchemy import text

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
        raise AssertionError("csrf token not found in response body")
    return match.group(1)


def test_sqlite_foreign_keys_are_enabled(app):
    with app.app_context():
        enabled = db.session.execute(text("PRAGMA foreign_keys")).scalar_one()
        assert enabled == 1


def test_trainee_list_requires_permission(app, client, login):
    with app.app_context():
        auditor = _create_user("auditor01", "Auditor")
        db.session.commit()
        auditor_id = auditor.id

    login(auditor_id)
    resp = client.get("/trainees")
    assert resp.status_code == 403


def test_review_attachment_download_enforces_object_scope(app, client, login):
    with app.app_context():
        owner = _create_user("inst_owner", "Instructor")
        outsider = _create_user("inst_out", "Instructor")
        loc = Location(name="North Campus")
        db.session.add(loc)
        db.session.flush()

        trainee = Trainee(
            full_name="Student A",
            phone="13800009999",
            instructor_id=owner.id,
            location_id=loc.id,
        )
        db.session.add(trainee)
        db.session.flush()

        review = Review(
            trainee_id=trainee.id,
            instructor_id=owner.id,
            author_id=owner.id,
            professionalism=5,
            punctuality=5,
            vehicle_condition=5,
            overall_score=5,
            content="great",
            status="approved",
            created_by_id=owner.id,
            updated_by_id=owner.id,
        )
        db.session.add(review)
        db.session.flush()

        upload_dir = Path(app.config["UPLOAD_DIR"])
        upload_dir.mkdir(parents=True, exist_ok=True)
        file_path = upload_dir / "review_attachment.pdf"
        file_path.write_bytes(b"demo")

        attachment = Attachment(
            site_id=owner.site_id,
            entity_type="review",
            entity_id=review.id,
            version=1,
            original_name="review.pdf",
            stored_path=str(file_path),
            mime_type="application/pdf",
            size_bytes=file_path.stat().st_size,
            created_by_id=owner.id,
            updated_by_id=owner.id,
        )
        db.session.add(attachment)
        db.session.commit()

        owner_id = owner.id
        outsider_id = outsider.id
        attachment_id = attachment.id

    login(outsider_id)
    denied = client.get(f"/files/attachments/{attachment_id}/download")
    assert denied.status_code == 403

    login(owner_id)
    allowed = client.get(f"/files/attachments/{attachment_id}/download")
    assert allowed.status_code == 200


def test_post_without_csrf_token_is_rejected(app, client, login):
    with app.app_context():
        admin = _create_user("admin1", "Admin")
        db.session.commit()
        admin_id = admin.id

    login(admin_id)
    resp = client.post("/auth/logout")
    assert resp.status_code == 400


def test_blacklisted_user_review_submission_is_forbidden(app, client, login):
    with app.app_context():
        instructor = _create_user("inst_black", "Instructor", is_blacklisted=True)
        loc = Location(name="South Campus")
        db.session.add(loc)
        db.session.flush()
        trainee = Trainee(
            full_name="Student B",
            phone="13800008888",
            instructor_id=instructor.id,
            location_id=loc.id,
        )
        db.session.add(trainee)
        db.session.commit()
        instructor_id = instructor.id

    login(instructor_id)
    form = client.get("/reviews/new")
    assert form.status_code == 403


def test_exports_center_authorization_matrix(app, client, login):
    unauthenticated = client.get("/exports")
    assert unauthenticated.status_code == 302

    with app.app_context():
        instructor = _create_user("inst_exports_matrix", "Instructor")
        admin = _create_user("admin_exports_matrix", "Admin")
        db.session.commit()
        instructor_id = instructor.id
        admin_id = admin.id

    login(instructor_id)
    forbidden = client.get("/exports")
    assert forbidden.status_code == 403

    login(admin_id)
    allowed = client.get("/exports")
    assert allowed.status_code == 200


def test_finance_update_saves_new_attachment_version(app, client, login):
    with app.app_context():
        staff = _create_user("staff02", "Staff")
        loc = Location(name="West Campus")
        db.session.add(loc)
        db.session.flush()
        tx = Transaction(
            tx_type="income",
            payer_payee="Student C",
            amount=1000.0,
            tx_date=date(2026, 3, 1),
            location_id=loc.id,
            handler_id=staff.id,
            payment_method="cash",
            category="tuition",
            description="init",
            status="active",
            fingerprint=make_fingerprint(
                {
                    "payer_payee": "Student C",
                    "amount": 1000.0,
                    "tx_date": date(2026, 3, 1),
                    "location_id": loc.id,
                    "payment_method": "cash",
                }
            ),
            version=1,
            created_by_id=staff.id,
            updated_by_id=staff.id,
        )
        db.session.add(tx)
        db.session.commit()
        staff_id = staff.id
        tx_id = tx.id
        loc_id = loc.id

    login(staff_id)
    edit_form = client.get(f"/finance/{tx_id}/edit")
    csrf_token = _extract_csrf_token(edit_form.data)
    resp = client.post(
        f"/finance/{tx_id}",
        data={
            "csrf_token": csrf_token,
            "tx_type": "income",
            "payer_payee": "Student C",
            "amount": "1200",
            "tx_date": "2026-03-01",
            "location_id": str(loc_id),
            "handler_id": str(staff_id),
            "payment_method": "cash",
            "category": "tuition",
            "description": "updated",
            "reason": "adjustment",
            "attachment": (BytesIO(b"new-pdf"), "new-proof.pdf"),
        },
        content_type="multipart/form-data",
    )
    assert resp.status_code == 302

    with app.app_context():
        tx = db.session.get(Transaction, tx_id)
        assert tx.version == 2
        attachment = (
            Attachment.query.filter_by(entity_type="transaction", entity_id=tx_id)
            .order_by(Attachment.id.desc())
            .first()
        )
        assert attachment is not None
        assert attachment.version == 2


def test_review_create_uses_trainee_instructor_when_dropdown_value_missing(
    app, client, login
):
    with app.app_context():
        admin = _create_user("admin_review_fallback", "Admin")
        instructor = _create_user("inst_review_fallback", "Instructor")
        loc = Location(name="Fallback Campus")
        db.session.add(loc)
        db.session.flush()
        trainee = Trainee(
            full_name="Student Review Fallback",
            phone="13800007777",
            instructor_id=instructor.id,
            location_id=loc.id,
        )
        db.session.add(trainee)
        db.session.commit()
        admin_id = admin.id
        trainee_id = trainee.id
        instructor_id = instructor.id

    login(admin_id)
    form = client.get("/reviews/new")
    assert form.status_code == 200
    csrf_token = _extract_csrf_token(form.data)

    submit = client.post(
        "/reviews",
        data={
            "csrf_token": csrf_token,
            "trainee_id": str(trainee_id),
            "instructor_id": "",
            "fallback_instructor_id": "",
            "professionalism": "5",
            "punctuality": "5",
            "vehicle_condition": "5",
            "overall_score": "5",
            "content": "solid progress and smooth control",
        },
    )
    assert submit.status_code == 302

    with app.app_context():
        created = Review.query.order_by(Review.id.desc()).first()
        assert created is not None
        assert created.trainee_id == trainee_id
        assert created.instructor_id == instructor_id
