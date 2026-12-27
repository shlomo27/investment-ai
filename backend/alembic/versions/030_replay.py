"""replay_picks: the committee on past days

Revision ID: 030
Revises: 029
Create Date: 2026-12-27
"""
from alembic import op

from app.db.models.experiment import ReplayPick

revision = "030"
down_revision = "029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    ReplayPick.__table__.create(op.get_bind(), checkfirst=True)


def downgrade() -> None:
    ReplayPick.__table__.drop(op.get_bind(), checkfirst=True)
