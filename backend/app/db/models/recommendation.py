import enum
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import String, Float, Integer, ForeignKey, DateTime, Enum as SAEnum, Text, JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.core.database import Base


class RecommendationType(str, enum.Enum):
    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"
    STRONG_BUY = "STRONG_BUY"
    STRONG_SELL = "STRONG_SELL"


class RecommendationStatus(str, enum.Enum):
    PENDING_SENIOR_REVIEW = "PENDING_SENIOR_REVIEW"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    PRESENTED_TO_USER = "PRESENTED_TO_USER"
    ACTIONED = "ACTIONED"
    DISMISSED = "DISMISSED"


class Recommendation(Base):
    __tablename__ = "recommendations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    asset_id: Mapped[int] = mapped_column(Integer, ForeignKey("assets.id", ondelete="CASCADE"), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    recommendation_type: Mapped[RecommendationType] = mapped_column(SAEnum(RecommendationType), nullable=False)
    status: Mapped[RecommendationStatus] = mapped_column(
        SAEnum(RecommendationStatus), nullable=False, default=RecommendationStatus.PENDING_SENIOR_REVIEW
    )
    confidence_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)  # 0-100
    target_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    stop_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    current_price_at_recommendation: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Raw data from הפקיד (Data Fetcher Agent)
    data_fetcher_raw: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # Fundamental Analysis
    fundamental_analysis: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    fundamental_notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Sentiment Data
    sentiment_data: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # Senior Committee Review
    senior_review_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    senior_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    senior_approved_by: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # What triggered this scan
    trigger_type: Mapped[str | None] = mapped_column(String(50), nullable=True, default="SCHEDULED")
    trigger_details: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Technical Analysis (optional, on-demand)
    technical_analysis: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    technical_notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Risk metrics
    risk_factors: Mapped[list | None] = mapped_column(JSON, nullable=True)
    expected_return_pct: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Outcome tracking (filled by PerformanceService)
    outcome_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    outcome_return_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    outcome_vs_market_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    outcome_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    outcome_tracked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    outcome_result: Mapped[str | None] = mapped_column(String(20), nullable=True)  # WIN / LOSS / NEUTRAL / PENDING
    # The same call at the close of day 30, whenever outcome_* was taken. The
    # published record is built on these (performance_service.scored_calls).
    # Return is the stock's own move; market is the S&P 500 over the same days.
    day30_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    day30_return_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    day30_market_pct: Mapped[float | None] = mapped_column(Float, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    presented_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    actioned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Relationships
    asset = relationship("Asset", back_populates="recommendations")
    notifications = relationship("Notification", back_populates="recommendation")
    orders = relationship("Order", back_populates="recommendation")

    def __repr__(self) -> str:
        return f"<Recommendation(id={self.id}, symbol={self.symbol}, type={self.recommendation_type}, status={self.status})>"


#: A recommendation older than this is shown as an archive: no target, no
#: stop, no buy badge, and no entry-point alerts. While paid analyses are
#: paused nothing replaces them, so the feed kept July's targets and stops
#: five months and a round of earnings later. Once analyses run again the
#: usual expiry retires them and fresh ones take their place.
ARCHIVE_AFTER_DAYS = 60


def archive_cutoff():
    from datetime import timedelta
    return datetime.now(timezone.utc) - timedelta(days=ARCHIVE_AFTER_DAYS)


def is_archived(rec) -> bool:
    when = getattr(rec, "approved_at", None) or getattr(rec, "created_at", None)
    if when is None:
        return False
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when < archive_cutoff()

