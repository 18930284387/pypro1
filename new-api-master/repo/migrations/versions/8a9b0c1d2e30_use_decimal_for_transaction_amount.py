"""use decimal for transaction amount

Revision ID: 8a9b0c1d2e30
Revises: 4c5d6e7f8a90
Create Date: 2026-04-13 10:00:00.000000

"""

from alembic import op
import sqlalchemy as sa


revision = "8a9b0c1d2e30"
down_revision = "4c5d6e7f8a90"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("transactions", schema=None) as batch_op:
        batch_op.alter_column(
            "amount",
            existing_type=sa.Float(),
            type_=sa.Numeric(12, 2),
            nullable=False,
        )


def downgrade():
    with op.batch_alter_table("transactions", schema=None) as batch_op:
        batch_op.alter_column(
            "amount",
            existing_type=sa.Numeric(12, 2),
            type_=sa.Float(),
            nullable=False,
        )
