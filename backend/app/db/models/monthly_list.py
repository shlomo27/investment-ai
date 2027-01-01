"""The lists of 20, as they were chosen: see app/services/monthly_list.py."""
from datetime import date, datetime
from typing import List, Optional

from sqlalchemy import JSON, Date, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.core.database import Base


class MonthlyList(Base):
    """One row a half-year, and one a month before the third rule. The stocks
    of a row are never changed afterwards: what the list is judged by has to be
    what was on it. What was replaced since is in ListChange."""
    __tablename__ = "monthly_lists"

    #: The first month it is for: 2027-01, and 2027-07 half a year later.
    month: Mapped[str] = mapped_column(String(7), primary_key=True)
    #: The session whose closing prices it was chosen by. It counts from the
    #: next morning on.
    chosen_on: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    #: Of the rule it was chosen by, and how many stocks could be ranked.
    rule: Mapped[int] = mapped_column(Integer, nullable=False)
    ranked: Mapped[int] = mapped_column(Integer, nullable=False)
    #: [{symbol, name, sector, place, part, of, grade, worth, price, since, warnings}], in order:
    #: `part` of the 20 by size, and `of` how many companies that it is the best.
    stocks: Mapped[List[dict]] = mapped_column(JSON, nullable=False)
    #: Since when customers see it. None: only the admin does.
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class ListChange(Base):
    """One stock that was replaced before its list was due to be chosen anew."""
    __tablename__ = "list_changes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    month: Mapped[str] = mapped_column(String(7), nullable=False, index=True)  # of the list
    #: The last session before it. Counted from the next morning on.
    day: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    #: Which stock left, and the one in its place, as in MonthlyList.stocks and
    #: with the day on which it `joined`.
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    stock: Mapped[dict] = mapped_column(JSON, nullable=False)
    #: bought, stopped, fell, renamed or owner.
    reason: Mapped[str] = mapped_column(String(10), nullable=False)
    #: Of a fall: {day, pct, index}.
    detail: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)


class MonthlyGrades(Base):
    """What the companies were graded by when a list was chosen, and what its
    stocks have filed since. Beside the list, which is never changed."""
    __tablename__ = "monthly_grades"

    month: Mapped[str] = mapped_column(String(7), primary_key=True)
    #: {symbol: its figures (services/economy.py) and its worth that day}, of every company ranked.
    companies: Mapped[dict] = mapped_column(JSON, nullable=False)
    #: {symbol: {day, grade}} of the stocks on the list that have filed since,
    #: and {warnings, warned} of those that were looked at again.
    filed: Mapped[dict] = mapped_column(JSON, nullable=False)
    #: The session after which they were last looked at.
    looked_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
