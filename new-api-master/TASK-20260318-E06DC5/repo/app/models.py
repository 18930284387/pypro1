from datetime import datetime

from sqlalchemy import CheckConstraint, Numeric, UniqueConstraint
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db


class AuditMixin:
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    updated_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)


class Site(db.Model):
    __tablename__ = "sites"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)


class User(db.Model, AuditMixin):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(
        db.Integer, db.ForeignKey("sites.id"), nullable=False, index=True, default=1
    )
    username = db.Column(db.String(80), nullable=False, unique=True, index=True)
    full_name = db.Column(db.String(120), nullable=False)
    role = db.Column(db.String(20), nullable=False, index=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    is_blacklisted = db.Column(db.Boolean, nullable=False, default=False)
    password_hash = db.Column(db.String(255), nullable=False)

    failed_login_count = db.Column(db.Integer, nullable=False, default=0)
    lock_until = db.Column(db.DateTime, nullable=True)
    last_login_at = db.Column(db.DateTime, nullable=True)

    notification_summary_mode = db.Column(db.Boolean, nullable=False, default=False)

    def set_password(self, password):
        try:
            self.password_hash = generate_password_hash(password)
        except ValueError as exc:
            if "malloc" not in str(exc).lower():
                raise
            self.password_hash = generate_password_hash(
                password, method="pbkdf2:sha256:600000"
            )

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Location(db.Model):
    __tablename__ = "locations"
    __table_args__ = (
        UniqueConstraint("site_id", "name", name="uq_locations_site_name"),
    )

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(
        db.Integer, db.ForeignKey("sites.id"), nullable=False, index=True, default=1
    )
    name = db.Column(db.String(100), nullable=False)


class Trainee(db.Model, AuditMixin):
    __tablename__ = "trainees"

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(
        db.Integer, db.ForeignKey("sites.id"), nullable=False, index=True, default=1
    )
    full_name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(30), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="active")
    instructor_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=True, index=True
    )
    location_id = db.Column(
        db.Integer, db.ForeignKey("locations.id"), nullable=False, index=True
    )

    instructor = db.relationship("User", foreign_keys=[instructor_id])
    location = db.relationship("Location")


class TrainingNote(db.Model, AuditMixin):
    __tablename__ = "training_notes"

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(
        db.Integer, db.ForeignKey("sites.id"), nullable=False, index=True, default=1
    )
    trainee_id = db.Column(
        db.Integer, db.ForeignKey("trainees.id"), nullable=False, index=True
    )
    instructor_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    note_type = db.Column(db.String(50), nullable=False, default="operation")
    content = db.Column(db.Text, nullable=False)

    trainee = db.relationship("Trainee")
    instructor = db.relationship("User", foreign_keys=[instructor_id])


class MonthlyClosure(db.Model, AuditMixin):
    __tablename__ = "monthly_closures"

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(
        db.Integer, db.ForeignKey("sites.id"), nullable=False, index=True, default=1
    )
    year = db.Column(db.Integer, nullable=False, index=True)
    month = db.Column(db.Integer, nullable=False, index=True)
    location_id = db.Column(
        db.Integer, db.ForeignKey("locations.id"), nullable=False, index=True
    )
    closed_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint("year", "month", "location_id", name="uq_closure_ym_loc"),
    )


