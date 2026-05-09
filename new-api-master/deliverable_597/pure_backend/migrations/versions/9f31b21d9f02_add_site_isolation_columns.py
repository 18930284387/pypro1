"""add site isolation columns

Revision ID: 9f31b21d9f02
Revises: c218730f79a4
Create Date: 2026-04-10 12:30:00.000000

"""

from alembic import op
import sqlalchemy as sa


revision = "9f31b21d9f02"
down_revision = "c218730f79a4"
branch_labels = None
depends_on = None


TABLES_WITH_SITE = [
    "users",
    "locations",
    "trainees",
    "training_notes",
    "monthly_closures",
    "transactions",
    "transaction_versions",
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


def upgrade():
    op.create_table(
        "sites",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    op.execute("INSERT INTO sites (id, name) VALUES (1, 'Default Site')")

    for table_name in TABLES_WITH_SITE:
        with op.batch_alter_table(table_name, schema=None) as batch_op:
            batch_op.add_column(
                sa.Column(
                    "site_id",
                    sa.Integer(),
                    nullable=False,
                    server_default=sa.text("1"),
                )
            )
            batch_op.create_index(f"ix_{table_name}_site_id", ["site_id"], unique=False)
            batch_op.create_foreign_key(
                f"fk_{table_name}_site_id_sites",
                "sites",
                ["site_id"],
                ["id"],
            )


def downgrade():
    for table_name in reversed(TABLES_WITH_SITE):
        with op.batch_alter_table(table_name, schema=None) as batch_op:
            batch_op.drop_constraint(
                f"fk_{table_name}_site_id_sites", type_="foreignkey"
            )
            batch_op.drop_index(f"ix_{table_name}_site_id")
            batch_op.drop_column("site_id")

    op.drop_table("sites")
