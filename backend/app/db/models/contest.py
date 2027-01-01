"""What the contestants chose: see app/services/contest.py."""
from datetime import date, datetime
from typing import List, Optional

from sqlalchemy import JSON, Date, DateTime, Float, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.core.database import Base


class ContestPick(Base):
    """One contestant's 20 stocks for one month. Never changed afterwards."""
    __tablename__ = "contest_picks"

    month: Mapped[str] = mapped_column(String(7), primary_key=True)   # 2027-01
    player: Mapped[str] = mapped_column(String(12), primary_key=True)
    #: The session whose closing prices it was told. It counts from the next
    #: morning on.
    chosen_on: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    #: The model that answered. None for the algorithm, which is not one.
    model: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    #: [{symbol, name, sector, price, since, why}]. `since`: the month in which it joined.
    stocks: Mapped[List[dict]] = mapped_column(JSON, nullable=False)
    #: What in the state of the market mattered to the choice.
    market: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
