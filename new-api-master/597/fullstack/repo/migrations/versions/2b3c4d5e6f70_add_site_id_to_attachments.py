"""add site_id to attachments

Revision ID: 2b3c4d5e6f70
Revises: 9f31b21d9f02
Create Date: 2026-04-10 19:45:00.000000

"""

from alembic import op
import sqlalchemy as sa


revision = "2b3c4d5e6f70"
down_revision = "9f31b21d9f02"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("attachments", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "site_id",
                sa.Integer(),
                nullable=False,
                server_default=sa.text("1"),
            )
        )
        batch_op.create_index("ix_attachments_site_id", ["site_id"], unique=False)
        batch_op.create_foreign_key(
            "fk_attachments_site_id_sites",
            "sites",
            ["site_id"],
            ["id"],
        )

    op.execute(
        """
        UPDATE attachments
        SET site_id = (
            SELECT transactions.site_id
            FROM transactions
            WHERE attachments.entity_type = 'transaction'
              AND attachments.entity_id = transactions.id
        )
        WHERE entity_type = 'transaction'
        """
    )
    op.execute(
        """
        UPDATE attachments
        SET site_id = (
            SELECT reviews.site_id
            FROM reviews
            WHERE attachments.entity_type = 'review'
              AND attachments.entity_id = reviews.id
        )
        WHERE entity_type = 'review'
        """
    )
    op.execute(
        """
        UPDATE attachments
        SET site_id = (
            SELECT disputes.site_id
            FROM disputes
            WHERE attachments.entity_type = 'dispute'
              AND attachments.entity_id = disputes.id
        )
        WHERE entity_type = 'dispute'
        """
    )


def downgrade():
    with op.batch_alter_table("attachments", schema=None) as batch_op:
        batch_op.drop_constraint("fk_attachments_site_id_sites", type_="foreignkey")
        batch_op.drop_index("ix_attachments_site_id")
        batch_op.drop_column("site_id")