class Transaction(db.Model, AuditMixin):
    __tablename__ = "transactions"
    __table_args__ = (
        CheckConstraint(
            "tx_type IN ('income', 'expense')", name="ck_transactions_tx_type"
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(
        db.Integer, db.ForeignKey("sites.id"), nullable=False, index=True, default=1
    )
    tx_type = db.Column(db.String(10), nullable=False, index=True)  # income / expense
    payer_payee = db.Column(db.String(120), nullable=False)
    amount = db.Column(Numeric(12, 2), nullable=False)
    tx_date = db.Column(db.Date, nullable=False, index=True)
    location_id = db.Column(
        db.Integer, db.ForeignKey("locations.id"), nullable=False, index=True
    )
    handler_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    payment_method = db.Column(db.String(30), nullable=False)
    category = db.Column(db.String(50), nullable=False)
    description = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(20), nullable=False, default="active", index=True)
    void_reason = db.Column(db.String(255), nullable=True)
    fingerprint = db.Column(db.String(64), nullable=False, index=True)
    version = db.Column(db.Integer, nullable=False, default=1)
    reverse_of_tx_id = db.Column(
        db.Integer, db.ForeignKey("transactions.id"), nullable=True, index=True
    )

    location = db.relationship("Location")
    handler = db.relationship("User", foreign_keys=[handler_id])


class TransactionVersion(db.Model):
    __tablename__ = "transaction_versions"

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(
        db.Integer, db.ForeignKey("sites.id"), nullable=False, index=True, default=1
    )
    transaction_id = db.Column(
        db.Integer, db.ForeignKey("transactions.id"), nullable=False, index=True
    )
    version = db.Column(db.Integer, nullable=False)
    snapshot_json = db.Column(db.Text, nullable=False)
    change_reason = db.Column(db.String(255), nullable=True)
    changed_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    changed_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    transaction = db.relationship("Transaction")
    changed_by = db.relationship("User")


class Attachment(db.Model, AuditMixin):
    __tablename__ = "attachments"

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(
        db.Integer, db.ForeignKey("sites.id"), nullable=False, index=True, default=1
    )
    entity_type = db.Column(db.String(30), nullable=False, index=True)
    entity_id = db.Column(db.Integer, nullable=False, index=True)
    version = db.Column(db.Integer, nullable=False, default=1)
    original_name = db.Column(db.String(255), nullable=False)
    stored_path = db.Column(db.String(400), nullable=False, unique=True)
    mime_type = db.Column(db.String(100), nullable=False)
    size_bytes = db.Column(db.Integer, nullable=False)


class ImportBatch(db.Model, AuditMixin):
    __tablename__ = "import_batches"

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(
        db.Integer, db.ForeignKey("sites.id"), nullable=False, index=True, default=1
    )
    source_file = db.Column(db.String(255), nullable=False)
    total_rows = db.Column(db.Integer, nullable=False)
    valid_rows = db.Column(db.Integer, nullable=False)
    rejected_rows = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(20), nullable=False, default="preview")


class ImportRowError(db.Model):
    __tablename__ = "import_row_errors"

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(
        db.Integer, db.ForeignKey("sites.id"), nullable=False, index=True, default=1
    )
    batch_id = db.Column(
        db.Integer, db.ForeignKey("import_batches.id"), nullable=False, index=True
    )
    row_number = db.Column(db.Integer, nullable=False)
    error_message = db.Column(db.String(255), nullable=False)


class ImportRowStaging(db.Model):
    __tablename__ = "import_row_staging"

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(
        db.Integer, db.ForeignKey("sites.id"), nullable=False, index=True, default=1
    )
    batch_id = db.Column(
        db.Integer, db.ForeignKey("import_batches.id"), nullable=False, index=True
    )
    row_number = db.Column(db.Integer, nullable=False)
    payload_json = db.Column(db.Text, nullable=False)


class DuplicateDecision(db.Model):
    __tablename__ = "duplicate_decisions"

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(
        db.Integer, db.ForeignKey("sites.id"), nullable=False, index=True, default=1
    )
    context = db.Column(db.String(20), nullable=False, index=True)
    decision = db.Column(db.String(20), nullable=False)
    operator_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    target_tx_id = db.Column(
        db.Integer, db.ForeignKey("transactions.id"), nullable=True
    )
    transaction_id = db.Column(
        db.Integer, db.ForeignKey("transactions.id"), nullable=True, index=True
    )
    batch_id = db.Column(db.Integer, db.ForeignKey("import_batches.id"), nullable=True)
    row_number = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class Notification(db.Model, AuditMixin):
    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(
        db.Integer, db.ForeignKey("sites.id"), nullable=False, index=True, default=1
    )
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    event_type = db.Column(db.String(60), nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    content = db.Column(db.Text, nullable=False)
    is_read = db.Column(db.Boolean, nullable=False, default=False)


class ReportSchedule(db.Model, AuditMixin):
    __tablename__ = "report_schedules"

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(
        db.Integer, db.ForeignKey("sites.id"), nullable=False, index=True, default=1
    )
    report_type = db.Column(db.String(40), nullable=False, index=True)
    frequency = db.Column(db.String(20), nullable=False)
    next_run_at = db.Column(db.DateTime, nullable=False, index=True)
    is_enabled = db.Column(db.Boolean, nullable=False, default=True)


class TaskItem(db.Model, AuditMixin):
    __tablename__ = "task_items"

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(
        db.Integer, db.ForeignKey("sites.id"), nullable=False, index=True, default=1
    )
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=True)
    source_event_type = db.Column(db.String(60), nullable=True, index=True)
    source_ref = db.Column(db.String(120), nullable=True)
    priority = db.Column(db.String(20), nullable=False, default="medium", index=True)
    status = db.Column(db.String(20), nullable=False, default="pending", index=True)
    due_at = db.Column(db.DateTime, nullable=True)
    assignee_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=True, index=True
    )

    assignee = db.relationship("User", foreign_keys=[assignee_id])


