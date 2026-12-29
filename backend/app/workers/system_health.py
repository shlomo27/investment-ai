"""Free system checks and the admin's daily status message.

Every other admin alert in this system is raised by a paid analysis run (the
quarterly scan, the AI engine pings). While paid analyses are paused all of
them stay silent, so the admin channel goes quiet exactly when the free parts
of the product are the only parts running — the technical scan, the market
regime, alert delivery — and nothing watched those. A silent channel then
means either "all well" or "everything broken", with no way to tell.

This module makes no paid calls. It reads what the free jobs already record
(Redis heartbeats, the notification table) and:

* sends a short status message every morning, so silence is never the only
  signal;
* alerts the admin when a free part stops working, and again when it
  recovers (state transitions only, like the engine health check);
* warns before the analysis pause expires. The pause lifts itself after at
  most 30 days and paid analyses quietly start spending again; the admin
  should hear about that before it happens, not from the bill.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import structlog

logger = structlog.get_logger()

_STATE_PREFIX = "investment_ai:health:"
_DELIVERY_PREFIX = "investment_ai:delivery:"

#: The TA scan runs every 30 minutes; three hours without a pass is an outage,
#: not a slow run.
TA_STALE_HOURS = 3
#: The regime is read once per US trading day. Five days covers a weekend
#: plus a Monday holiday without a false alarm.
REGIME_STALE_DAYS = 5
#: Moves and posts on X are looked at every three minutes.
QUICK_STALE_MINUTES = 30
#: Delivery is judged over this window, and only once enough was attempted to
#: mean something.
DELIVERY_WINDOW_HOURS = 3
DELIVERY_MIN_ATTEMPTS = 3
DELIVERY_FAIL_RATIO = 0.5


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _redis():
    import redis.asyncio as aioredis
    from app.core.config import settings

    return aioredis.from_url(settings.REDIS_URL)


# ── Delivery counters ────────────────────────────────────────────────────────

async def record_delivery(channel: str, ok: bool) -> None:
    """Count one external send attempt. Best-effort: never raises, so a Redis
    hiccup cannot cost a user their alert."""
    try:
        r = _redis()
        try:
            key = f"{_DELIVERY_PREFIX}{_now():%Y%m%d%H}:{channel}:{'ok' if ok else 'fail'}"
            await r.incr(key)
            await r.expire(key, 49 * 3600)
        finally:
            await r.aclose()
    except Exception:
        pass


async def record_delivery_error(channel: str, error: str) -> None:
    """Keep the latest error per channel, so an alert can say WHY sending
    failed — the deploy log only covers the current deployment, and the
    failure is usually in an earlier one."""
    try:
        r = _redis()
        try:
            text = " ".join(str(error).split())[:240]
            await r.set(f"{_DELIVERY_PREFIX}last_error:{channel}",
                        f"{_now():%d/%m %H:%M} UTC · {text}", ex=3 * 86400)
        finally:
            await r.aclose()
    except Exception:
        pass


async def last_errors(r, channels) -> dict:
    out = {}
    for ch in channels:
        v = await r.get(f"{_DELIVERY_PREFIX}last_error:{ch}")
        if v:
            out[ch] = v.decode() if isinstance(v, bytes) else str(v)
    return out


async def delivery_counts(r, hours: int) -> dict:
    """{channel: {"ok": n, "fail": n}} over the last `hours` hours."""
    now = _now()
    channels = ("push", "telegram_personal", "sms", "email")
    keys, index = [], []
    for h in range(hours):
        stamp = f"{now - timedelta(hours=h):%Y%m%d%H}"
        for ch in channels:
            for res in ("ok", "fail"):
                keys.append(f"{_DELIVERY_PREFIX}{stamp}:{ch}:{res}")
                index.append((ch, res))
    out: dict = {}
    values = await r.mget(keys) if keys else []
    for (ch, res), v in zip(index, values):
        if v:
            out.setdefault(ch, {"ok": 0, "fail": 0})[res] += int(v)
    return out


# ── Readers ──────────────────────────────────────────────────────────────────

def _parse_ta_heartbeat(raw) -> dict | None:
    if not raw:
        return None
    text = raw.decode() if isinstance(raw, bytes) else str(raw)
    parts = text.split("|")
    hb = {"at": None}
    try:
        hb["at"] = datetime.fromisoformat(parts[0])
    except ValueError:
        return None
    for p in parts[1:]:
        if "=" in p:
            k, v = p.split("=", 1)
            hb[k] = v
    return hb


async def _ta_status(r) -> dict:
    hb = _parse_ta_heartbeat(await r.get("investment_ai:ta_scan:heartbeat"))
    if not hb or not hb["at"]:
        return {"ok": False, "reason": "no_pass", "hb": None}
    age_h = (_now() - hb["at"]).total_seconds() / 3600
    scanned = int(hb.get("scanned", 0) or 0)
    success = int(hb.get("success", 0) or 0)
    if hb.get("crashed"):
        return {"ok": False, "reason": "crashed", "hb": hb, "age_h": age_h}
    if age_h > TA_STALE_HOURS:
        return {"ok": False, "reason": "stale", "hb": hb, "age_h": age_h}
    if scanned >= 3 and success == 0:
        return {"ok": False, "reason": "no_prices", "hb": hb, "age_h": age_h}
    return {"ok": True, "hb": hb, "age_h": age_h}


async def _regime_status(r) -> dict:
    from app.services.market_regime import REDIS_KEY

    raw = await r.get(REDIS_KEY + ":latest") or await r.get(REDIS_KEY)
    if not raw:
        return {"ok": False, "reason": "no_reading"}
    try:
        reading = json.loads(raw)
        at = datetime.fromisoformat(reading.get("as_of"))
    except (ValueError, TypeError):
        return {"ok": False, "reason": "no_reading"}
    committed_raw = await r.get(REDIS_KEY)
    committed = {}
    try:
        committed = json.loads(committed_raw) if committed_raw else {}
    except ValueError:
        pass
    age_d = (_now() - at).total_seconds() / 86400
    return {"ok": age_d <= REGIME_STALE_DAYS, "reason": "stale", "at": at,
            "age_d": age_d, "regime": committed.get("regime") or reading.get("regime")}


async def _quick_status(r) -> dict:
    """The alerts of moves and of posts on X, which look every few minutes.
    Prices are judged only during the session: outside it a stock may not
    trade for an hour, and that says nothing."""
    raw = await r.get("investment_ai:quick:last")
    if not raw:
        return {"ok": None, "at": None}
    try:
        last = json.loads(raw)
        at = datetime.fromisoformat(last["at"])
    except (ValueError, KeyError, TypeError):
        return {"ok": None, "at": None}
    moves, age_m = last.get("moves") or {}, (_now() - at).total_seconds() / 60
    seen = {"at": at, "stocks": last.get("stocks") or 0}
    if age_m > QUICK_STALE_MINUTES:
        return {**seen, "ok": False, "reason": f"לא רצה בדיקה מאז {_fmt_il(at)}"}
    if moves.get("failed"):
        return {**seen, "ok": False, "reason": f"הבדיקה נכשלת: {moves['failed'][:120]}"}
    if moves.get("part") != "in" or not seen["stocks"]:
        return {**seen, "ok": None}
    return {**seen, "ok": bool(moves.get("priced")), "reason": "לא מתקבלים מחירים מ-Alpaca"}


def _delivery_status(counts: dict) -> dict:
    ok = sum(c["ok"] for c in counts.values())
    fail = sum(c["fail"] for c in counts.values())
    total = ok + fail
    # Too few sends to judge says nothing either way. Treating it as "fine"
    # made the check flap: quiet hours reported a recovery, the next alert
    # reported the same failure again.
    if total < DELIVERY_MIN_ATTEMPTS:
        return {"ok": None, "sent": ok, "failed": fail, "by_channel": counts}
    bad = fail / total >= DELIVERY_FAIL_RATIO
    return {"ok": not bad, "sent": ok, "failed": fail, "by_channel": counts}


# ── Watchdog ─────────────────────────────────────────────────────────────────

_TA_REASONS = {
    "no_pass": "לא נרשמה אף סריקה",
    "crashed": "הסריקה האחרונה קרסה",
    "stale": "לא רצה סריקה כבר {age} שעות",
    "no_prices": "הסריקה רצה אבל לא קיבלה מחירים לאף מניה — ספק נתוני השוק לא עונה",
}


async def _transition(r, name: str, ok: bool, down_text: str, up_text: str) -> None:
    """Alert only when a check changes state, like the engine health check."""
    from app.services.notifications.telegram_service import get_telegram_service

    if ok is None:
        return  # not enough evidence to change the recorded state
    key = f"{_STATE_PREFIX}{name}"
    prev_raw = await r.get(key)
    prev = prev_raw.decode() if prev_raw else None
    state = "up" if ok else "down"
    await r.set(key, state, ex=14 * 24 * 3600)
    if state == "down" and prev != "down":
        await get_telegram_service().send_admin_alert(down_text, dedup_hours=0)
        logger.warning(f"[health] {name} DOWN")
    elif state == "up" and prev == "down":
        await get_telegram_service().send_admin_alert(up_text, dedup_hours=0)
        logger.info(f"[health] {name} recovered")


def _fmt_il(dt: datetime) -> str:
    from zoneinfo import ZoneInfo

    return dt.astimezone(ZoneInfo("Asia/Jerusalem")).strftime("%d/%m %H:%M")


async def _check_pause(r) -> None:
    """Warn 3 days and 1 day before the pause lifts, and say when it has."""
    from app.services.notifications.telegram_service import get_telegram_service
    from app.workers.cost_guard import get_pause_status

    tg = get_telegram_service()
    st = await get_pause_status()
    key = f"{_STATE_PREFIX}pause"
    prev_raw = await r.get(key)
    prev = json.loads(prev_raw) if prev_raw else None

    if st.get("paused"):
        until = st.get("until") or ""
        left = st.get("seconds_left") or 0
        stage = "1d" if left <= 86400 else "3d" if left <= 3 * 86400 else None
        warned = (prev or {}).get("warned") if (prev or {}).get("until") == until else None
        if stage and stage != warned:
            try:
                when = _fmt_il(datetime.fromisoformat(until))
            except ValueError:
                when = until
            n = -(-left // 86400)  # whole days, rounded up
            days = ("תוך פחות מיום" if stage == "1d"
                    else "מחר" if n <= 1 else f"בעוד {n} ימים")
            await tg.send_admin_alert(
                f"⏰ <b>עצירת הניתוחים בתשלום מסתיימת {days}</b> ({when})\n\n"
                f"אחרי זה חוזרים לרוץ ההסבר על המניות במעקב וקריאת החדשות, עד התקרה החודשית.\n"
                f"להאריך: לוח ניהול ← עצירת ניתוחים בתשלום.",
                dedup_hours=0,
            )
            warned = stage
        await r.set(key, json.dumps({"paused": True, "until": until, "warned": warned}))
        return

    if prev and prev.get("paused"):
        await tg.send_admin_alert(
            "▶️ <b>עצירת הניתוחים בתשלום הסתיימה</b>\n\n"
            "ההסבר על המניות במעקב וקריאת החדשות חזרו לרוץ, עד התקרה החודשית. "
            "אם זה לא מה שרצית — לוח ניהול ← עצירת ניתוחים בתשלום.",
            dedup_hours=0,
        )
    await r.set(key, json.dumps({"paused": False}))


async def run_watchdog() -> dict:
    r = _redis()
    try:
        ta = await _ta_status(r)
        reason = _TA_REASONS.get(ta.get("reason"), "")
        reason = reason.format(age=int(ta.get("age_h") or 0))
        await _transition(
            r, "ta_scan", ta["ok"],
            f"🔴 <b>הסריקה הטכנית לא עובדת</b>\n\n{reason}.\n\n"
            f"משתמשים לא יקבלו התראות על שינויי סיגנל עד שזה יסתדר. "
            f"בדוק את הלוגים ב-Railway (חיפוש: <code>[ta_scan]</code>).",
            "🟢 <b>הסריקה הטכנית חזרה לעבוד</b>",
        )

        regime = await _regime_status(r)
        await _transition(
            r, "regime", regime["ok"],
            "🔴 <b>מצב השוק לא התעדכן</b>\n\n"
            + (f"הקריאה האחרונה מ-{_fmt_il(regime['at'])}, לפני {int(regime['age_d'])} ימים."
               if regime.get("at") else "אין קריאה שמורה בכלל.")
            + "\n\nבדוק את הלוגים ב-Railway (חיפוש: <code>[regime]</code>) — כנראה FRED או ספק המחירים לא עונה.",
            "🟢 <b>מצב השוק מתעדכן שוב</b>",
        )

        quick = await _quick_status(r)
        import html as _html
        await _transition(
            r, "quick", quick["ok"],
            f"🔴 <b>ההתראות המהירות לא עובדות</b>\n\n{_html.escape(quick.get('reason') or '', quote=False)}.\n\n"
            f"משתמשים לא יקבלו התראה על תנועה חריגה עד שזה יסתדר. "
            f"בדוק את הלוגים ב-Railway (חיפוש: <code>[quick]</code>).",
            "🟢 <b>ההתראות המהירות חזרו לעבוד</b>",
        )

        delivery = _delivery_status(await delivery_counts(r, DELIVERY_WINDOW_HOURS))
        failing = [ch for ch, c in delivery["by_channel"].items() if c["fail"]]
        errors = await last_errors(r, failing)
        await _transition(
            r, "delivery", delivery["ok"],
            f"🔴 <b>שליחת התראות למשתמשים נכשלת</b>\n\n"
            f"ב-{DELIVERY_WINDOW_HOURS} השעות האחרונות: {delivery['failed']} נכשלו, "
            f"{delivery['sent']} הצליחו.\n"
            + _channel_lines(delivery["by_channel"])
            + _error_lines(errors),
            "🟢 <b>שליחת ההתראות חזרה לעבוד</b>",
        )

        await _check_pause(r)
        return {"ta": ta["ok"], "regime": regime["ok"], "quick": quick["ok"], "delivery": delivery["ok"]}
    finally:
        await r.aclose()


_CHANNEL_NAMES = {"push": "התראות לטלפון", "telegram_personal": "טלגרם אישי",
                  "sms": "SMS", "email": "אימייל"}


def _error_lines(errors: dict) -> str:
    import html as _html

    if not errors:
        return ""
    return "\n\n<b>השגיאה האחרונה:</b>\n" + "\n".join(
        f"• {_CHANNEL_NAMES.get(ch, ch)}: <code>{_html.escape(e, quote=False)}</code>"
        for ch, e in errors.items())


def _channel_lines(by_channel: dict) -> str:
    lines = []
    for ch, c in by_channel.items():
        name = _CHANNEL_NAMES.get(ch, ch)
        lines.append(f"• {name}: {c['ok']} נשלחו" + (f", {c['fail']} נכשלו" if c["fail"] else ""))
    return "\n".join(lines)


# ── Daily status ─────────────────────────────────────────────────────────────

_REGIME_NAMES = {"HEALTHY": "🟢 שוק בריא", "CORRECTION": "🟡 תיקון", "STRESS": "🔴 לחץ"}


async def _user_numbers() -> dict:
    from sqlalchemy import func, select

    from app.core.database import AsyncSessionLocal
    from app.db.models.notification import Notification
    from app.db.models.user import User

    since = _now() - timedelta(days=1)
    async with AsyncSessionLocal() as db:
        users = (await db.execute(
            select(User).where(User.is_admin == False,  # noqa: E712
                               ~User.email.like("%@demo.investment-ai.app"))
        )).scalars().all()
        alerts = (await db.execute(
            select(func.count(Notification.id)).where(Notification.sent_at >= since)
        )).scalar() or 0

    def _utc(d):
        return None if d is None else (d if d.tzinfo else d.replace(tzinfo=timezone.utc))

    def _active(u):
        return max([x for x in (_utc(u.last_seen_at), _utc(u.last_login_at)) if x], default=None)

    return {
        "total": len(users),
        "new": sum(1 for u in users if _utc(u.created_at) and _utc(u.created_at) >= since),
        "active": sum(1 for u in users if _active(u) and _active(u) >= since),
        "pro": sum(1 for u in users if u.is_pro),
        "alerts": int(alerts),
    }


async def build_daily_status() -> str:
    from app.workers.cost_guard import get_pause_status

    r = _redis()
    try:
        ta = await _ta_status(r)
        regime = await _regime_status(r)
        quick = await _quick_status(r)
        delivery = _delivery_status(await delivery_counts(r, 24))
    finally:
        await r.aclose()
    pause = await get_pause_status()
    try:
        users = await _user_numbers()
    except Exception as exc:
        logger.warning(f"[health] user numbers failed: {exc}")
        users = None

    problems = [n for n, ok in (("הסריקה הטכנית", ta["ok"]), ("מצב השוק", regime["ok"]),
                                ("ההתראות המהירות", quick["ok"]), ("שליחת התראות", delivery["ok"])) if ok is False]
    head = ("✅ <b>המערכת תקינה</b>" if not problems
            else "⚠️ <b>יש בעיה ב: " + ", ".join(problems) + "</b>")
    lines = [f"☀️ <b>דוח בוקר</b>\n{head}", ""]

    if pause.get("paused"):
        try:
            until = _fmt_il(datetime.fromisoformat(pause["until"]))
        except (KeyError, TypeError, ValueError):
            until = "?"
        days = int((pause.get("seconds_left") or 0) / 86400)
        lines.append(f"⏸️ ניתוחים בתשלום: <b>עצורים</b> עד {until} (עוד {days} ימים)")
    else:
        lines.append("▶️ ניתוחים בתשלום: <b>פעילים</b>")

    hb = ta.get("hb") or {}
    if hb.get("at"):
        lines.append(
            f"📊 סריקה טכנית: {_fmt_il(hb['at'])} · {hb.get('success', 0)} מניות"
            + (f" · {hb.get('errors')} שגיאות" if str(hb.get("errors", "0")) != "0" else "")
            + (f" · התראות: {hb.get('alerted')}" if str(hb.get("alerted", "0")) != "0" else "")
        )
    else:
        lines.append("📊 סריקה טכנית: לא נרשמה סריקה")

    if regime.get("at"):
        lines.append(f"🌡️ מצב השוק: {_REGIME_NAMES.get(regime.get('regime'), regime.get('regime') or '?')}"
                     f" · עודכן {_fmt_il(regime['at'])}")
    else:
        lines.append("🌡️ מצב השוק: אין קריאה")

    if quick["at"]:
        lines.append(f"⚡ התראות מהירות: {_fmt_il(quick['at'])} · {quick['stocks']} מניות")

    r = _redis()
    try:
        for back in range(0, 6):
            d = (_now() - timedelta(days=back)).strftime("%Y-%m-%d")
            v = await r.get(f"investment_ai:morning_brief:sent:{d}")
            if v:
                lines.append(f"☀️ עדכון בוקר למשתמשים (מסחר {d[8:]}/{d[5:7]}): נשלח ל-{int(v)}")
                break
    except Exception:
        pass
    finally:
        await r.aclose()

    sent, failed = delivery["sent"], delivery["failed"]
    lines.append(f"📨 נשלחו ב-24 שעות: {sent}" + (f" · נכשלו {failed}" if failed else ""))
    if failed:
        lines.append(_channel_lines(delivery["by_channel"]))
        r = _redis()
        try:
            lines.append(_error_lines(await last_errors(
                r, [ch for ch, c in delivery["by_channel"].items() if c["fail"]])).strip())
        finally:
            await r.aclose()

    if users:
        lines += ["",
                  f"👥 משתמשים: {users['total']} · חדשים היום: {users['new']} · "
                  f"פעילים היום: {users['active']}",
                  f"⭐ מנויים: {users['pro']} · התראות באפליקציה ב-24 שעות: {users['alerts']}"]
    return "\n".join(lines)


async def job_system_watchdog():
    try:
        await run_watchdog()
    except Exception as exc:
        logger.error(f"[health] watchdog failed: {exc}")


async def job_daily_status():
    from app.services.notifications.telegram_service import get_telegram_service

    try:
        text = await build_daily_status()
        await get_telegram_service().send_admin_alert(text, dedup_hours=0)
    except Exception as exc:
        logger.error(f"[health] daily status failed: {exc}")
