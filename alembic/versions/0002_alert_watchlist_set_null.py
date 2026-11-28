"""alerts.watchlist_id: nullable, ON DELETE SET NULL.

Deleting a watchlist item that already produced alerts violated the NOT NULL
foreign key and returned HTTP 500. Alerts are kept as history instead.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-28
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

# 0001 created the FK unnamed; PostgreSQL names it "<table>_<column>_fkey".
# The convention lets SQLite batch mode reflect the unnamed FK under the same name.
_NAMING = {"fk": "%(table_name)s_%(column_0_name)s_fkey"}
_FK = "alerts_watchlist_id_fkey"


def upgrade() -> None:
    with op.batch_alter_table("alerts", naming_convention=_NAMING) as batch:
        batch.drop_constraint(_FK, type_="foreignkey")
        batch.alter_column("watchlist_id", existing_type=sa.Integer(), nullable=True)
        batch.create_foreign_key(_FK, "watchlists", ["watchlist_id"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    # Rows orphaned by SET NULL cannot satisfy NOT NULL; drop them first.
    op.execute("DELETE FROM alerts WHERE watchlist_id IS NULL")
    with op.batch_alter_table("alerts", naming_convention=_NAMING) as batch:
        batch.drop_constraint(_FK, type_="foreignkey")
        batch.alter_column("watchlist_id", existing_type=sa.Integer(), nullable=False)
        batch.create_foreign_key(_FK, "watchlists", ["watchlist_id"], ["id"])
