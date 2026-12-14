"""users.notify_morning_brief

Revision ID: 025
Revises: 024
Create Date: 2026-12-14
"""
from alembic import op
import sqlalchemy as sa

revision = "025"
down_revision = "024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("notify_morning_brief", sa.Boolean(), nullable=False,
                                     server_default=sa.text("true")))


def downgrade() -> None:
    op.drop_column("users", "notify_morning_brief")
