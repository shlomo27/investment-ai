"""What was explained about a stock, and when: see app/services/explanations.py."""
from datetime import date, datetime
from typing import Optional

from sqlalchemy import JSON, Date, DateTime, Float, Integer, String
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.core.database import Base


class StockExplanation(Base):
    __tablename__ = "stock_explanations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    #: "ok", or "no_data": too little is reported to explain it. Never paid for.
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    #: Why it was written now: new, month, moved or results.
    reason: Mapped[str] = mapped_column(String(16), nullable=False)
    price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    #: The end of the last quarter it knew. Newer statements call for a new one.
    statements_to: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    #: Computed, not written by a model: trend, comparisons, warning signs.
    facts: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    #: In English. Translated when it is read.
    text: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    model: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    cost_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
