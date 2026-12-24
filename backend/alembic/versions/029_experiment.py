"""experiments, experiment_picks: the quiet experiment

Revision ID: 029
Revises: 028
Create Date: 2026-12-25
"""
from alembic import op

from app.db.models.experiment import Experiment, ExperimentPick

revision = "029"
down_revision = "028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for model in (Experiment, ExperimentPick):
        model.__table__.create(op.get_bind(), checkfirst=True)


def downgrade() -> None:
    for model in (ExperimentPick, Experiment):
        model.__table__.drop(op.get_bind(), checkfirst=True)
