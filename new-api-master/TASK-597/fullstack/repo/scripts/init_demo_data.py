import os
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app import create_app
from app.extensions import db
from app.models import (
    AuditLog,
    Dispute,
    Location,
    Review,
    Site,
    Trainee,
    TrainingNote,
    Transaction,
    TransactionVersion,
    User,
)
from app.services.finance_service import make_fingerprint
from app.services.auth_service import validate_password_rule


def ensure_user(username, full_name, role, password, is_active=True):
    user = User.query.filter_by(username=username).first()
    if user:
        return user

    resolved_password = password() if callable(password) else password
    user = User(
        site_id=1,
        username=username,
        full_name=full_name,
        role=role,
        is_active=is_active,
    )
    user.set_password(resolved_password)
    db.session.add(user)
    db.session.flush()
    return user


def resolve_demo_password(account_key):
    specific = os.getenv(f"DEMO_{account_key.upper()}_PASSWORD")
    fallback = os.getenv("DEMO_DEFAULT_PASSWORD")
    password = (specific or fallback or "").strip()
    if not password:
        raise ValueError("DEMO_DEFAULT_PASSWORD is required")
    if not validate_password_rule(password):
        raise ValueError(f"Password for {account_key} does not satisfy password policy")
    return password


def main():
    app = create_app()
    with app.app_context():
        if not db.session.get(Site, 1):
            db.session.add(Site(id=1, name="Default Site"))
            db.session.flush()

        admin = User.query.filter_by(role="Admin").order_by(User.id.asc()).first()
        if not admin:
            raise RuntimeError("No admin user found. Run init_db first.")

        staff = ensure_user(
            "staff01", "Front Staff", "Staff", lambda: resolve_demo_password("staff01")
        )
        instructor_a = ensure_user(
            "inst01",
            "Instructor A",
            "Instructor",
            lambda: resolve_demo_password("inst01"),
        )
        instructor_b = ensure_user(
            "inst02",
            "Instructor B",
            "Instructor",
            lambda: resolve_demo_password("inst02"),
        )
        ensure_user(
            "audit01", "Audit User", "Auditor", lambda: resolve_demo_password("audit01")
        )

        if Location.query.count() == 0:
            db.session.add_all(
                [
                    Location(name="North Campus", site_id=1),
                    Location(name="South Campus", site_id=1),
                    Location(name="West Campus", site_id=1),
                ]
            )
            db.session.flush()
        locations = Location.query.order_by(Location.id.asc()).all()

        if Trainee.query.count() == 0:
            trainees = [
                Trainee(
                    site_id=1,
                    full_name="Zhang San",
                    phone="13800000001",
                    instructor_id=instructor_a.id,
                    location_id=locations[0].id,
                ),
                Trainee(
                    site_id=1,
                    full_name="Li Si",
                    phone="13800000002",
                    instructor_id=instructor_a.id,
                    location_id=locations[1].id,
                ),
                Trainee(
                    site_id=1,
                    full_name="Wang Wu",
                    phone="13800000003",
                    instructor_id=instructor_b.id,
                    location_id=locations[2].id,
                ),
            ]
            db.session.add_all(trainees)
            db.session.flush()

        trainees = Trainee.query.order_by(Trainee.id.asc()).all()

        if TrainingNote.query.count() == 0:
            db.session.add_all(
                [
                    TrainingNote(
                        site_id=1,
                        trainee_id=trainees[0].id,
                        instructor_id=instructor_a.id,
                        note_type="operation",
                        content="Start and stop practice",
                    ),
                    TrainingNote(
                        site_id=1,
                        trainee_id=trainees[1].id,
                        instructor_id=instructor_a.id,
                        note_type="operation",
                        content="Lane changing and turning",
                    ),
                    TrainingNote(
                        site_id=1,
                        trainee_id=trainees[2].id,
                        instructor_id=instructor_b.id,
                        note_type="assessment",
                        content="Mock road test",
                    ),
                ]
            )

        if Transaction.query.count() == 0:
            tx1_data = {
                "tx_type": "income",
                "payer_payee": "Zhang San",
                "amount": 3200,
                "tx_date": date.today() - timedelta(days=3),
                "location_id": locations[0].id,
                "payment_method": "cash",
            }
            tx1 = Transaction(
                site_id=1,
                tx_type=tx1_data["tx_type"],
                payer_payee=tx1_data["payer_payee"],
                amount=tx1_data["amount"],
                tx_date=tx1_data["tx_date"],
                location_id=tx1_data["location_id"],
                handler_id=staff.id,
                payment_method=tx1_data["payment_method"],
                category="tuition",
                description="Course fee",
                status="active",
                fingerprint=make_fingerprint(tx1_data),
                version=1,
                created_by_id=staff.id,
                updated_by_id=staff.id,
            )
            db.session.add(tx1)
            db.session.flush()
            db.session.add(
                TransactionVersion(
                    site_id=1,
                    transaction_id=tx1.id,
                    version=1,
                    snapshot_json='{"status":"active"}',
                    change_reason="seed create",
                    changed_by_id=staff.id,
                )
            )

            tx2_data = {
                "tx_type": "expense",
                "payer_payee": "Vehicle Repair Shop",
                "amount": 860,
                "tx_date": date.today() - timedelta(days=2),
                "location_id": locations[1].id,
                "payment_method": "bank",
            }
            tx2 = Transaction(
                site_id=1,
                tx_type=tx2_data["tx_type"],
                payer_payee=tx2_data["payer_payee"],
                amount=tx2_data["amount"],
                tx_date=tx2_data["tx_date"],
                location_id=tx2_data["location_id"],
                handler_id=staff.id,
                payment_method=tx2_data["payment_method"],
                category="maintenance",
                description="Brake system service",
                status="active",
                fingerprint=make_fingerprint(tx2_data),
                version=1,
                created_by_id=staff.id,
                updated_by_id=staff.id,
            )
            db.session.add(tx2)

        if Review.query.count() == 0:
            review = Review(
                site_id=1,
                trainee_id=trainees[0].id,
                instructor_id=instructor_a.id,
                author_id=staff.id,
                professionalism=5,
                punctuality=4,
                vehicle_condition=5,
                overall_score=5,
                content="Professional guidance and clear explanations.",
                status="approved",
                created_by_id=staff.id,
                updated_by_id=staff.id,
            )
            db.session.add(review)
            db.session.flush()
            db.session.add(
                Dispute(
                    site_id=1,
                    review_id=review.id,
                    statement="Need to verify one schedule detail.",
                    status="open",
                    created_by_id=admin.id,
                    updated_by_id=admin.id,
                )
            )

        db.session.add(
            AuditLog(
                actor_id=admin.id,
                action="seed.init",
                category="system",
                detail="demo data initialized",
                ip="127.0.0.1",
                created_at=datetime.now(UTC),
            )
        )

        db.session.commit()
        print("Demo data initialization completed.")


if __name__ == "__main__":
    main()
