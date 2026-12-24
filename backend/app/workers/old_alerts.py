"""Rewrite alerts sent before 24 December 2026, once.

They told people to buy or sell ("sell now", "the entry point is here") and
still stand in the inbox in those words, days after the reading changed. What
happened stays; the instruction goes. The first text is kept beside the new
one in internal_detail["original_title"].
"""
from __future__ import annotations

import re
from typing import Optional

import structlog

logger = structlog.get_logger(__name__)

FLAG = "investment_ai:maintenance:neutral_old_alerts:v1"
#: Hebrew titles that speak in instructions.
OLD_WORDS = re.compile(r"קנה|קנייה|לקנות|מכור|מכירה|למכור|המלצ|נקודת כניסה|מומנטום")
#: What the morning brief wrote beside each stock, in its ten languages.
BRIEF_WORDS = ("קנייה", "Buy", "Kaufen", "Comprar", "Achat", "شراء", "Acquista", "매수", "買い",
               "מכירה", "Sell", "Verkaufen", "Vender", "Vente", "بيع", "Vendi", "매도", "売り")


def _side(signal: Optional[str]) -> str:
    s = signal or ""
    return "חיובי" if "BUY" in s else "שלילי" if "SELL" in s else "ניטרלי"


def _money(v) -> str:
    try:
        return f"${float(v):,.2f}"
    except (TypeError, ValueError):
        return ""


def neutral_title(title: str, d: dict) -> Optional[str]:
    """The alert as a statement of what happened, or None to leave it."""
    trigger, symbol = d.get("trigger") or "", d.get("symbol") or ""
    if trigger == "MORNING_BRIEF":
        out = title
        for w in BRIEF_WORDS:
            out = re.sub(rf" · {w}$", "", out, flags=re.M)
        return out if out != title else None
    if not symbol or not OLD_WORDS.search(title or ""):
        return None
    price = _money(d.get("current_price"))
    then = f" | מחיר אז: {price}" if price else ""
    if trigger in ("TA_SCAN", "FOLLOW_ENTRY_CHECK"):
        was = f" (היה: {_side(d['previous_signal'])})" if d.get("previous_signal") else ""
        return f"📊 {symbol}: המצב הטכני היה {_side(d.get('signal'))}{was}{then}"
    if d.get("type") == "NEWS_PLUS_TA":
        kind = {"BUY": "חדשות חיוביות", "SELL": "חדשות שליליות"}.get(d.get("news_action"), "חדשות על המניה")
        sources = ", ".join((d.get("sources") or [])[:3])
        return f"📰 {symbol}: {kind}" + (f" | {sources}" if sources else "")
    if trigger == "REC_REMOVED":
        state = {"SELL": "הניתוח הפך לשלילי", "STRONG_SELL": "הניתוח הפך לשלילי",
                 "REJECTED": "הניתוח החיובי בוטל", "REJECT": "הניתוח החיובי בוטל",
                 "EXPIRED": "הניתוח הוסר, כי לא עודכן בזמן"}.get(d.get("new_state"), "הניתוח ירד לניטרלי")
        return f"🔻 {symbol}: {state}"
    if trigger in ("REC_STOP", "REC_TARGET"):
        stop = trigger == "REC_STOP"
        level = _money(d.get("stop_loss" if stop else "target_price"))
        return (f"{'🛑' if stop else '🎯'} {symbol}: {'נסגרה מעבר לסטופ' if stop else 'הגיעה ליעד'} {level}"
                + (f" — מחיר סגירה {price}" if price else ""))
    if d.get("recommendation_type"):
        entry, target = _money(d.get("entry_price")), _money(d.get("target_price"))
        return (f"🔎 {symbol}: ניתוח {_side(d['recommendation_type'])}"
                + (f" | מחיר אז: {entry}" if entry else "") + (f" | יעד {target}" if target else ""))
    return None


async def neutralise_old_alerts() -> int:
    import redis.asyncio as aioredis
    from sqlalchemy import select
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.db.models.notification import Notification

    r = aioredis.from_url(settings.REDIS_URL)
    changed = last = 0
    try:
        if await r.get(FLAG):
            return 0
        while True:
            async with AsyncSessionLocal() as db:
                rows = (await db.execute(select(Notification).where(Notification.id > last)
                                         .order_by(Notification.id).limit(500))).scalars().all()
                if not rows:
                    break
                last = rows[-1].id
                for n in rows:
                    d = n.internal_detail if isinstance(n.internal_detail, dict) else None
                    new = neutral_title(n.title or "", d) if d else None
                    if not new or new == n.title:
                        continue
                    n.internal_detail = {**{k: v for k, v in d.items() if k not in ("guidance", "guidance_for_me")},
                                         "original_title": n.title}
                    n.title = new
                    changed += 1
                await db.commit()
        await r.set(FLAG, str(changed))
        logger.info("[old alerts] rewritten", count=changed)
    finally:
        await r.aclose()
    return changed
