"""The quiet experiment: see app/services/experiment.py."""
from datetime import date, datetime
from typing import Optional

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.core.database import Base


class Experiment(Base):
    __tablename__ = "experiments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    #: Set when a person stops it. A finished one just runs out of weeks.
    stopped_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    weeks: Mapped[int] = mapped_column(Integer, nullable=False)
    per_week: Mapped[int] = mapped_column(Integer, nullable=False)


class ExperimentPick(Base):
    __tablename__ = "experiment_picks"
    __table_args__ = (UniqueConstraint("experiment_id", "symbol"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    experiment_id: Mapped[int] = mapped_column(ForeignKey("experiments.id"), nullable=False, index=True)
    week: Mapped[int] = mapped_column(Integer, nullable=False)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    analysed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    #: False: drawn, but without enough evidence to analyse. Never paid for.
    analysed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    #: The committee's confidence, 0-100: what is being tested.
    score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    #: Would have been shown to users as a positive analysis.
    positive: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: Which version of the instructions and rules judged it.
    version: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    detail: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)


class ReplayPick(Base):
    """One analysis of a past day: see app/services/replay.py."""
    __tablename__ = "replay_picks"
    __table_args__ = (UniqueConstraint("version", "as_of", "symbol"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    version: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    as_of: Mapped[date] = mapped_column(Date, nullable=False)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    #: False: not enough was known that day. Never paid for.
    analysed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    #: Both the analyst and the chair would buy.
    positive: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    detail: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
