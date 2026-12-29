"""The morning brief: what Wall Street did in its last session, how the stocks
the user follows or holds moved, and what happened on their charts.

Sent once per US session, at 08:00 in the reader's part of the world, Tuesday
to Saturday (the mornings after Monday–Friday sessions). A Monday holiday
produces no Tuesday brief: the newest session is then Friday's, which was
already reported on Saturday.

No paid calls. Prices are one batched Alpaca request for the index ETFs and
every followed stock; the signal and stop levels are what the free technical
scan and the stored recommendations already hold. The text is composed from
fixed templates in each supported language, not machine-translated, so it
costs nothing per user and reads the same every day.

There is no stored time zone per user, so the language stands in for it:
Hebrew readers get it at 08:00 in Israel, German at 08:00 in Berlin, and so
on. English goes to New York, where 08:00 is before the open.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo

import structlog

logger = structlog.get_logger()

SEND_HOUR = 8
INDEXES = [("SPY", "S&P 500"), ("QQQ", "Nasdaq 100"), ("DIA", "Dow")]
MAX_STOCKS = 8
NEAR_STOP_PCT = 3.0

ZONES: Dict[str, str] = {
    "he": "Asia/Jerusalem",
    "ar": "Asia/Jerusalem",
    "en": "America/New_York",
    "de": "Europe/Berlin",
    "fr": "Europe/Paris",
    "it": "Europe/Rome",
    "es": "Europe/Madrid",
    "pt-BR": "America/Sao_Paulo",
    "ko": "Asia/Seoul",
    "ja": "Asia/Tokyo",
}

T: Dict[str, Dict[str, str]] = {
    "en": {
        "head": "☀️ Wall Street, {date}",
        "regime": "Market condition: {label}",
        "HEALTHY": "🟢 healthy", "CORRECTION": "🟡 correction", "STRESS": "🔴 stress",
        "yours": "Your stocks:",
        "BUY": "technically positive", "WAIT": "neutral", "SELL": "technically negative",
        "was": "(was: {prev})",
        "near": "⚠️ {sym}: {pct}% above its stop",
        "below": "⚠️ {sym}: below its stop",
        "more": "+{n} more in the app",
        "none": "Follow stocks in the app to see them here every morning.",
        "push": "☀️ Your morning market update is ready",
    },
    "he": {
        "head": "☀️ וול סטריט, {date}",
        "regime": "מצב השוק: {label}",
        "HEALTHY": "🟢 בריא", "CORRECTION": "🟡 תיקון", "STRESS": "🔴 לחץ",
        "yours": "המניות שלך:",
        "BUY": "טכני חיובי", "WAIT": "ניטרלי", "SELL": "טכני שלילי",
        "was": "(היה: {prev})",
        "near": "⚠️ {sym}: {pct}% מעל הסטופ",
        "below": "⚠️ {sym}: מתחת לסטופ",
        "more": "ועוד {n} באפליקציה",
        "none": "עקוב אחרי מניות באפליקציה כדי לראות אותן כאן בכל בוקר.",
        "push": "☀️ עדכון הבוקר על השוק מוכן",
    },
    "de": {
        "head": "☀️ Wall Street, {date}",
        "regime": "Marktlage: {label}",
        "HEALTHY": "🟢 gesund", "CORRECTION": "🟡 Korrektur", "STRESS": "🔴 Stress",
        "yours": "Ihre Aktien:",
        "BUY": "technisch positiv", "WAIT": "neutral", "SELL": "technisch negativ",
        "was": "(vorher: {prev})",
        "near": "⚠️ {sym}: {pct}% über dem Stop",
        "below": "⚠️ {sym}: unter dem Stop",
        "more": "+{n} weitere in der App",
        "none": "Folgen Sie Aktien in der App, um sie hier jeden Morgen zu sehen.",
        "push": "☀️ Ihr Markt-Update für heute Morgen ist da",
    },
    "es": {
        "head": "☀️ Wall Street, {date}",
        "regime": "Estado del mercado: {label}",
        "HEALTHY": "🟢 sano", "CORRECTION": "🟡 corrección", "STRESS": "🔴 tensión",
        "yours": "Tus acciones:",
        "BUY": "técnico positivo", "WAIT": "neutral", "SELL": "técnico negativo",
        "was": "(antes: {prev})",
        "near": "⚠️ {sym}: {pct}% por encima del stop",
        "below": "⚠️ {sym}: por debajo del stop",
        "more": "+{n} más en la app",
        "none": "Sigue acciones en la app para verlas aquí cada mañana.",
        "push": "☀️ Tu resumen matinal del mercado está listo",
    },
    "pt-BR": {
        "head": "☀️ Wall Street, {date}",
        "regime": "Condição do mercado: {label}",
        "HEALTHY": "🟢 saudável", "CORRECTION": "🟡 correção", "STRESS": "🔴 estresse",
        "yours": "Suas ações:",
        "BUY": "técnico positivo", "WAIT": "neutro", "SELL": "técnico negativo",
        "was": "(antes: {prev})",
        "near": "⚠️ {sym}: {pct}% acima do stop",
        "below": "⚠️ {sym}: abaixo do stop",
        "more": "+{n} no app",
        "none": "Siga ações no app para vê-las aqui todas as manhãs.",
        "push": "☀️ Seu resumo matinal do mercado está pronto",
    },
    "fr": {
        "head": "☀️ Wall Street, {date}",
        "regime": "État du marché : {label}",
        "HEALTHY": "🟢 sain", "CORRECTION": "🟡 correction", "STRESS": "🔴 tension",
        "yours": "Vos actions :",
        "BUY": "technique positive", "WAIT": "neutre", "SELL": "technique négative",
        "was": "(avant : {prev})",
        "near": "⚠️ {sym} : {pct}% au-dessus du stop",
        "below": "⚠️ {sym} : sous le stop",
        "more": "+{n} autres dans l'app",
        "none": "Suivez des actions dans l'app pour les voir ici chaque matin.",
        "push": "☀️ Votre point marché du matin est prêt",
    },
    "ar": {
        "head": "☀️ وول ستريت، {date}",
        "regime": "حالة السوق: {label}",
        "HEALTHY": "🟢 سليم", "CORRECTION": "🟡 تصحيح", "STRESS": "🔴 ضغط",
        "yours": "أسهمك:",
        "BUY": "إيجابي فنيًا", "WAIT": "محايد", "SELL": "سلبي فنيًا",
        "was": "(سابقًا: {prev})",
        "near": "⚠️ {sym}: أعلى من وقف الخسارة بـ {pct}%",
        "below": "⚠️ {sym}: أدنى من وقف الخسارة",
        "more": "و{n} أخرى في التطبيق",
        "none": "تابع الأسهم في التطبيق لتراها هنا كل صباح.",
        "push": "☀️ ملخص السوق الصباحي جاهز",
    },
    "it": {
        "head": "☀️ Wall Street, {date}",
        "regime": "Stato del mercato: {label}",
        "HEALTHY": "🟢 sano", "CORRECTION": "🟡 correzione", "STRESS": "🔴 tensione",
        "yours": "I tuoi titoli:",
        "BUY": "tecnica positiva", "WAIT": "neutro", "SELL": "tecnica negativa",
        "was": "(prima: {prev})",
        "near": "⚠️ {sym}: {pct}% sopra lo stop",
        "below": "⚠️ {sym}: sotto lo stop",
        "more": "+{n} altri nell'app",
        "none": "Segui dei titoli nell'app per vederli qui ogni mattina.",
        "push": "☀️ Il tuo aggiornamento di mercato del mattino è pronto",
    },
    "ko": {
        "head": "☀️ 월스트리트, {date}",
        "regime": "시장 상황: {label}",
        "HEALTHY": "🟢 양호", "CORRECTION": "🟡 조정", "STRESS": "🔴 위기",
        "yours": "내 종목:",
        "BUY": "기술적 긍정", "WAIT": "중립", "SELL": "기술적 부정",
        "was": "(이전: {prev})",
        "near": "⚠️ {sym}: 손절가보다 {pct}% 위",
        "below": "⚠️ {sym}: 손절가 아래",
        "more": "앱에서 {n}개 더 보기",
        "none": "앱에서 종목을 팔로우하면 매일 아침 여기에서 볼 수 있습니다.",
        "push": "☀️ 오늘 아침 시장 요약이 준비되었습니다",
    },
    "ja": {
        "head": "☀️ ウォール街、{date}",
        "regime": "市場の状況: {label}",
        "HEALTHY": "🟢 良好", "CORRECTION": "🟡 調整", "STRESS": "🔴 警戒",
        "yours": "あなたの銘柄:",
        "BUY": "テクニカルはプラス", "WAIT": "中立", "SELL": "テクニカルはマイナス",
        "was": "（前回: {prev}）",
        "near": "⚠️ {sym}: 損切りラインまで {pct}%",
        "below": "⚠️ {sym}: 損切りラインを下回っています",
        "more": "ほか{n}銘柄はアプリで",
        "none": "アプリで銘柄をフォローすると、毎朝ここに表示されます。",
        "push": "☀️ 今朝のマーケット概況が届きました",
    },
}


#: What a stock did on its chart that day (services/situation.py). It takes the
#: place of the technical signal for everyone who has the stocks of the month.
EVENTS: Dict[str, Dict[str, str]] = {
    "en": {"breaks_support": "fell below its support ({p})", "back_above_support": "back above its support ({p})",
           "touches_support": "touched its support ({p})", "breaks_resistance": "rose above its resistance ({p})",
           "back_below_resistance": "back below its resistance ({p})", "touches_resistance": "touched its resistance ({p})",
           "enters_bull": "entered the bull zone", "enters_bear": "entered the bear zone"},
    "he": {"breaks_support": "ירדה מתחת לתמיכה ({p})", "back_above_support": "חזרה מעל התמיכה ({p})",
           "touches_support": "נגעה בתמיכה ({p})", "breaks_resistance": "עלתה מעל ההתנגדות ({p})",
           "back_below_resistance": "חזרה מתחת להתנגדות ({p})", "touches_resistance": "נגעה בהתנגדות ({p})",
           "enters_bull": "נכנסה לאזור שורי", "enters_bear": "נכנסה לאזור דובי"},
    "de": {"breaks_support": "unter die Unterstützung gefallen ({p})", "back_above_support": "wieder über der Unterstützung ({p})",
           "touches_support": "hat die Unterstützung berührt ({p})", "breaks_resistance": "über den Widerstand gestiegen ({p})",
           "back_below_resistance": "wieder unter dem Widerstand ({p})", "touches_resistance": "hat den Widerstand berührt ({p})",
           "enters_bull": "in die Bullenzone eingetreten", "enters_bear": "in die Bärenzone eingetreten"},
    "es": {"breaks_support": "cayó por debajo del soporte ({p})", "back_above_support": "de nuevo sobre el soporte ({p})",
           "touches_support": "tocó el soporte ({p})", "breaks_resistance": "superó la resistencia ({p})",
           "back_below_resistance": "de nuevo bajo la resistencia ({p})", "touches_resistance": "tocó la resistencia ({p})",
           "enters_bull": "entró en zona alcista", "enters_bear": "entró en zona bajista"},
    "pt-BR": {"breaks_support": "caiu abaixo do suporte ({p})", "back_above_support": "de volta acima do suporte ({p})",
              "touches_support": "tocou o suporte ({p})", "breaks_resistance": "superou a resistência ({p})",
              "back_below_resistance": "de volta abaixo da resistência ({p})", "touches_resistance": "tocou a resistência ({p})",
              "enters_bull": "entrou na zona de alta", "enters_bear": "entrou na zona de baixa"},
    "fr": {"breaks_support": "passée sous son support ({p})", "back_above_support": "repassée au-dessus du support ({p})",
           "touches_support": "a touché son support ({p})", "breaks_resistance": "passée au-dessus de sa résistance ({p})",
           "back_below_resistance": "repassée sous la résistance ({p})", "touches_resistance": "a touché sa résistance ({p})",
           "enters_bull": "entrée en zone haussière", "enters_bear": "entrée en zone baissière"},
    "ar": {"breaks_support": "هبط دون الدعم ({p})", "back_above_support": "عاد فوق الدعم ({p})",
           "touches_support": "لامس الدعم ({p})", "breaks_resistance": "تجاوز المقاومة ({p})",
           "back_below_resistance": "عاد دون المقاومة ({p})", "touches_resistance": "لامس المقاومة ({p})",
           "enters_bull": "دخل المنطقة الصاعدة", "enters_bear": "دخل المنطقة الهابطة"},
    "it": {"breaks_support": "sceso sotto il supporto ({p})", "back_above_support": "tornato sopra il supporto ({p})",
           "touches_support": "ha toccato il supporto ({p})", "breaks_resistance": "salito sopra la resistenza ({p})",
           "back_below_resistance": "tornato sotto la resistenza ({p})", "touches_resistance": "ha toccato la resistenza ({p})",
           "enters_bull": "entrato in zona rialzista", "enters_bear": "entrato in zona ribassista"},
    "ko": {"breaks_support": "지지선 아래로 하락 ({p})", "back_above_support": "지지선 위로 회복 ({p})",
           "touches_support": "지지선에 닿음 ({p})", "breaks_resistance": "저항선 위로 상승 ({p})",
           "back_below_resistance": "저항선 아래로 복귀 ({p})", "touches_resistance": "저항선에 닿음 ({p})",
           "enters_bull": "강세 구간 진입", "enters_bear": "약세 구간 진입"},
    "ja": {"breaks_support": "支持線を下回る（{p}）", "back_above_support": "支持線の上に戻る（{p}）",
           "touches_support": "支持線に接触（{p}）", "breaks_resistance": "抵抗線を上回る（{p}）",
           "back_below_resistance": "抵抗線の下に戻る（{p}）", "touches_resistance": "抵抗線に接触（{p}）",
           "enters_bull": "強気ゾーンに入る", "enters_bear": "弱気ゾーンに入る"},
}


def _event(lang: str, s: Optional[dict], session: str) -> Optional[str]:
    """What the stock did on its chart in this session, if anything."""
    if not s or not s.get("event") or s.get("event_day") != session:
        return None
    return EVENTS[lang][s["event"]].format(p=f"${s['event_level']:,.2f}")


def _lang(code: Optional[str]) -> str:
    from app.core.languages import normalize

    c = normalize(code)
    return c if c in T else "en"


def _date(d: str, lang: str) -> str:
    y, m, day = d.split("-")
    return f"{int(m)}/{int(day)}" if lang in ("en", "ko", "ja") else f"{int(day)}/{int(m)}"


def _pct(v: float) -> str:
    arrow = "▲" if v > 0 else "▼" if v < 0 else "•"
    return f"{arrow} {v:+.1f}%"


def _side(signal: Optional[str]) -> Optional[str]:
    if not signal:
        return None
    if signal in ("BUY_NOW", "STRONG_BUY"):
        return "BUY"
    if signal in ("SELL_NOW", "STRONG_SELL"):
        return "SELL"
    return "WAIT"


def session_moves(bars: Dict[str, List[dict]], now: datetime) -> tuple[Optional[str], Dict[str, dict]]:
    """The newest COMPLETED US session and each symbol's move in it.

    A bar dated today (New York) is dropped until 16:15 there: before the
    close it is a partial day, and pre-market prints can create it early.
    """
    ny = now.astimezone(ZoneInfo("America/New_York"))
    today = ny.strftime("%Y-%m-%d")
    partial = (ny.hour, ny.minute) < (16, 15)

    def done(series):
        return [b for b in series if not (partial and b["date"] == today)]

    spy = done(bars.get("SPY") or [])
    if len(spy) < 2:
        return None, {}
    session = spy[-1]["date"]
    out: Dict[str, dict] = {}
    for sym, series in bars.items():
        s = done(series)
        if len(s) < 2 or s[-1]["date"] != session or not s[-2]["close"]:
            continue
        out[sym] = {"close": s[-1]["close"],
                    "pct": (s[-1]["close"] / s[-2]["close"] - 1) * 100}
    return session, out


def compose(lang: str, session: str, moves: Dict[str, dict], regime: Optional[str],
            stocks: List[dict]) -> str:
    """One user's brief. `stocks`: [{"symbol", "signal", "stop", "was"}], where
    `was` is the signal before a change since their last brief. Changed stocks
    come first: this is the only place a change is reported. With a
    "situation" the stock's day on the chart is told instead of a signal."""
    t = T[lang]
    head = t["head"].format(date=_date(session, lang))
    idx = " · ".join(f"{name} {_pct(moves[sym]['pct'])}" for sym, name in INDEXES if sym in moves)
    lines = [head, idx]
    if regime in ("HEALTHY", "CORRECTION", "STRESS"):
        lines.append(t["regime"].format(label=t[regime]))

    rows, warnings = [], []
    for s in stocks:
        m = moves.get(s["symbol"])
        if not m:
            continue
        told = _event(lang, s["situation"], session) if "situation" in s else None
        side = _side(s.get("signal")) if "situation" not in s else None
        was = _side(s.get("was"))
        changed = bool(told or side and was and was != side)
        rows.append((changed, abs(m["pct"]),
                     ("📍 " if told else "🔄 " if changed else "") + f"{s['symbol']} {_pct(m['pct'])} ${m['close']:,.2f}"
                     + (f" · {told}" if told else "")
                     + (f" · {t[side]}" if side else "")
                     + (f" {t['was'].format(prev=t[was])}" if changed and side else "")))
        stop = s.get("stop")
        if stop and m["close"]:
            gap = (m["close"] - stop) / m["close"] * 100
            if gap < 0:
                warnings.append(t["below"].format(sym=s["symbol"]))
            elif gap < NEAR_STOP_PCT:
                warnings.append(t["near"].format(sym=s["symbol"], pct=f"{gap:.1f}"))

    lines.append("")
    if rows:
        rows.sort(key=lambda r: (-r[0], -r[1]))
        shown = max(MAX_STOCKS, sum(r[0] for r in rows))
        lines.append(t["yours"])
        lines += [r[2] for r in rows[:shown]]
        if len(rows) > shown:
            lines.append(t["more"].format(n=len(rows) - shown))
        lines += warnings
    else:
        lines.append(t["none"])
    return "\n".join(lines)


