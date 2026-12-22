"""users.email_verified

Existing accounts are treated as verified; new password sign-ups start False.

Revision ID: 027
Revises: 026
Create Date: 2026-12-22
"""
from alembic import op
import sqlalchemy as sa

revision = "027"
down_revision = "026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("email_verified", sa.Boolean(), nullable=False,
                                     server_default=sa.text("true")))


def downgrade() -> None:
    op.drop_column("users", "email_verified")
