"""recommendations.day30_*: the result at the close of day 30

Kept beside outcome_*, which stay as they were recorded.

Revision ID: 028
Revises: 027
Create Date: 2026-12-24
"""
from alembic import op
import sqlalchemy as sa

revision = "028"
down_revision = "027"
branch_labels = None
depends_on = None

COLS = ("day30_price", "day30_return_pct", "day30_market_pct")


def upgrade() -> None:
    for c in COLS:
        op.add_column("recommendations", sa.Column(c, sa.Float(), nullable=True))


def downgrade() -> None:
    for c in COLS:
        op.drop_column("recommendations", c)