class TaskActionLog(db.Model):
    __tablename__ = "task_action_logs"

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(
        db.Integer, db.ForeignKey("sites.id"), nullable=False, index=True, default=1
    )
    task_id = db.Column(
        db.Integer, db.ForeignKey("task_items.id"), nullable=False, index=True
    )
    actor_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    action = db.Column(db.String(40), nullable=False)
    note = db.Column(db.String(255), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    task = db.relationship("TaskItem")
    actor = db.relationship("User")


class EventSubscription(db.Model):
    __tablename__ = "event_subscriptions"

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(
        db.Integer, db.ForeignKey("sites.id"), nullable=False, index=True, default=1
    )
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    event_type = db.Column(db.String(60), nullable=False, index=True)
    is_enabled = db.Column(db.Boolean, nullable=False, default=True)

    __table_args__ = (
        UniqueConstraint("user_id", "event_type", name="uq_user_event_sub"),
    )


class ReviewDimension(db.Model):
    __tablename__ = "review_dimensions"

    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(40), nullable=False, unique=True)
    label = db.Column(db.String(80), nullable=False)
    is_enabled = db.Column(db.Boolean, nullable=False, default=True)


class Review(db.Model, AuditMixin):
    __tablename__ = "reviews"

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(
        db.Integer, db.ForeignKey("sites.id"), nullable=False, index=True, default=1
    )
    trainee_id = db.Column(
        db.Integer, db.ForeignKey("trainees.id"), nullable=False, index=True
    )
    instructor_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    author_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    professionalism = db.Column(db.Integer, nullable=False)
    punctuality = db.Column(db.Integer, nullable=False)
    vehicle_condition = db.Column(db.Integer, nullable=False)
    overall_score = db.Column(db.Integer, nullable=False)
    content = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(20), nullable=False, default="pending", index=True)

    trainee = db.relationship("Trainee")
    instructor = db.relationship("User", foreign_keys=[instructor_id])
    author = db.relationship("User", foreign_keys=[author_id])


class ReviewLike(db.Model):
    __tablename__ = "review_likes"

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(
        db.Integer, db.ForeignKey("sites.id"), nullable=False, index=True, default=1
    )
    review_id = db.Column(
        db.Integer, db.ForeignKey("reviews.id"), nullable=False, index=True
    )
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint("review_id", "user_id", name="uq_like_review_user"),
    )


class ReviewReport(db.Model, AuditMixin):
    __tablename__ = "review_reports"

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(
        db.Integer, db.ForeignKey("sites.id"), nullable=False, index=True, default=1
    )
    review_id = db.Column(
        db.Integer, db.ForeignKey("reviews.id"), nullable=False, index=True
    )
    reporter_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    reason = db.Column(db.String(255), nullable=False)


class Dispute(db.Model, AuditMixin):
    __tablename__ = "disputes"

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(
        db.Integer, db.ForeignKey("sites.id"), nullable=False, index=True, default=1
    )
    review_id = db.Column(
        db.Integer, db.ForeignKey("reviews.id"), nullable=False, index=True
    )
    statement = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(20), nullable=False, default="open")


class DisputeStatement(db.Model, AuditMixin):
    __tablename__ = "dispute_statements"

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(
        db.Integer, db.ForeignKey("sites.id"), nullable=False, index=True, default=1
    )
    dispute_id = db.Column(
        db.Integer, db.ForeignKey("disputes.id"), nullable=False, index=True
    )
    content = db.Column(db.Text, nullable=False)


class ArbitrationRecord(db.Model, AuditMixin):
    __tablename__ = "arbitration_records"

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(
        db.Integer, db.ForeignKey("sites.id"), nullable=False, index=True, default=1
    )
    dispute_id = db.Column(
        db.Integer, db.ForeignKey("disputes.id"), nullable=False, index=True
    )
    decision = db.Column(db.String(100), nullable=False)
    notes = db.Column(db.Text, nullable=True)


class ModerationLog(db.Model):
    __tablename__ = "moderation_logs"

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(
        db.Integer, db.ForeignKey("sites.id"), nullable=False, index=True, default=1
    )
    review_id = db.Column(
        db.Integer, db.ForeignKey("reviews.id"), nullable=False, index=True
    )
    action = db.Column(db.String(30), nullable=False)
    reason = db.Column(db.String(255), nullable=False)
    actor_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class AuditLog(db.Model):
    __tablename__ = "audit_logs"

    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(
        db.Integer, db.ForeignKey("sites.id"), nullable=True, index=True
    )
    actor_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=True, index=True
    )
    action = db.Column(db.String(120), nullable=False, index=True)
    category = db.Column(db.String(50), nullable=False, index=True)
    detail = db.Column(db.Text, nullable=False)
    ip = db.Column(db.String(45), nullable=True)
    created_at = db.Column(
        db.DateTime, nullable=False, default=datetime.utcnow, index=True
    )