def headline(lang: str, session: str, moves: Dict[str, dict], stocks: List[dict]) -> str:
    """The push of a brief: what happened on the chart of a followed stock, of
    the one that moved most, and otherwise only that the brief is there."""
    told = sorted(((abs(moves[s["symbol"]]["pct"]), s["symbol"], e) for s in stocks
                   if s["symbol"] in moves and (e := _event(lang, s.get("situation"), session))), reverse=True)
    if not told:
        return T[lang]["push"]
    return f"📍 {told[0][1]}: {told[0][2]}" + (f" (+{len(told) - 1})" if len(told) > 1 else "")


def due_languages(now: datetime) -> List[str]:
    """Languages whose zone is at SEND_HOUR on a Tuesday-to-Saturday morning."""
    out = []
    for lang, zone in ZONES.items():
        local = now.astimezone(ZoneInfo(zone))
        if local.hour == SEND_HOUR and 2 <= local.isoweekday() <= 6:
            out.append(lang)
    return out


async def send_morning_briefs(now: Optional[datetime] = None, only_user: Optional[int] = None) -> dict:
    import json

    import redis.asyncio as aioredis
    from sqlalchemy import select

    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.db.models.notification import NotificationType
    from app.db.models.portfolio import Portfolio
    from app.db.models.recommendation import Recommendation, RecommendationStatus
    from app.db.models.user import User
    from app.db.models.watchlist import Watchlist
    from app.services.market_data.alpaca_service import get_alpaca_service
    from app.services.market_regime import REDIS_KEY
    from app.services.notifications.service import NotificationService
    from app.workers.in_process_scheduler import SIGNAL_CHANGE_KEY

    now = now or datetime.now(timezone.utc)
    langs = due_languages(now)
    if not langs and only_user is None:
        return {"sent": 0, "reason": "no zone due"}

    async with AsyncSessionLocal() as db:
        q = select(User).where(User.is_active == True, User.notify_morning_brief == True)  # noqa: E712
        if only_user is not None:
            q = select(User).where(User.id == only_user)
        users = [u for u in (await db.execute(q)).scalars().all()
                 if only_user is not None or _lang(u.preferred_language) in langs]
        if not users:
            return {"sent": 0, "reason": "no users due"}
        ids = [u.id for u in users]
        follows = (await db.execute(
            select(Watchlist.user_id, Watchlist.symbol, Watchlist.last_technical_analysis)
            .where(Watchlist.user_id.in_(ids)))).all()
        followed = {(uid, sym) for uid, sym, _ in follows}
        held = (await db.execute(select(Portfolio.user_id, Portfolio.symbol).where(
            Portfolio.user_id.in_(ids), Portfolio.quantity > 0).distinct())).all()
        follows = [tuple(f) for f in follows] + [(uid, sym, None) for uid, sym in held if (uid, sym) not in followed]
        symbols = sorted({s for _, s, _ in follows})
        stops = {sym: stop for sym, stop in (await db.execute(
            select(Recommendation.symbol, Recommendation.stop_loss).where(
                Recommendation.symbol.in_(symbols),
                Recommendation.status.in_([RecommendationStatus.APPROVED,
                                           RecommendationStatus.PRESENTED_TO_USER,
                                           RecommendationStatus.ACTIONED])))).all()
                 if stop} if symbols else {}

    bars = await get_alpaca_service().get_bars_multi([s for s, _ in INDEXES] + symbols, days=12)
    session, moves = session_moves(bars, now)
    if not session or "SPY" not in moves:
        logger.warning("[brief] no completed session in the data — skipping")
        return {"sent": 0, "reason": "no data"}
    if (now.date() - datetime.fromisoformat(session).date()).days > 5:
        logger.warning(f"[brief] newest session {session} is stale — skipping")
        return {"sent": 0, "reason": "stale"}

    r = aioredis.from_url(settings.REDIS_URL)
    regime = None
    changes: Dict[str, dict] = {}
    signals: Dict[str, str] = {}
    try:
        raw = await r.get(REDIS_KEY)
        regime = json.loads(raw).get("regime") if raw else None
        if symbols:
            for sym, chg, sig in zip(symbols, await r.mget([SIGNAL_CHANGE_KEY + s for s in symbols]),
                                     await r.mget([f"investment_ai:ta_last_signal:{s}" for s in symbols])):
                if chg:
                    changes[sym] = json.loads(chg)
                if sig:
                    signals[sym] = sig.decode() if isinstance(sig, bytes) else sig
    except Exception as exc:
        logger.warning(f"[brief] signals unavailable: {exc}")

    # Whoever has the stocks of the month reads the chart in the new way.
    from app.services import monthly_list, situation
    async with AsyncSessionLocal() as db:
        opened = await monthly_list.latest(db, published=True) is not None
        chosen = opened or await monthly_list.latest(db) is not None
    new_look = {u.id for u in users if opened or chosen and u.is_admin}
    charts: Dict[str, dict] = {}
    if new_look:
        try:
            charts = await situation.of([sym for uid, sym, _ in follows if uid in new_look])
        except Exception as exc:
            logger.warning(f"[brief] charts unavailable: {exc}")

    by_user: Dict[int, List[dict]] = {}
    for uid, sym, ta in follows:
        by_user.setdefault(uid, []).append({
            "symbol": sym, "stop": stops.get(sym),
            # The confirmed signal, the one a change is counted from.
            "signal": signals.get(sym) or ((ta or {}).get("timing_signal") if isinstance(ta, dict) else None),
            **({"situation": charts.get(sym)} if uid in new_look else {})})

    svc = NotificationService()
    sent = 0
    try:
        async with AsyncSessionLocal() as db:
            for u in users:
                # Once per user per session, however often the job fires.
                if only_user is None and not await r.set(
                        f"investment_ai:morning_brief:{session}:{u.id}", "1",
                        ex=5 * 86400, nx=True):
                    continue
                lang = _lang(u.preferred_language)
                last_key = f"investment_ai:morning_brief:last:{u.id}"
                last = await r.get(last_key)
                last = last.decode() if isinstance(last, bytes) else last
                since = last or (now - timedelta(days=1)).isoformat()
                stocks = [{**s, "was": changes[s["symbol"]]["from"]}
                          if changes.get(s["symbol"], {}).get("at", "") > since else s
                          for s in by_user.get(u.id, [])]
                text = compose(lang, session, moves, regime, stocks)
                try:
                    await svc.send_notification(
                        user_id=u.id, recommendation_id=None,
                        internal_detail={"trigger": "MORNING_BRIEF", "trigger_type": "MORNING_BRIEF",
                                         "session": session,
                                         "localized": True},
                        db=db, notification_type=NotificationType.ALERT,
                        title=text, localized=True, external_message=headline(lang, session, moves, stocks),
                    )
                    sent += 1
                    if only_user is None:
                        await r.set(last_key, now.isoformat(), ex=30 * 86400)
                except Exception as exc:
                    logger.warning(f"[brief] user {u.id} failed: {exc}")
        await r.incrby(f"investment_ai:morning_brief:sent:{session}", sent)
        await r.expire(f"investment_ai:morning_brief:sent:{session}", 7 * 86400)
    finally:
        await r.aclose()
    logger.info(f"[brief] session {session} → {sent} users ({','.join(langs)})")
    return {"sent": sent, "session": session}


async def job_morning_brief():
    try:
        await send_morning_briefs()
    except Exception as exc:
        logger.error(f"[brief] failed: {exc}")
