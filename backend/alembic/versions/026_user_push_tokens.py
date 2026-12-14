"""users.push_tokens

Revision ID: 026
Revises: 025
Create Date: 2026-12-14
"""
from alembic import op
import sqlalchemy as sa

revision = "026"
down_revision = "025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("push_tokens", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "push_tokens")
