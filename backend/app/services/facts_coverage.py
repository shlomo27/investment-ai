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


def gaps(report: Dict[str, Any]) -> Dict[str, List[str]]:
    """Symbol → what it lacks, for comparing one scan with the next."""
    out: Dict[str, List[str]] = {s: ["filings"] for s in report["no_filings"] + report["unreadable"]}
    for name, symbols in report["missing"].items():
        for s in symbols:
            out.setdefault(s, []).append(name)
    return out


def newly_lost(before: Dict[str, List[str]], now: Dict[str, List[str]]) -> Dict[str, List[str]]:
    """Stocks that could be read last time and cannot now: filings gone, or
    three figures or more."""
    return {s: lost for s, lacks in now.items()
            if (lost := [x for x in lacks if x not in before.get(s, [])])
            and "filings" not in before.get(s, []) and ("filings" in lost or len(lost) >= 3)}


async def job_weekly_coverage() -> None:
    """Sunday — reread every stock's filings and tell the operator which ones
    stopped being readable since last week."""
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.services.notifications.telegram_service import get_telegram_service

    r = aioredis.from_url(settings.REDIS_URL)
    try:
        raw = await r.get(REDIS_RESULT)
        before = (json.loads(raw) if raw else {}).get("gaps")
        await run()
        raw, st = await r.get(REDIS_RESULT), json.loads(await r.get(REDIS_STATUS) or "{}")
        if st.get("state") == "failed":
            await get_telegram_service().send_admin_alert(
                f"⚠️ <b>בדיקת הדוחות השבועית נכשלה</b>\n{st.get('error', '')[:150]}")
            return
        lost = newly_lost(before, json.loads(raw)["gaps"]) if before is not None else {}
        if lost:
            await get_telegram_service().send_admin_alert(
                "📄 <b>מניות שהפסיקו לקבל נתונים מהדוחות</b>\n"
                + "\n".join(f"{s}: {', '.join(x)}" for s, x in sorted(lost.items())[:30])
                + "\n\nהן לא ינותחו עד שיתוקן. כדאי להעביר את ההודעה לתיקון.")
    finally:
        await r.aclose()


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


async def refresh_peers(basics: Dict[str, tuple]) -> None:
    """This week's group medians, from the filings just read and the latest
    prices. Kept under the previous month, which today's analyses read."""
    from app.services import peers
    from app.services.market_data.alpaca_service import get_alpaca_service
    bars = await get_alpaca_service().get_bars_multi(list(basics), days=7)
    rows = [(peers.group_of(sector, out.get("sic")), peers.measures(out, bars[s][-1]["close"] * shares, equity, None))
            for s, (sector, out, shares, equity) in basics.items() if bars.get(s)]
    if len(rows) >= 300:
        last = datetime.now(timezone.utc).date().replace(day=1) - timedelta(days=1)
        await peers.save({last.strftime("%Y-%m"): peers.medians(rows)})


async def run() -> None:
    import redis.asyncio as aioredis
    from sqlalchemy import select
    from app.agents.evidence import is_financial
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.db.models.asset import Asset
    from app.services.market_data import company_facts as cf

    r = aioredis.from_url(settings.REDIS_URL)
    try:
        async with AsyncSessionLocal() as db:
            rows = [(s, sec) for s, sec in (await db.execute(
                select(Asset.symbol, Asset.sector).where(Asset.in_universe == True).order_by(Asset.symbol))).all()  # noqa: E712
                if not s.endswith(".TA")]
        report, today = new_report(), datetime.now(timezone.utc).date()
        basics: Dict[str, tuple] = {}
        loop = asyncio.get_running_loop()
        streak = 0
        async with cf.client() as client:
            for i, (symbol, sector) in enumerate(rows):
                if i % 10 == 0:
                    await _status(r, state="running", done=i, total=len(rows))
                try:
                    facts = await cf.fetch(client, r, symbol)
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
                await loop.run_in_executor(None, add, report, symbol, facts, out, is_financial({"sector": sector, "company_facts": out}), today)
                if out:
                    shares = cf.share_counts(facts)
                    equity = cf._first(facts, ("StockholdersEquity",), date.fromisoformat(out["as_of"]))
                    if shares:
                        basics[symbol] = (sector, out, shares[max(shares)], equity)
                del facts
                await asyncio.sleep(0.15)  # the SEC allows ten requests a second
        await r.set(REDIS_RESULT, json.dumps({"text": as_text(report, len(rows)), "gaps": gaps(report),
                                              "finished_at": datetime.now(timezone.utc).isoformat()}), ex=90 * 86400)
        try:
            await refresh_peers(basics)
        except Exception as exc:
            logger.warning("[coverage] group medians not refreshed", error=str(exc))
        await _status(r, state="done")
    except Exception as exc:
        logger.error("[coverage] failed", error=str(exc))
        await _status(r, state="failed", error=str(exc)[:200])
    finally:
        await r.aclose()
