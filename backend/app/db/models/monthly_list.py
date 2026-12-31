"""The stocks of a month, as they were chosen: see app/services/monthly_list.py."""
from datetime import date, datetime
from typing import List, Optional

from sqlalchemy import JSON, Date, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.core.database import Base


class MonthlyList(Base):
    """One row a month. The stocks of a row are never changed afterwards: what
    the list is judged by has to be what was on it."""
    __tablename__ = "monthly_lists"

    month: Mapped[str] = mapped_column(String(7), primary_key=True)  # 2027-01
    #: The session whose closing prices it was chosen by. It counts from the
    #: next morning on.
    chosen_on: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    #: Of the rule it was chosen by, and how many stocks could be ranked.
    rule: Mapped[int] = mapped_column(Integer, nullable=False)
    ranked: Mapped[int] = mapped_column(Integer, nullable=False)
    #: [{symbol, name, sector, place, rise, grade, price, since, warnings}], in order.
    stocks: Mapped[List[dict]] = mapped_column(JSON, nullable=False)
    #: Since when customers see it. None: only the admin does.
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class MonthlyGrades(Base):
    """What the companies were graded by when a list was chosen, and what its
    stocks have filed since. Beside the list, which is never changed."""
    __tablename__ = "monthly_grades"

    month: Mapped[str] = mapped_column(String(7), primary_key=True)
    #: {symbol: its figures (services/economy.py) and its worth that day}, of every company ranked.
    companies: Mapped[dict] = mapped_column(JSON, nullable=False)
    #: {symbol: {day, grade}} of the stocks on the list that have filed since.
    filed: Mapped[dict] = mapped_column(JSON, nullable=False)
    #: The session after which they were last looked at.
    looked_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
