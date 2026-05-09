"""location uniqueness per site

Revision ID: 4c5d6e7f8a90
Revises: 7d8e9f0a1b2c
Create Date: 2026-04-11 16:40:00.000000

"""

from alembic import op
import sqlalchemy as sa


revision = "4c5d6e7f8a90"
down_revision = "7d8e9f0a1b2c"
branch_labels = None
depends_on = None


def upgrade():
    with op.get_context().autocommit_block():
        op.execute("PRAGMA foreign_keys=OFF")
    op.execute(
        """
        CREATE TABLE locations_new (
            id INTEGER NOT NULL PRIMARY KEY,
            site_id INTEGER NOT NULL DEFAULT 1,
            name VARCHAR(100) NOT NULL,
            CONSTRAINT fk_locations_site_id_sites FOREIGN KEY(site_id) REFERENCES sites (id),
            CONSTRAINT uq_locations_site_name UNIQUE (site_id, name)
        )
        """
    )
    op.execute(
        """
        INSERT INTO locations_new (id, site_id, name)
        SELECT id, site_id, name FROM locations
        """
    )
    op.execute("DROP TABLE locations")
    op.execute("ALTER TABLE locations_new RENAME TO locations")
    op.execute("CREATE INDEX IF NOT EXISTS ix_locations_site_id ON locations (site_id)")
    with op.get_context().autocommit_block():
        op.execute("PRAGMA foreign_keys=ON")


def downgrade():
    with op.get_context().autocommit_block():
        op.execute("PRAGMA foreign_keys=OFF")
    op.execute(
        """
        CREATE TABLE locations_old (
            id INTEGER NOT NULL PRIMARY KEY,
            site_id INTEGER NOT NULL DEFAULT 1,
            name VARCHAR(100) NOT NULL UNIQUE,
            CONSTRAINT fk_locations_site_id_sites FOREIGN KEY(site_id) REFERENCES sites (id)
        )
        """
    )
    op.execute(
        """
        INSERT INTO locations_old (id, site_id, name)
        SELECT id, site_id, name FROM locations
        """
    )
    op.execute("DROP TABLE locations")
    op.execute("ALTER TABLE locations_old RENAME TO locations")
    op.execute("CREATE INDEX IF NOT EXISTS ix_locations_site_id ON locations (site_id)")
    with op.get_context().autocommit_block():
        op.execute("PRAGMA foreign_keys=ON")
