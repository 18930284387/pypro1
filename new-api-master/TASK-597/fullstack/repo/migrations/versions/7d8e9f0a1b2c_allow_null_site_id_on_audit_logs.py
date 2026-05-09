"""allow null site_id on audit logs

Revision ID: 7d8e9f0a1b2c
Revises: 2b3c4d5e6f70
Create Date: 2026-04-11 11:10:00.000000

"""

from alembic import op
import sqlalchemy as sa


revision = "7d8e9f0a1b2c"
down_revision = "2b3c4d5e6f70"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("audit_logs", schema=None) as batch_op:
        batch_op.alter_column(
            "site_id",
            existing_type=sa.Integer(),
            nullable=True,
            server_default=None,
            existing_server_default=sa.text("1"),
        )


def downgrade():
    op.execute("UPDATE audit_logs SET site_id = 1 WHERE site_id IS NULL")
    with op.batch_alter_table("audit_logs", schema=None) as batch_op:
        batch_op.alter_column(
            "site_id",
            existing_type=sa.Integer(),
            nullable=False,
            server_default=sa.text("1"),
            existing_server_default=sa.text("1"),
        )
