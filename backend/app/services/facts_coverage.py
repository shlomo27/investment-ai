"""How many of our stocks the SEC filings actually cover, and what is missing.

Free, admin only, in the background. Before a stock costs an analysis we want
to know its statements can be read. Where a figure is missing the report lists
the tags those companies do file, which is what fixing the gap takes.
"""
from __future__ import annotations

import asyncio
import json
import re
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List

import structlog

logger = structlog.get_logger(__name__)

REDIS_RESULT = "investment_ai:facts_coverage:result"
REDIS_STATUS = "investment_ai:facts_coverage:status"

#: figure → (present?, applies to banks and property too?, tags worth seeing when it is not)
CHECKS = {
    "8 quarters of revenue": (lambda f: len(f["quarters"]) >= 8, True, r"Revenue|SalesRevenue"),
    "revenue growth": (lambda f: f["quarters"][-1]["revenue_yoy_pct"] is not None, True, r"Revenue|SalesRevenue"),
    "net income": (lambda f: f["net_income_ttm"] is not None, True, r"^(NetIncome|ProfitLoss|IncomeLoss)"),
    "operating cash flow": (lambda f: f["operating_cash_ttm"] is not None, True, r"OperatingActivities"),
    "three years of free cash flow": (lambda f: len(f["fcf_years"]) >= 3, False, r"PaymentsToAcquire|PaymentsForCapital"),
    "net debt": (lambda f: f["net_debt"] is not None, False, r"^(LongTermDebt|Debt|NotesPayable|SeniorNotes|Cash)"),
    "short-term investments": (lambda f: f["short_term_investments"] is not None, False,
                               r"(Securities|Investments).*Current$|ShortTermInvest"),
    "EBITDA": (lambda f: f["ebitda_ttm"] is not None, False, r"^(OperatingIncome|IncomeTaxExpense|Interest|Depreciation)"),
    "dividends": (lambda f: f["dividends_ttm"] is not None, False, r"Dividends"),
    "change in share count": (lambda f: f["share_count_change_pct"] is not None, True, r"WeightedAverage.*Shares"),
}


def current_tags(facts: dict, pattern: str, since: str) -> List[str]:
    """Tags matching a pattern with a value dated since a given day."""
    return [tag for tag, node in (facts.get("us-gaap") or {}).items()
            if re.search(pattern, tag) and any((r.get("end") or "") >= since
                                               for rows in (node.get("units") or {}).values() for r in rows)]


def add(report: Dict[str, Any], symbol: str, facts: dict, out: Any, financial: bool, today: date) -> None:
    if out is None:
        report["unreadable"].append(symbol)
        since = (today - timedelta(days=200)).isoformat()
        report["tags"].setdefault("unreadable", Counter()).update(current_tags(facts, r"Revenue|SalesRevenue", since))
        return
    for name, (present, everyone, pattern) in CHECKS.items():
        if financial and not everyone:
            continue
        report["asked"][name] += 1
        if present(out):
            report["found"][name] += 1
        else:
            report["missing"].setdefault(name, []).append(symbol)
            report["tags"].setdefault(name, Counter()).update(current_tags(facts, pattern, out["as_of"]))


def new_report() -> Dict[str, Any]:
    return {"asked": Counter(), "found": Counter(), "missing": {}, "tags": {}, "unreadable": [], "no_filings": [], "failed": []}


def as_text(report: Dict[str, Any], total: int) -> str:
    def names(x: List[str]) -> str:
        return ", ".join(x[:40]) + (f" +{len(x) - 40}" if len(x) > 40 else "")
    lines = [f"Stocks: {total}. No SEC filings: {len(report['no_filings'])}. No current revenue: "
             f"{len(report['unreadable'])}. Failed: {len(report['failed'])}"]
    for key in ("no_filings", "unreadable", "failed"):
        if report[key]:
            lines.append(f"  {key}: {names(report[key])}")
    if report["tags"].get("unreadable"):
        lines.append("  tags there: " + ", ".join(f"{t} {n}" for t, n in report["tags"]["unreadable"].most_common(8)))
    for name in CHECKS:
        asked, found = report["asked"][name], report["found"][name]
        lines.append(f"{name}: {found}/{asked}")
        if report["missing"].get(name):
            lines.append(f"  missing: {names(report['missing'][name])}")
            lines.append("  tags there: " + ", ".join(f"{t} {n}" for t, n in report["tags"][name].most_common(10)))
    return "\n".join(lines)


async def _status(r, **f) -> None:
    await r.set(REDIS_STATUS, json.dumps({**f, "at": datetime.now(timezone.utc).isoformat()}), ex=7 * 86400)


async def run() -> None:
    import httpx
    import redis.asyncio as aioredis
    from sqlalchemy import select
    from app.agents.evidence import is_financial
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.db.models.asset import Asset
    from app.services.market_data import company_facts as cf
    from app.services.market_data.sec_service import EDGAR_HEADERS

    r = aioredis.from_url(settings.REDIS_URL)
    try:
        async with AsyncSessionLocal() as db:
            rows = [(s, sec) for s, sec in (await db.execute(
                select(Asset.symbol, Asset.sector).where(Asset.in_universe == True).order_by(Asset.symbol))).all()  # noqa: E712
                if not s.endswith(".TA")]
        report, today = new_report(), datetime.now(timezone.utc).date()
        loop = asyncio.get_running_loop()
        streak = 0
        async with httpx.AsyncClient(timeout=40, headers=EDGAR_HEADERS, follow_redirects=True) as client:
            for i, (symbol, sector) in enumerate(rows):
                if i % 10 == 0:
                    await _status(r, state="running", done=i, total=len(rows))
                try:
                    cik = await cf._cik(client, symbol)
                    facts = await cf._download(client, cik) if cik else {}
                    streak = 0
                except Exception as exc:
                    report["failed"].append(symbol)
                    streak += 1
                    if streak >= 10:
                        raise RuntimeError(f"the SEC is not answering: {exc}")
                    await asyncio.sleep(2)
                    continue
                if not facts:
                    report["no_filings"].append(symbol)
                    continue
                out = await loop.run_in_executor(None, cf.summarise, facts)
                await loop.run_in_executor(None, add, report, symbol, facts, out, is_financial({"sector": sector}), today)
                del facts
                await asyncio.sleep(0.15)  # the SEC allows ten requests a second
        await r.set(REDIS_RESULT, json.dumps({"text": as_text(report, len(rows)),
                                              "finished_at": datetime.now(timezone.utc).isoformat()}), ex=90 * 86400)
        await _status(r, state="done")
    except Exception as exc:
        logger.error("[coverage] failed", error=str(exc))
        await _status(r, state="failed", error=str(exc)[:200])
    finally:
        await r.aclose()
