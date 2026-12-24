"""
In-process APScheduler — replaces Celery Beat for Railway deployments.

Runs inside the uvicorn process. Only ONE of the 4 uvicorn workers starts the
scheduler — the worker that wins a PostgreSQL advisory lock in main.py's
lifespan (APScheduler 3.x has no cross-process coordination of its own; the
job store only persists jobs, it does not prevent duplicate fires).

Schedule (Asia/Jerusalem timezone):
  Sunday    07:00  — load_universe         (refresh S&P500+S&P400+TA-125 from Wikipedia)
  Daily     07:30  — earnings_watcher      (detects reporters; every report → immediate analysis)
  Daily     07:45  — earnings_reminders    (warns holders/watchers a followed stock reports within 2 days)
  Tuesday   08:00  — pre_screener          (momentum-score universe → refresh active pool: top 80 LONG + 20 SHORT)
  Every 30min      — ta_scan               (TA for all master-list stocks — free, no Claude)
  Every 30min      — news_watcher          (news+social for master-list stocks → alerts to holders)
  Every 30min      — digest_sender         (batched external alerts for digest-mode users)
  Wednesday 09:00  — weekly_full_scan      (full Claude AI on ~100 active pool stocks — keeps recs fresh)
  Daily     12:00  — quarterly_scan_batch  (75 stocks/day when quarterly scan is active)
  Every 3h         — quarterly_recovery    (resumes the sweep after an outage; no-ops otherwise)

Quarterly flow:
  1. earnings_watcher detects ≥20 stocks with verified fresh earnings
  2. Triggers quarterly_scanner.trigger_quarterly_scan() → loads all ~900 stocks into Redis queue
  3. quarterly_scan_batch runs daily, processes 50 stocks/day (~18 days for full universe)
  4. When queue empty → admin notified → admin reviews and publishes Master List
"""
import asyncio
import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore
from apscheduler.triggers.cron import CronTrigger

logger = logging.getLogger(__name__)


# ─── Technical-signal alerting core ──────────────────────────────────────────

ACTIONABLE = {"BUY_NOW", "STRONG_BUY", "SELL_NOW", "STRONG_SELL"}
#: Signals that ask the reader to do the same thing. Moving within one of these
#: changes strength, not direction, and is not alerted.
SIDES = ({"BUY_NOW", "STRONG_BUY"}, {"SELL_NOW", "STRONG_SELL"})
#: Below this committee confidence (0-100) a BUY is a "weak buy": shown as such,
#: and never announced as an entry point.
WEAK_BUY_BELOW = 60
#: Redis key prefix marking that a recommendation's stop or target was reached:
#: f"{LEVEL_HIT_PREFIX}{rec_id}:STOP" / ":TARGET".
LEVEL_HIT_PREFIX = "investment_ai:rec_level_hit:"
SIGNAL_COOLDOWN_SEC = 4 * 3600
# A signal change must still hold on the next scan (scans run every 30 min)
# before a holder is told about it.
CONFIRM_SECONDS = 20 * 60
#: A BUY within this % below the previous BUY alert is an ordinary alert;
#: further below, it is sent as "back to buy, but lower — not a new entry".
REBUY_TOLERANCE_PCT = 3.0
SIGNAL_LABELS = {
    "BUY_NOW":     "📈 קנה",
    "STRONG_BUY":  "🚀 קנה חזק",
    "SELL_NOW":    "📉 מכור",
    "STRONG_SELL": "⚠️ מכור חזק",
}


def _last_bar_date(ta: dict) -> str | None:
    hist = (ta or {}).get("price_history") or []
    try:
        return str(hist[-1]["date"])[:10] if hist else None
    except (KeyError, TypeError, IndexError):
        return None


async def is_stale_analysis(r, symbol: str, ta: dict) -> bool:
    """True when this analysis is built on older bars than one already seen.

    Price sources lag unevenly after the close: a scan at 01:30 UTC sometimes
    got bars ending at the session BEFORE the last one, and the scan at 03:00
    the full set. The older read produced a signal from a stale price ("buy
    GOOGL at $282.49", Thursday's close) and the next scan reversed it — a
    pair of opposite alerts every few nights, BMRN seven in two days. The
    newest bar date seen per symbol is kept, and an analysis ending earlier is
    ignored entirely: no alert, no baseline change, nothing persisted."""
    bar = _last_bar_date(ta)
    if not bar:
        return False
    key = f"investment_ai:ta_last_bar:{symbol}"
    try:
        raw = await r.get(key)
        seen = raw.decode() if isinstance(raw, bytes) else raw
        if seen and bar < seen:
            logger.info(f"[ta] {symbol}: analysis ends {bar}, already saw {seen} — stale, ignored")
            return True
        if not seen or bar > seen:
            await r.set(key, bar, ex=30 * 24 * 3600)
    except Exception:
        return False
    return False


async def process_signal_transition(symbol: str, ta: dict, redis_client=None) -> bool:
    """
    Shared alerting core for technical signals — fed by BOTH the 30-min scan
    and on-demand analyses (page opens/refreshes). A 30-min sampler can miss a
    short-lived flip that a user-triggered analysis catches on screen; routing
    every analysis through here means whatever the system SEES, holders HEAR.

    Tracks the previous signal per symbol, alerts holders on upgrades to an
    actionable signal AND on downgrades from one (momentum fading), applies
    the 4h same-signal cooldown. Returns True if an alert was sent.
    """
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.db.models.portfolio import Portfolio
    from app.db.models.watchlist import Watchlist
    from app.db.models.notification import NotificationType
    from app.services.notifications.service import NotificationService
    from sqlalchemy import select
    import redis.asyncio as aioredis

    signal = (ta or {}).get("timing_signal")
    # No data is not a signal.
    #
    # A failed price fetch returns {}, and `.get("timing_signal", "WAIT")`
    # turned that into a confirmed WAIT — the alerting core could not tell
    # "the indicators say wait" from "we never got any indicators". Three
    # things followed, all of them observed:
    #
    #   A stock at SELL_NOW whose fetch failed read as a downgrade, so the
    #   holder got "the signal weakened" about a stock nothing had looked at.
    #
    #   The baseline was then overwritten with WAIT, losing the real signal.
    #
    #   And every later failure re-confirmed WAIT, so once a symbol fell into
    #   this state it went silent for as long as its data kept failing —
    #   which is how GOOGL came to sit at WAIT for three days with a
    #   watchlist card quoting a price and support levels from different
    #   afternoons, while its own research page, which re-runs the analysis
    #   on demand, answered correctly every time it was opened.
    #
    # Returning here leaves the previous baseline untouched, which is the
    # honest state: we do not know, so nothing has changed.
    if not signal:
        logger.warning(f"[ta] {symbol}: no timing_signal in analysis — "
                       f"not treating as WAIT, baseline left alone")
        return False

    own_client = redis_client is None
    r = redis_client or aioredis.from_url(settings.REDIS_URL)
    try:
        if await is_stale_analysis(r, symbol, ta):
            return False
        last_signal_key = f"investment_ai:ta_last_signal:{symbol}"
        pending_key = f"investment_ai:ta_pending_signal:{symbol}"
        prev_raw = await r.get(last_signal_key)
        prev_signal = prev_raw.decode() if prev_raw else None
        # Keep the baseline alive on every observation, not only on the paths
        # that write it. While a change waits for confirmation the code returns
        # early without touching this key, so a symbol in a drawn-out
        # transition — days of a score wobbling across its threshold — could
        # let its seven-day baseline lapse. Once it did, prev_signal read as
        # None, "downgraded" evaluated False, and the branch below committed
        # the new non-actionable signal silently. That is how GOOGL came to sit
        # at a confirmed WAIT having never told anyone it had left BUY.
        if prev_signal:
            await r.expire(last_signal_key, 7 * 24 * 3600)

        import json as _json
        import time as _time

        def _load_pending(raw):
            if not raw:
                return {}
            try:
                return _json.loads(raw)
            except (ValueError, TypeError):
                return {}

        # Alert on TRANSITIONS only — a signal that merely persists past the
        # 4h cooldown must not re-alert ("קנה (קודם: קנה)" repeats confused
        # holders into thinking something changed).
        if prev_signal == signal:
            # Decay the pending change rather than discarding it. Deleting it
            # outright meant a signal drifting across its threshold — flipping
            # WAIT, BUY, WAIT as the score hovers — reset the counter on every
            # bounce and could never reach confirmation, so a genuine multi-day
            # drift stayed silent forever. GOOGL fell from a 61 technical score
            # to 53 over three days and the holder heard nothing. Decaying lets
            # a change that shows up more often than not still accumulate,
            # while a true revert decays to nothing and clears.
            pending = _load_pending(await r.get(pending_key))
            count = int(pending.get("count", 0)) - 1
            if pending and count > 0:
                pending["count"] = count
                await r.set(pending_key, _json.dumps(pending), ex=6 * 3600)
            else:
                await r.delete(pending_key)
            await r.expire(last_signal_key, 7 * 24 * 3600)
            return False

        # A change of strength on the same side is not news. NVDA went SELL ->
        # STRONG_SELL at 03:47 and back to SELL at 05:18 as its score moved
        # between 27 and 35, and the holder got two alerts telling them, in
        # effect, "sell" both times. The baseline follows the new strength
        # silently, so a later move off this side still reports where it came
        # from; only a change of direction reaches anyone.
        same_side = any(prev_signal in side and signal in side for side in SIDES)
        if same_side:
            await r.delete(pending_key)
            await r.set(last_signal_key, signal, ex=7 * 24 * 3600)
            logger.info(f"[ta] {symbol}: {prev_signal} -> {signal} — same direction, no alert")
            return False

        downgraded = prev_signal in ACTIONABLE and signal not in ACTIONABLE
        if signal not in ACTIONABLE and not downgraded:
            # Nothing to report: either there was no known previous signal, or
            # the previous one was not actionable either. Record the baseline
            # and say so in the log, since this is the one path that changes
            # the recorded state without anybody hearing about it.
            if prev_signal is None:
                logger.info(f"[ta] {symbol}: baseline established at {signal} "
                            f"(no previous signal on record)")
            await r.set(last_signal_key, signal, ex=7 * 24 * 3600)
            return False

        # A change must survive one more scan before anyone hears about it.
        # Indicators sit right on their thresholds all the time, so a single
        # crossing was enough to fire: GOOGL went BUY at 19:41, WAIT at 20:11
        # and BUY again minutes later on a 1.7% price move, and the holder got
        # two alerts describing a reversal that never happened. Requiring the
        # new state to persist costs one scan of delay and removes the whipsaw.
        pending = _load_pending(await r.get(pending_key))
        now_ts = _time.time()

        if pending.get("signal") != signal:
            pending = {"signal": signal, "first_seen": now_ts, "count": 1}
        else:
            pending["count"] = int(pending.get("count", 1)) + 1
        await r.set(pending_key, _json.dumps(pending), ex=6 * 3600)

        elapsed = now_ts - float(pending.get("first_seen") or now_ts)
        if int(pending.get("count", 1)) < 2 or elapsed < CONFIRM_SECONDS:
            logger.debug(f"[ta] {symbol}: {prev_signal} -> {signal} "
                         f"awaiting confirmation (count={pending.get('count')})")
            return False

        # Confirmed: the change held. Commit it and alert.
        await r.delete(pending_key)
        await r.set(last_signal_key, signal, ex=7 * 24 * 3600)

        cooldown_key = f"investment_ai:ta_alert:{symbol}"
        last = await r.get(cooldown_key)
        if last and last.decode() == signal:
            return False

        async with AsyncSessionLocal() as db:
            holders = await db.execute(
                select(Portfolio.user_id).where(Portfolio.symbol == symbol, Portfolio.quantity > 0).distinct()
            )
            # Watchlist users who opted into technical alerts also get trend
            # changes — lets a user track a feed rec (e.g. ADBE) without
            # pretending to hold it.
            watchers = await db.execute(
                select(Watchlist.user_id).where(
                    Watchlist.symbol == symbol,
                    Watchlist.alert_on_technical_signal == True,
                ).distinct()
            )
            user_ids = list(
                {row[0] for row in holders.all()} | {row[0] for row in watchers.all()}
            )

        await r.set(cooldown_key, signal, ex=SIGNAL_COOLDOWN_SEC)
        if not user_ids:
            return False

        score = ta.get("technical_score", 0)
        price = ta.get("current_price")
        price_str = f" | מחיר נוכחי: ${price:.2f}" if price else ""

        # The company name, alongside the ticker. GOOG and GOOGL are different
        # stocks with separate analyses and separate signals, and a message
        # carrying only a ticker leaves the reader to spot a one-letter
        # difference before acting on a sell.
        from app.db.models.asset import Asset as _Asset
        async with AsyncSessionLocal() as db:
            company = (await db.execute(
                select(_Asset.name).where(_Asset.symbol == symbol)
            )).scalar_one_or_none()
        name_str = f" ({company})" if company else ""

        # The live recommendation, if any: its call, its confidence, its stop.
        from app.db.models.recommendation import (
            Recommendation, RecommendationStatus, RecommendationType, archive_cutoff)
        async with AsyncSessionLocal() as db:
            live_rec = (await db.execute(
                select(Recommendation.id, Recommendation.recommendation_type,
                       Recommendation.confidence_score, Recommendation.stop_loss,
                       Recommendation.target_price)
                .where(
                    Recommendation.symbol == symbol,
                    Recommendation.status.in_([
                        RecommendationStatus.APPROVED,
                        RecommendationStatus.PRESENTED_TO_USER,
                        RecommendationStatus.ACTIONED,
                    ]),
                    # An archived call (see ARCHIVE_AFTER_DAYS) is not a
                    # thesis anyone should enter on: the alert is technical.
                    Recommendation.created_at >= archive_cutoff(),
                )
                .order_by(Recommendation.created_at.desc())
                .limit(1)
            )).first()
        live_buy = live_rec is not None and live_rec.recommendation_type in (
            RecommendationType.BUY, RecommendationType.STRONG_BUY)
        stop_hit = past_target = False
        if live_rec is not None:
            stop_hit = bool(await r.get(f"{LEVEL_HIT_PREFIX}{live_rec.id}:STOP"))
            # Past the target, by the close check or by the live price: the
            # move the recommendation was about has happened, and a new buyer
            # is not being offered it.
            past_target = bool(await r.get(f"{LEVEL_HIT_PREFIX}{live_rec.id}:TARGET")) or bool(
                live_buy and price and live_rec.target_price and price >= live_rec.target_price)

        # A BUY is not repeated lower down as though it were news. BMRN was
        # called a buy at $64, $60 and $56 on the way down: each bounce
        # re-crossed the threshold and re-sent the same message at a worse
        # price, which reads as the system doubling down on a falling stock.
        #
        # Silence was the wrong cure, though. The WAIT that preceded the bounce
        # had been sent, so the reader's last word was "wait" while the app
        # showed "buy": NVDA was alerted BUY at $218.01, WAIT overnight, and
        # back to BUY at $217.64 the next day without a word — a 0.2% gap that
        # is noise, not a falling stock. So: within REBUY_TOLERANCE_PCT of the
        # last BUY alert it is an ordinary alert; further below, the reader is
        # still told, but in words that say this is not a new entry point.
        buy_alert_key = f"investment_ai:ta_last_buy_alert:{symbol}"
        lower_rebuy = None  # price of the earlier, higher BUY alert
        prev_buy_price = 0.0
        if signal in ("BUY_NOW", "STRONG_BUY") and price:
            prev_buy = _load_pending(await r.get(buy_alert_key))
            prev_buy_price = float(prev_buy.get("price") or 0)
            if prev_buy_price and price < prev_buy_price * (1 - REBUY_TOLERANCE_PCT / 100):
                lower_rebuy = prev_buy_price

        # Entry-point moment: the stock has a LIVE BUY recommendation
        # (fundamental YES) and its technical just turned positive. That's the
        # "both agree" window a watcher waited for — frame it as such. Only
        # for a recommendation the committee was confident in, and only while
        # its stop has not been broken: a 52%-confidence call or a broken stop
        # is not an agreement anyone should be told to act on.
        weak_buy = live_buy and (live_rec.confidence_score or 0) < WEAK_BUY_BELOW
        entry_point = (signal in ("BUY_NOW", "STRONG_BUY") and live_buy
                       and not weak_buy and not stop_hit and not past_target
                       and lower_rebuy is None)

        # Never claim agreement over a negative news read. The entry-point
        # message weighed the fundamental call against the technical signal and
        # nothing else, so GOOGL could be told "both sides agree" in the same
        # minute the news watcher reported a credibility crisis and labelled it
        # "conflicting signals — examine". Of the two messages the confident
        # one was the less informed, which is the worst way round.
        news_negative = False
        news_note = ""
        if entry_point:
            try:
                import json as _json
                raw_view = await r.get(f"investment_ai:news_view:{symbol}")
                view = _json.loads(raw_view) if raw_view else {}
                if (view.get("action") == "SELL"
                        or str(view.get("sentiment", "")).upper() in ("NEGATIVE", "BEARISH")):
                    news_negative = True
                    news_note = str(view.get("summary") or "")[:140]
            except Exception:
                pass

        if downgraded:
            prev_label = SIGNAL_LABELS.get(prev_signal, prev_signal)
            # Two opposite transitions both land on WAIT, and they must not
            # share a message.
            #
            #   BUY  → WAIT   the entry window closed. A weakening.
            #   SELL → WAIT   the selling pressure eased. An IMPROVEMENT.
            #
            # One wording covered both, so a reader who had been told to sell
            # an hour earlier was then told the signal had "weakened" and that
            # "this is not a sell signal — holders need do nothing". Both
            # halves contradicted the message that preceded them: nothing
            # weakened, it recovered, and a sell signal had in fact just been
            # sent. The system appeared to disagree with itself about the same
            # stock within the hour.
            #
            # "היה X, עכשיו Y" rather than an inline arrow: an arrow between
            # Hebrew words is direction-ambiguous in RTL and gets misread.
            was_bearish = prev_signal in ("SELL_NOW", "STRONG_SELL")
            if was_bearish:
                title = (
                    f"🔄 {symbol}{name_str}: הלחץ השלילי נחלש — היה: {prev_label}, עכשיו: המתנה"
                    f"{price_str} (ניתוח טכני, ציון {score:.0f}/100). "
                    f"זהו שיפור לעומת המצב הקודם, אך עדיין לא סיגנל קנייה. "
                    f"מי שמחזיק — הלחץ למכור הוקל. מי שממתין לכניסה — ייתכן "
                    f"שהמגמה מתהפכת, אך כדאי להמתין לאישור. אם תיפתח נקודת "
                    f"כניסה, תישלח על כך הודעה נפרדת."
                )
            else:
                # WAIT means wait. The earlier wording here — a down arrow and
                # "the signal weakened" — read to a holder as a reason to get
                # out, and someone who had bought a day earlier could sell on
                # it within minutes. The three states have to map to three
                # plain instructions: buy means buy, sell means sell, and wait
                # means do nothing. Say the last one out loud, because the
                # reader will otherwise supply the scarier reading themselves.
                #
                # But "no action needed" was itself a promise the system could
                # not keep: BMRN's holders were told it at $59 and then heard
                # nothing as it fell to $56, because a sell signal never came
                # and nothing watched the stop. What decides whether to keep
                # holding is the stop, so say where it is.
                why = ""
                stop = live_rec.stop_loss if live_rec is not None else None
                if stop and price:
                    gap = (price - stop) / price * 100
                    hold_line = (f"מי שמחזיק — ההחלטה תלויה בסטופ לוס ${stop:.2f} "
                                 f"({gap:.1f}% מתחת למחיר). אם המניה תיסגר מתחתיו, תישלח התראה.")
                else:
                    hold_line = "מי שמחזיק — זה הזמן לוודא שיש לך סטופ לוס."
                title = (
                    f"⏸️ {symbol}{name_str}: הסיגנל הטכני נחלש — היה: {prev_label}, עכשיו: המתנה"
                    f"{price_str} (ניתוח טכני, ציון {score:.0f}/100).{why} "
                    f"זה אינו סיגנל מכירה. {hold_line} "
                    f"מי שממתין לכניסה — כדאי להמתין."
                )
        elif lower_rebuy is not None:
            drop = (lower_rebuy - price) / lower_rebuy * 100
            title = (f"📈 {symbol}{name_str}: הסיגנל הטכני חזר לקנייה{price_str} "
                     f"(ציון {score:.0f}/100), אבל במחיר נמוך ב-{drop:.1f}% מסיגנל הקנייה "
                     f"הקודם (${lower_rebuy:.2f}). המניה עדיין בירידה, ולכן זו אינה "
                     f"נקודת כניסה חדשה. 👈 בדוק במערכת.")
        elif entry_point and news_negative:
            title = (f"⚡ {symbol}{name_str}: הסיגנל הטכני חיובי וההמלצה עדיין קנייה, "
                     f"אבל החדשות האחרונות שליליות — אין כאן הסכמה מלאה"
                     f"{price_str} (ציון טכני {score:.0f}/100)."
                     + (f" {news_note}" if news_note else "")
                     + " 👈 בדוק את הניתוח המלא לפני פעולה.")
        elif entry_point:
            title = (f"🟢 {symbol}{name_str}: נקודת הכניסה הגיעה — ההמלצה (קנייה) נפגשה עם סיגנל טכני חיובי. "
                     f"שני הצדדים מסכימים{price_str} (ציון טכני {score:.0f}/100). 👈 בדוק במערכת.")
        elif signal in ("BUY_NOW", "STRONG_BUY") and live_buy and (weak_buy or stop_hit or past_target):
            reason = (f"הסטופ לוס של ההמלצה כבר נשבר — היא אינה בתוקף עד ניתוח חדש"
                      if stop_hit else
                      f"המניה כבר עברה את מחיר היעד (${live_rec.target_price:.2f}) — העלייה שההמלצה צפתה כבר קרתה"
                      if past_target else
                      f"ההמלצה הכלכלית על המניה חלשה (ביטחון {live_rec.confidence_score:.0f}%)")
            title = (f"📈 {symbol}{name_str}: סיגנל טכני חיובי{price_str} (ציון {score:.0f}/100). "
                     f"שים לב: {reason}, ולכן זו אינה נקודת כניסה מאושרת. 👈 בדוק במערכת.")
        else:
            # Say plainly that this is the technical read alone, and how it
            # stands against the fundamental call. "📈 Buy — NVDA" with no
            # recommendation on NVDA read as a full buy recommendation; the
            # reader then looked for NVDA under "Enter now" and it was not
            # there, because only one of the two analyses had said buy.
            label = SIGNAL_LABELS.get(signal, signal)
            prev_str = f" (קודם: {SIGNAL_LABELS.get(prev_signal, 'המתנה')})" if prev_signal else ""
            sig_dir = "buy" if signal in ("BUY_NOW", "STRONG_BUY") else "sell"
            rec_dir = None
            if live_rec is not None:
                if live_rec.recommendation_type in (RecommendationType.BUY, RecommendationType.STRONG_BUY):
                    rec_dir = "buy"
                elif live_rec.recommendation_type in (RecommendationType.SELL, RecommendationType.STRONG_SELL):
                    rec_dir = "sell"
            if rec_dir is None:
                context = "זהו סיגנל טכני בלבד — אין על המניה המלצה כלכלית פעילה."
            elif rec_dir == sig_dir:
                context = "תואם להמלצה הכלכלית על המניה."
            else:
                context = (f"שים לב: הסיגנל הטכני מנוגד להמלצה הכלכלית על המניה "
                           f"({'קנייה' if rec_dir == 'buy' else 'מכירה'}).")
            title = (f"{label} — סיגנל טכני | {symbol}{name_str}{price_str}{prev_str} "
                     f"(ציון {score:.0f}/100). {context}")

        # A buy in a falling market is a different proposition from the same
        # buy in a healthy one; the stock's own indicators cannot know which.
        # Every other change gets the regime too: it bears on holding.
        from app.services.market_regime import context_line
        title += await context_line(r, buy=signal in ("BUY_NOW", "STRONG_BUY"))
        trend_rule = ((ta or {}).get("trend_warning") or {}).get("rule")
        if trend_rule == "DOWNTREND" and signal in ("BUY_NOW", "STRONG_BUY"):
            title += " ↘ שים לב: המניה במגמת ירידה, וזו קנייה נגד המגמה."
        elif trend_rule == "UPTREND" and signal in ("SELL_NOW", "STRONG_SELL"):
            title += " ↗ שים לב: המניה במגמת עלייה, וזו מכירה נגד המגמה."
        if ((ta or {}).get("squeeze") or {}).get("level") == "HIGH":
            from app.agents.technical.squeeze import HE_LINE
            title += HE_LINE

        svc = NotificationService()
        async with AsyncSessionLocal() as db:
            for uid in user_ids:
                await svc.send_notification(
                    user_id=uid, recommendation_id=None,
                    internal_detail={"symbol": symbol, "signal": signal,
                                     "previous_signal": prev_signal,
                                     "technical_score": score,
                                     "current_price": price, "trigger": "TA_SCAN"},
                    db=db, notification_type=NotificationType.ALERT, title=title,
                )
        # The reference only moves up. A lower re-buy, or one a little below
        # within the tolerance, keeps the earlier price, so a stock sliding in
        # small steps is still measured against where the first BUY was sent.
        if (signal in ("BUY_NOW", "STRONG_BUY") and price and lower_rebuy is None
                and price >= prev_buy_price):
            await r.set(buy_alert_key, _json.dumps({"price": price, "ts": _time.time()}),
                        ex=30 * 24 * 3600)
        await record_alert_outcome(
            symbol, "ENTRY" if entry_point else "TA", signal, price,
            recommendation_id=live_rec.id if live_rec is not None else None,
            ta=ta,
        )
        logger.info(f"[ta_signal] {symbol}: {prev_signal or '—'}→{signal} (score={score}) → {len(user_ids)} users")
        return True
    finally:
        if own_client:
            await r.aclose()


async def notify_entry_state_on_follow(user_id: int, symbol: str) -> bool:
    """Tell a user who just started following a stock whether it is AT a good
    entry right now.

    Technical alerts fire on transitions only, and a transition is consumed
    once: if nobody was following when the signal flipped positive, that moment
    is gone and the next one may be weeks away. So somebody who follows a feed
    recommendation the day after its signal turned would hear nothing, despite
    the entry being open. This closes that hole — following late no longer
    costs the user the entry.

    Only fires when the signal is actionable NOW. A stock still waiting stays
    silent: the card in the feed already shows its entry-readiness badge, and
    the transition alert will reach them when it turns.
    """
    from app.core.database import AsyncSessionLocal
    from app.db.models.notification import NotificationType
    from app.db.models.asset import Asset
    from app.db.models.recommendation import (
        Recommendation, RecommendationStatus, RecommendationType, archive_cutoff,
    )
    from app.services.notifications.service import NotificationService
    from app.agents.workflow import run_technical_workflow
    from app.core.config import settings
    from sqlalchemy import select
    import redis.asyncio as aioredis

    # Once per user per symbol per day — toggling follow off and on again must
    # not become a way to generate repeated alerts.
    guard_key = f"investment_ai:follow_entry:{user_id}:{symbol}"
    r = None
    try:
        r = aioredis.from_url(settings.REDIS_URL)
        if await r.get(guard_key):
            return False
        await r.set(guard_key, "1", ex=24 * 3600)
    except Exception:
        pass
    finally:
        if r is not None:
            try:
                await r.aclose()
            except Exception:
                pass

    try:
        async with AsyncSessionLocal() as db:
            asset = (await db.execute(
                select(Asset).where(Asset.symbol == symbol)
            )).scalar_one_or_none()
            exchange = asset.exchange.value if asset else "NASDAQ"

            live_buy = (await db.execute(
                select(Recommendation.id, Recommendation.target_price).where(
                    Recommendation.symbol == symbol,
                    Recommendation.recommendation_type.in_(
                        [RecommendationType.BUY, RecommendationType.STRONG_BUY]
                    ),
                    Recommendation.status.in_([
                        RecommendationStatus.APPROVED,
                        RecommendationStatus.PRESENTED_TO_USER,
                        RecommendationStatus.ACTIONED,
                    ]),
                    # Same bar as the transition alert: a weak buy is never
                    # announced as an entry point.
                    Recommendation.confidence_score >= WEAK_BUY_BELOW,
                    Recommendation.created_at >= archive_cutoff(),
                ).limit(1)
            )).first()
        if live_buy is not None:
            r2 = aioredis.from_url(settings.REDIS_URL)
            try:
                if await r2.get(f"{LEVEL_HIT_PREFIX}{live_buy.id}:STOP"):
                    live_buy = None  # stop broken: not an entry
            except Exception:
                pass
            finally:
                await r2.aclose()

        result = await run_technical_workflow(symbol=symbol, exchange=exchange)
        ta = (result or {}).get("technical_analysis") or {}
        signal = ta.get("timing_signal", "WAIT")
        # Keep the reading this check is about to speak from, so the watchlist
        # and the dashboard show the same signal the message names.
        if ta.get("timing_signal"):
            from app.db.models.watchlist import Watchlist
            async with AsyncSessionLocal() as db:
                row = (await db.execute(select(Watchlist).where(
                    Watchlist.user_id == user_id, Watchlist.symbol == symbol
                ))).scalar_one_or_none()
                if row is not None:
                    row.last_technical_analysis = ta
                    await db.commit()
        if signal not in ACTIONABLE:
            return False
        # Past its target: not an entry, whatever the technical says.
        if (live_buy is not None and live_buy.target_price and ta.get("current_price")
                and ta["current_price"] >= live_buy.target_price):
            live_buy = None

        score = ta.get("technical_score", 0)
        price = ta.get("current_price")
        price_str = f" | מחיר נוכחי: ${price:.2f}" if price else ""

        if live_buy is not None and signal in ("BUY_NOW", "STRONG_BUY"):
            title = (
                f"🟢 {symbol} נוספה למעקב — והיא כבר בנקודת כניסה. "
                f"ההמלצה (קנייה) והסיגנל הטכני מסכימים ברגע זה"
                f"{price_str} (ציון טכני {score:.0f}/100). 👈 בדוק במערכת."
            )
        else:
            label = SIGNAL_LABELS.get(signal, signal)
            title = (
                f"{label} — {symbol} נוספה למעקב והסיגנל הטכני שלה כבר פעיל כרגע"
                f"{price_str} (ציון טכני {score:.0f}/100)."
            )
        from app.services.market_regime import context_line
        title += await context_line(buy=signal in ("BUY_NOW", "STRONG_BUY"))

        async with AsyncSessionLocal() as db:
            await NotificationService().send_notification(
                user_id=user_id, recommendation_id=None,
                internal_detail={"symbol": symbol, "signal": signal,
                                 "technical_score": score, "current_price": price,
                                 "trigger": "FOLLOW_ENTRY_CHECK"},
                db=db, notification_type=NotificationType.ALERT, title=title,
            )
        logger.info(f"[follow_entry] {symbol}: {signal} → notified user {user_id}")
        return True
    except Exception as e:
        logger.warning(f"[follow_entry] {symbol} check failed: {e}")
        return False


# ─── Job functions ────────────────────────────────────────────────────────────

async def job_daily_ta_scan():
    """
    Every 30 min — TA scan for all active Master List stocks (pandas-ta + yfinance, no Claude).
    Sends alert to portfolio holders when signal changes within 4h cooldown.
    """
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.db.models.master_list import MasterListEntry
    from app.db.models.asset import Asset
    from app.db.models.portfolio import Portfolio
    from app.db.models.watchlist import Watchlist
    from app.db.models.recommendation import Recommendation, RecommendationStatus
    from app.agents.workflow import run_technical_workflow
    from sqlalchemy import select
    import redis.asyncio as aioredis

    LIVE_STATUSES = [
        RecommendationStatus.APPROVED,
        RecommendationStatus.PRESENTED_TO_USER,
        RecommendationStatus.ACTIONED,
    ]

    redis_client = aioredis.from_url(settings.REDIS_URL)
    logger.info("[ta_scan] started")
    # Declared before the try so the crash handler can always report them,
    # including when the failure happens before the loop starts.
    alerted = success = errors = 0
    ran_out_of_time = False
    tally = {"buy": 0, "sell": 0, "wait": 0}
    try:
        async with AsyncSessionLocal() as db:
            # Every stock users actually HOLD — a position bought
            # from a past master list must stay monitored even after the list
            # rotates. TA is free (no LLM), so the wider set costs nothing.
            held_rows = await db.execute(
                select(Portfolio.symbol).where(Portfolio.quantity > 0).distinct()
            )
            held_symbols = {r[0] for r in held_rows.all()}
            # And every stock with a LIVE recommendation in the signals feed —
            # otherwise a feed card's technical signal goes stale until the
            # user opens its technical page (ADBE showed WAIT on the card while
            # a fresh analysis said SELL).
            live_rows = await db.execute(
                select(Recommendation.symbol).where(
                    Recommendation.status.in_(LIVE_STATUSES)
                ).distinct()
            )
            live_symbols = {r[0] for r in live_rows.all()}
            # And every stock a user asked to be alerted about. The watchlist
            # checkbox is called "alert on technical signal", and the alerting
            # core does deliver to watchers — but nothing ever scanned a symbol
            # that was only on someone's watchlist, so no signal was ever
            # computed for it and no transition could fire. Ticking the box
            # subscribed the user to a scan that was not happening.
            watch_rows = await db.execute(
                select(Watchlist.symbol).where(
                    Watchlist.alert_on_technical_signal == True
                ).distinct()
            )
            watched_symbols = {r[0] for r in watch_rows.all()}

        # Only what this scan can actually act on.
        #
        # The set used to include the whole active master list — around 900
        # symbols. At roughly two to three seconds each, counting the fetch,
        # the retry on an empty result and the 0.5s courtesy sleep, one pass
        # took well over an hour. The job fires every 30 minutes with
        # max_instances=1, so every later trigger was skipped while the first
        # run ground on, and the heartbeat is written at the very end — so a
        # deploy, a restart, or simply the next day arriving meant it was
        # never written at all. The admin panel said "no completed pass
        # recorded" because there had never been one.
        #
        # The master list bought nothing here: process_signal_transition
        # alerts holders and watchers only, so a master-list symbol nobody
        # holds or follows cannot produce an alert however often it is
        # scanned. Prices for the full universe are refreshed by the
        # pre-screener, which fetches them in batches instead of one at a
        # time. What is left is the set that can actually reach a person.
        symbols = sorted(held_symbols | live_symbols | watched_symbols)
        if not symbols:
            logger.info("[ta_scan] nothing held, followed or in the feed — skipping")
            return

        logger.info(
            f"[ta_scan] scanning {len(symbols)} stocks "
            f"(held={len(held_symbols)}, followed={len(watched_symbols)}, "
            f"live-rec={len(live_symbols)}; master list excluded — it cannot alert)"
        )
        # A hard stop at 20 minutes, under the 30-minute interval. Whatever
        # the set grows to, the run ends in time to write its heartbeat and
        # let the next one start.
        import time as _t
        deadline = _t.monotonic() + 20 * 60

        for symbol in symbols:
            if _t.monotonic() > deadline:
                ran_out_of_time = True
                logger.warning(
                    f"[ta_scan] 20-minute budget reached — stopping at {symbol}; "
                    f"{len(symbols) - success - errors} not reached this pass"
                )
                break
            try:
                async with AsyncSessionLocal() as db:
                    asset = (await db.execute(select(Asset).where(Asset.symbol==symbol))).scalar_one_or_none()
                exchange = asset.exchange.value if asset else "NASDAQ"
                result = await run_technical_workflow(symbol=symbol, exchange=exchange)
                ta = result.get("technical_analysis") or {}
                # yfinance rate-limits mid-batch on cloud IPs; a throttled fetch
                # returns empty and silently skips the stock. Retry once after a
                # short pause so held/feed positions aren't left unmonitored.
                if not ta:
                    await asyncio.sleep(3)
                    result = await run_technical_workflow(symbol=symbol, exchange=exchange)
                    ta = result.get("technical_analysis") or {}
                # Counted after the retry, and only when something came back.
                # `success += 1` sat here unconditionally, so a scan where
                # every single fetch returned nothing still reported
                # "scanned 900 · ok 900 · errors 0" — the heartbeat the admin
                # panel reads looked perfect while no analysis had been
                # computed at all. A failure that reports itself as a success
                # is worse than one that crashes.
                if ta:
                    success += 1
                    # What the pass found, not only that it ran: how many
                    # stocks read buy, sell and wait, and how many of those
                    # the gates (gates.py) moved. "Everything says WAIT" is
                    # either a quiet market or a gate that is too strict, and
                    # only these counts tell the two apart.
                    sig = ta.get("timing_signal") or "NONE"
                    side = ("buy" if sig in ("BUY_NOW", "STRONG_BUY")
                            else "sell" if sig in ("SELL_NOW", "STRONG_SELL")
                            else "wait")
                    tally[side] += 1
                    rule = ((ta.get("signal_gate") or {}).get("rule") or "").lower()
                    if rule:
                        tally[f"gate_{rule}"] = tally.get(f"gate_{rule}", 0) + 1
                    # Signals that go against a clear trend. The trend gate
                    # used to hold these at WAIT; it now only warns (see
                    # gates.py), and these counts show how many there are.
                    against = ((ta.get("trend_warning") or {}).get("rule") or "").lower()
                    if against:
                        tally[f"against_{against}"] = tally.get(f"against_{against}", 0) + 1
                else:
                    errors += 1
                    logger.warning(f"[ta_scan] {symbol}: no analysis after retry")

                # A read built on older bars than one already seen is ignored
                # whole: persisting it would put a stale price on the cards.
                if ta and await is_stale_analysis(redis_client, symbol, ta):
                    await asyncio.sleep(0.5)
                    continue

                # Persist the fresh TA onto any live recommendation for this
                # symbol so the feed card + technical page reflect the latest
                # signal without the user having to open and re-run it.
                if ta:
                    async with AsyncSessionLocal() as db:
                        recs = (await db.execute(
                            select(Recommendation).where(
                                Recommendation.symbol == symbol,
                                Recommendation.status.in_(LIVE_STATUSES),
                            )
                        )).scalars().all()
                        for rec in recs:
                            rec.technical_analysis = ta
                        # And onto the watchlist rows. This was written only by
                        # a manual per-row click, never by the scan, so the
                        # badge beside a followed stock froze at whenever the
                        # user last pressed the button — BMRN showed WAIT on the
                        # list while its own research page said BUY NOW the same
                        # afternoon — and a stock never clicked showed nothing
                        # at all, as though it were not being watched.
                        watch = (await db.execute(
                            select(Watchlist).where(Watchlist.symbol == symbol)
                        )).scalars().all()
                        for w in watch:
                            w.last_technical_analysis = ta

                        # And the stored price. Asset.last_price is written
                        # only by the Celery tasks this scheduler replaced, so
                        # nothing has updated it since each asset was created:
                        # the watchlist showed BMRN at $56.50 on a day its own
                        # research page said $64.84. Every screen reading that
                        # column has been quoting a price frozen at creation.
                        # The scan already has a fresh one for every symbol it
                        # touches, at no extra cost.
                        fresh_price = ta.get("current_price")
                        asset_row = (await db.execute(
                            select(Asset).where(Asset.symbol == symbol)
                        )).scalar_one_or_none()
                        if asset_row is not None and fresh_price and fresh_price > 0:
                            asset_row.last_price = float(fresh_price)

                        if recs or watch or asset_row is not None:
                            await db.commit()

                if await process_signal_transition(symbol, ta, redis_client=redis_client):
                    alerted += 1

            except Exception as e:
                errors += 1
                logger.warning(f"[ta_scan] {symbol} failed: {e}")
            await asyncio.sleep(0.5)

        from datetime import datetime, timezone
        await redis_client.set(
            "investment_ai:ta_scan:heartbeat",
            f"{datetime.now(timezone.utc).isoformat()}|scanned={success + errors}|"
            f"success={success}|alerted={alerted}|errors={errors}|"
            + "|".join(f"{k}={v}" for k, v in tally.items())
            + ("|truncated=1" if ran_out_of_time else ""),
            ex=7 * 24 * 3600,
        )
        logger.info(f"[ta_scan] done: success={success}, alerted={alerted}, errors={errors}")
    except Exception as exc:
        logger.error(f"[ta_scan] failed: {exc}")
        # Record the crash too. The heartbeat was only ever written on the
        # happy path, so a run that died partway left no trace and the panel
        # reported "no completed pass" — the same message as a scan that had
        # never started. An error that leaves no evidence is indistinguishable
        # from nothing having happened.
        try:
            from datetime import datetime, timezone
            await redis_client.set(
                "investment_ai:ta_scan:heartbeat",
                f"{datetime.now(timezone.utc).isoformat()}|scanned={success + errors}|"
                f"success={success}|alerted={alerted}|errors={errors}|crashed={exc}"[:400],
                ex=7 * 24 * 3600,
            )
        except Exception:
            pass
    finally:
        await redis_client.aclose()


async def job_load_universe():
    """Sunday 07:00 IL — refresh S&P500+S&P400 constituent list from Wikipedia."""
    from app.core.database import AsyncSessionLocal
    from app.workers.universe_loader import load_universe
    logger.info("[scheduler] load_universe started")
    try:
        async with AsyncSessionLocal() as db:
            async with db.begin():
                result = await load_universe(db)
        logger.info(f"[scheduler] load_universe done: {result}")

        # The scan queue was built from index membership as it stood at the
        # start of the quarter and is not otherwise told about changes, so a
        # renamed ticker would be retried forever while its replacement waited
        # for the next quarter.
        try:
            from app.workers.quarterly_scanner import sync_queue_with_universe
            sync = await sync_queue_with_universe()
            logger.info(f"[scheduler] quarterly queue synced with universe: {sync}")
        except Exception as exc:
            logger.warning(f"[scheduler] quarterly queue sync failed: {exc}")
    except Exception as exc:
        logger.error(f"[scheduler] load_universe failed: {exc}")


async def job_backfill_beta():
    """Sunday 07:40 IL — measure beta for universe stocks that have none."""
    from app.workers.beta_backfill import job_backfill_beta as _run
    logger.info("[scheduler] beta_backfill started")
    try:
        result = await _run()
        logger.info(f"[scheduler] beta_backfill done: {result}")
    except Exception as exc:
        logger.error(f"[scheduler] beta_backfill failed: {exc}")


async def job_retire_stale_recommendations():
    """Daily 06:00 IL — re-validate live recommendations past 30 days and
    retire them past 45.

    This used to run only inside the quarterly batch, behind three guards that
    have nothing to do with it: no active sweep, engine down, market data down.
    Retiring a recommendation whose analysis is seven weeks old is database
    maintenance, not scanning — and while those guards held, a stale card sat
    in the client's feed well past the age at which the system had promised to
    remove it.
    """
    from app.workers.quarterly_scanner import requeue_stale_live_recommendations
    logger.info("[scheduler] stale_recommendations started")
    try:
        result = await requeue_stale_live_recommendations()
        logger.info(f"[scheduler] stale_recommendations done: {result}")
    except Exception as exc:
        logger.error(f"[scheduler] stale_recommendations failed: {exc}")


async def job_run_prescreener():
    """Daily 08:00 IL — score universe, activate top 80 LONG + 20 SHORT.

    Shares run_pre_screener_background with the manual trigger so the daily
    run publishes the same status the dashboard polls — a scheduled failure
    is then visible instead of only landing in the logs.
    """
    from app.workers.pre_screener import run_pre_screener_background
    logger.info("[scheduler] pre_screener started")
    await run_pre_screener_background()


async def job_run_full_scan():
    """Weekly — Wednesday 09:00 IL — full AI pipeline on all 100 active pool stocks (3 concurrent)."""
    from app.core.database import AsyncSessionLocal
    from app.db.models.asset import Asset
    from app.db.models.portfolio import Portfolio
    from app.db.models.recommendation import Recommendation, RecommendationStatus
    from app.agents.workflow import run_investment_workflow
    from sqlalchemy import select

    logger.info("[scheduler] full_scan started")
    try:
        async with AsyncSessionLocal() as db:
            result = await db.execute(select(Asset).where(Asset.is_active_in_pool == True))
            assets = list(result.scalars().all())
            pool_symbols = {a.symbol for a in assets}

            # A recommendation shown to users, or a stock a user actually holds,
            # must be re-analyzed weekly even after the prescreener rotates it
            # out of the active pool — otherwise stale cards linger in the feed
            # and holders never get a fresh fundamental read on their position.
            held_rows = await db.execute(
                select(Portfolio.symbol).where(Portfolio.quantity > 0).distinct()
            )
            live_rows = await db.execute(
                select(Recommendation.symbol)
                .where(
                    Recommendation.status.in_(
                        [
                            RecommendationStatus.APPROVED,
                            RecommendationStatus.PRESENTED_TO_USER,
                            RecommendationStatus.ACTIONED,
                        ]
                    )
                )
                .distinct()
            )
            extra_symbols = (
                {r[0] for r in held_rows.all()} | {r[0] for r in live_rows.all()}
            ) - pool_symbols
            if extra_symbols:
                extra_result = await db.execute(
                    select(Asset).where(Asset.symbol.in_(extra_symbols))
                )
                extra_assets = list(extra_result.scalars().all())
                assets.extend(extra_assets)
                logger.info(
                    f"[scheduler] full_scan: +{len(extra_assets)} held/live-rec stocks "
                    f"outside the pool ({sorted(a.symbol for a in extra_assets)})"
                )

            # Skip stocks with a fresh REAL analysis (last 14 days, confidence
            # > 0 — engine-down fallbacks don't count) UNLESS the company
            # reported earnings after that analysis. Earnings-driven analysis
            # is the primary engine now; the weekly scan fills gaps: new
            # momentum entrants and aging theses.
            from datetime import datetime as _dt, timezone as _tz, timedelta as _td
            from sqlalchemy import func as _f
            cutoff = _dt.now(_tz.utc) - _td(days=14)
            la_rows = await db.execute(
                select(Recommendation.symbol, _f.max(Recommendation.created_at))
                .where(Recommendation.confidence_score > 0)
                .group_by(Recommendation.symbol)
            )
            last_analysis = {r[0]: r[1] for r in la_rows.all()}

        report_dates = {}
        try:
            from app.workers.quarterly_scanner import _earnings_report_dates
            from app.core.config import settings as _settings
            import redis.asyncio as _aioredis
            _r = _aioredis.from_url(_settings.REDIS_URL)
            try:
                report_dates = await _earnings_report_dates(_r)
            finally:
                await _r.aclose()
        except Exception:
            pass

        def _recently_analyzed(sym: str) -> bool:
            la = last_analysis.get(sym)
            if la is None:
                return False
            la_utc = la if la.tzinfo else la.replace(tzinfo=_tz.utc)
            if la_utc < cutoff:
                return False
            rd = report_dates.get(sym)
            if rd and la_utc.date().isoformat() < rd:
                return False  # reported AFTER last analysis — must re-analyze
            return True

        skipped = [a.symbol for a in assets if _recently_analyzed(a.symbol)]
        assets = [a for a in assets if a.symbol not in set(skipped)]
        if skipped:
            logger.info(
                f"[scheduler] full_scan: skipping {len(skipped)} recently-analyzed stocks "
                f"(fresh analysis <14d, no newer earnings)"
            )

        if not assets:
            logger.info("[scheduler] full_scan: nothing to scan — all covered by recent analyses")
            return

        from app.workers.cost_guard import budget_exceeded, record_analysis_cost, get_today_spend
        from app.services.notifications.telegram_service import get_telegram_service

        from app.workers.cost_guard import (
            is_decision_engine_down, is_engine_down_result,
            mark_decision_engine_down, clear_decision_engine_down,
        )
        if await is_decision_engine_down():
            logger.warning("[scheduler] full_scan skipped — decision engine DOWN")
            return

        logger.info(f"[scheduler] full_scan: scanning {len(assets)} stocks")
        BATCH = 3
        approved = rejected = errors = no_price = 0
        stopped_on_budget = False
        engine_fail_streak = 0

        for i in range(0, len(assets), BATCH):
            if await budget_exceeded():
                spend = await get_today_spend()
                stopped_on_budget = True
                # Paused on purpose: not a budget event, nothing to announce.
                from app.workers.cost_guard import is_analysis_paused
                if await is_analysis_paused():
                    logger.info("[scheduler] full_scan skipped — analyses paused")
                    break
                logger.warning(f"[scheduler] full_scan halted — daily budget hit (~${spend:.2f})")
                await get_telegram_service().send_admin_alert(
                    f"💰 <b>עצירת תקציב</b>\nהסריקה נעצרה — הגעת לתקרת ההוצאה היומית (~${spend:.2f}).\n"
                    f"נסרקו {approved + rejected + errors}/{len(assets)} מניות."
                )
                break

            batch = assets[i: i + BATCH]
            results = await asyncio.gather(
                *[
                    run_investment_workflow(
                        symbol=a.symbol,
                        exchange=a.exchange.value,
                        direction_bias=getattr(a, "direction_bias", None),
                    )
                    for a in batch
                ],
                return_exceptions=True,
            )
            batch_engine_down = False
            from app.workers.cost_guard import is_no_price_result
            for r in results:
                if isinstance(r, Exception):
                    errors += 1
                    logger.warning(f"[scheduler] stock scan error: {r}")
                elif isinstance(r, dict):
                    if is_engine_down_result(r):
                        batch_engine_down = True
                        continue
                    if is_no_price_result(r):
                        # Never judged — no price came back from any provider.
                        # Counting it as rejected would misreport the scan.
                        no_price += 1
                        continue
                    status = r.get("workflow_status", "")
                    if status in ("completed", "saved"):
                        approved += 1
                    else:
                        rejected += 1

            if batch_engine_down:
                engine_fail_streak += 1
                if engine_fail_streak >= 2:  # ~6 stocks all failing → engine down
                    await mark_decision_engine_down()
                    await get_telegram_service().send_admin_alert(
                        "⛔ <b>הסריקה השבועית נעצרה — מנוע הניתוח נפל</b>\n\n"
                        "Claude מחזיר שגיאה (כנראה קרדיטים). הסריקה נעצרה כדי לא "
                        "לייצר ניתוחים שגויים. טען קרדיטים והפעל auto top-up."
                    )
                    logger.error("[scheduler] full_scan halted — decision engine DOWN")
                    break
                await asyncio.sleep(2)
                continue

            engine_fail_streak = 0
            await clear_decision_engine_down()
            await record_analysis_cost(len(batch))
            await asyncio.sleep(2)  # brief pause between batches

        logger.info(
            f"[scheduler] full_scan done: scanned={approved + rejected + errors}, "
            f"approved={approved}, rejected={rejected}, errors={errors}, "
            f"no_price={no_price}"
        )

        # Silence caused by missing prices must not look like a quiet week.
        # Nothing here was judged — the stocks simply had no price to judge.
        if no_price and no_price >= max(3, (approved + rejected + errors + no_price) // 2):
            from app.workers.cost_guard import mark_market_data_down
            await mark_market_data_down()
            await get_telegram_service().send_admin_alert(
                f"⛔ <b>אין נתוני מחיר</b>\n{no_price} מניות לא נותחו בסריקה השבועית "
                f"כי אף ספק לא החזיר מחיר.\n\n<b>אלה לא דחיות — הן פשוט לא נבדקו.</b>\n"
                f"בדוק את מפתחות ה-API והמכסות (Yahoo/Alpaca/FMP/Finnhub/Polygon)."
            )

        # Engine-down heuristic: a healthy scan produces a mix; if nearly
        # everything errored or fell through, a provider is likely down/out of
        # credit — alert admin instead of failing silently.
        total = approved + rejected + errors
        if not stopped_on_budget and total >= 10 and (errors + rejected) / total >= 0.9 and approved == 0:
            await get_telegram_service().send_admin_alert(
                f"⚠️ <b>אזהרת מנוע</b>\nסריקה שבועית הסתיימה עם 0 המלצות — "
                f"{errors} שגיאות, {rejected} נדחו מתוך {total}.\n"
                f"ייתכן שמנוע AI נפל או שנגמר קרדיט. בדוק לוגים + יתרות."
            )

        # Republish the master list from what this scan produced. It used to
        # wait for an admin to press a button, which is why it drifted out of
        # step with the feed — sometimes still showing a BUY the committee had
        # already walked back.
        if approved:
            try:
                from app.services.master_list import publish_master_list
                async with AsyncSessionLocal() as db:
                    res = await publish_master_list(db)
                    await db.commit()
                logger.info(f"[scheduler] master list republished: {res}")
            except Exception as ml_exc:
                logger.warning(f"[scheduler] master list publish failed: {ml_exc}")
    except Exception as exc:
        logger.error(f"[scheduler] full_scan failed: {exc}")


async def job_poll_telegram_links():
    """
    Every 30s — poll the bot for '/start <code>' messages sent from private
    chats and link that chat to the user account behind the one-time code
    (created by POST /auth/telegram/link-code). Personal alerts then go to
    the user's own chat instead of the shared channel.
    """
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.db.models.user import User
    from app.services.notifications.telegram_service import get_telegram_service
    from sqlalchemy import select
    import httpx
    import redis.asyncio as aioredis

    token = settings.TELEGRAM_BOT_TOKEN
    if not token or token.startswith("your_"):
        return

    r = aioredis.from_url(settings.REDIS_URL)
    try:
        offset_raw = await r.get("investment_ai:tg_update_offset")
        params: dict = {"timeout": 0, "allowed_updates": '["message"]'}
        if offset_raw:
            params["offset"] = int(offset_raw)
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get(
                f"https://api.telegram.org/bot{token}/getUpdates", params=params
            )
            data = resp.json()
        # Recorded every poll, ok or not. A failed getUpdates used to return
        # silently, so a bot whose updates were being taken by a webhook (409)
        # or whose token was wrong (401) looked exactly like a bot nobody had
        # written to, and a user sending their code heard nothing at all.
        import json as _json
        from datetime import datetime as _dt, timezone as _tz
        await r.set("investment_ai:tg_poll_status", _json.dumps({
            "at": _dt.now(_tz.utc).isoformat(),
            "ok": bool(data.get("ok")),
            "error": None if data.get("ok") else f"{data.get('error_code')} {data.get('description')}",
            "updates": len(data.get("result") or []) if data.get("ok") else 0,
        }), ex=7 * 24 * 3600)
        if not data.get("ok"):
            logger.warning(f"[tg_poll] getUpdates failed: {data.get('error_code')} {data.get('description')}")
            return
        updates = data.get("result", [])
        if not updates:
            return
        await r.set("investment_ai:tg_update_offset", updates[-1]["update_id"] + 1)

        tg = get_telegram_service()
        for upd in updates:
            msg = upd.get("message") or {}
            chat = msg.get("chat") or {}
            text = (msg.get("text") or "").strip()
            if chat.get("type") != "private" or not text:
                continue
            chat_id = str(chat["id"])

            # The code arrives three ways, and all three must work:
            #
            #   "/start CODE"            — the deep link, when it works
            #   "/start@my_bot CODE"     — the same, from some clients
            #   "CODE"                   — pasted by hand
            #
            # The deep link is not reliable. Opening t.me/bot?start=CODE into
            # a chat that already exists can land on the conversation without
            # sending anything, and on iOS it first goes through a browser
            # page and an "open another app?" prompt. When that failed the
            # user was left with no way to finish, and a bare /start got a
            # reply pointing them back at the same link. Accepting the code as
            # plain text gives every user a path that cannot be lost in a
            # hand-off between apps.
            parts = text.split(maxsplit=1)
            if parts[0].split("@")[0] == "/start":
                code = parts[1].strip() if len(parts) > 1 else ""
            elif len(parts) == 1 and 6 <= len(text) <= 32 and " " not in text:
                code = text
            else:
                code = ""
            # A chat that is already linked gets told so. The first tap on
            # Telegram's "Start" button links the chat; a second /start, or
            # pasting the (now spent) code by hand, used to answer with "how
            # to link" or "code invalid" right under "linked successfully",
            # which read as though linking had failed.
            if not code or not await r.get(f"investment_ai:tg_link:{code}"):
                async with AsyncSessionLocal() as db:
                    linked = (await db.execute(
                        select(User.full_name).where(User.telegram_chat_id == chat_id)
                    )).first()
                if linked is not None:
                    await tg.send_message(
                        f"✅ הצ'אט הזה כבר מחובר לחשבון של {linked[0]} — אין צורך בקוד נוסף. "
                        "ההתראות האישיות יגיעו לכאן.",
                        chat_id=chat_id,
                    )
                    continue
            if not code:
                await tg.send_message(
                    "כדי לחבר את החשבון: בהגדרות המערכת לחץ על 'חבר טלגרם אישי', "
                    "והעתק לכאן את הקוד שמופיע שם.\n\n"
                    "To link your account: in Settings tap 'Connect Telegram' "
                    "and send the code shown there to this chat.",
                    chat_id=chat_id,
                )
                continue
            uid_raw = await r.get(f"investment_ai:tg_link:{code}")
            if not uid_raw:
                await tg.send_message(
                    "⚠️ הקוד לא תקף או שפג תוקפו (10 דקות). "
                    "צור קישור חדש מהגדרות המערכת.",
                    chat_id=chat_id,
                )
                continue
            user_id = int(uid_raw)
            async with AsyncSessionLocal() as db:
                res = await db.execute(select(User).where(User.id == user_id))
                user = res.scalar_one_or_none()
                if not user:
                    continue
                user.telegram_chat_id = chat_id
                await db.commit()
                name = user.full_name
            await r.delete(f"investment_ai:tg_link:{code}")
            await tg.send_message(
                f"✅ <b>הטלגרם חובר בהצלחה!</b>\n\n"
                f"שלום {name}, מעכשיו תקבל כאן התראות אישיות על התיק שלך — "
                f"שינויי מגמה בהחזקות והמלצות חדשות.",
                chat_id=chat_id,
            )
            logger.info(f"[tg_link] linked user {user_id} to chat {chat_id}")
    except Exception as exc:
        logger.warning(f"[tg_link] poll failed: {exc}")
    finally:
        await r.aclose()



async def job_engine_health_check():
    """
    Every 6h — minimal ping to each of the 4 AI engines (Claude, GPT, Gemini,
    Grok). Alerts the ADMIN channel only on state transitions: engine went
    down (🔴 with the error) or recovered (🟢). Cost per round is a few dozen
    tokens per engine — negligible.
    """
    import asyncio as _asyncio

    from app.core.config import settings
    from app.services.notifications.telegram_service import get_telegram_service
    from app.workers.cost_guard import is_analysis_paused
    import redis.asyncio as aioredis

    # Not while paid analyses are paused. The pings are cheap but they are
    # paid calls all the same, and a pause means "stop spending, I mean it";
    # an engine nobody is using cannot hurt anyone by being down, and the
    # alerts it produced — a Grok capacity error at 22:10 during a pause —
    # read as the system spending money it had been told not to.
    if await is_analysis_paused():
        logger.info("[engine_health] skipped — analyses paused")
        return

    async def _ping_claude() -> str | None:
        if not (settings.ANTHROPIC_API_KEY or "").strip():
            return None
        from langchain_anthropic import ChatAnthropic
        llm = ChatAnthropic(model=settings.CLAUDE_MODEL, api_key=settings.ANTHROPIC_API_KEY,
                            max_tokens=8, temperature=0)
        await llm.ainvoke("ping")
        return "ok"

    async def _ping_gpt() -> str | None:
        if not (settings.OPENAI_API_KEY or "").strip():
            return None
        from langchain_openai import ChatOpenAI
        llm = ChatOpenAI(model=settings.OPENAI_MODEL, api_key=settings.OPENAI_API_KEY,
                         max_tokens=8, temperature=0)
        await llm.ainvoke("ping")
        return "ok"

    async def _ping_gemini() -> str | None:
        if not (settings.GEMINI_API_KEY or "").strip():
            return None
        from langchain_google_genai import ChatGoogleGenerativeAI
        llm = ChatGoogleGenerativeAI(model=settings.GEMINI_MODEL, google_api_key=settings.GEMINI_API_KEY,
                                     max_output_tokens=64, temperature=0)
        await llm.ainvoke("ping")
        return "ok"

    async def _ping_grok() -> str | None:
        if not (settings.XAI_API_KEY or "").strip():
            return None
        import httpx
        # A real (tiny) generation, so exhausted credits fail here too —
        # a models-list succeeds even with a $0 balance.
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                "https://api.x.ai/v1/responses",
                headers={"Authorization": f"Bearer {settings.XAI_API_KEY}"},
                json={"model": settings.XAI_MODEL, "input": "ping", "max_output_tokens": 16},
            )
            if resp.status_code != 200:
                raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:150]}")
        return "ok"

    def _diagnose(err: str) -> str:
        e = err.lower()
        # Anthropic returns three very different failures that all look like a
        # quota problem. Telling them apart matters: one clears in seconds, one
        # is blocked until the 1st of next month, and one is a setting we chose.
        # Spend and rate limits are enforced per ORGANIZATION, so another app
        # sharing this account consumes the same allowance.
        if "enforced_spend_limit_reached" in e or "monthly api usage threshold" in e:
            return ("🚫 <b>נגמרה תקרת ההוצאה החודשית של החשבון</b> — חסום עד ה-1 בחודש הבא. "
                    "ניסיונות חוזרים ייכשלו. הפתרון: העלאת ה-tier בעמוד Rate limits ב-Console. "
                    "שים לב: התקרה משותפת לכל האפליקציות באותו חשבון.")
        if "specified workspace api usage limits" in e:
            return ("⚙️ הגעת לתקרת ההוצאה שהגדרת ל-Workspace הזה — לא תקלה, זו הגדרה שלך. "
                    "העלה או הסר אותה ב-Console → Settings → Billing.")
        if "specified api usage limits" in e:
            return ("⚙️ הגעת לתקרת ההוצאה שהגדרת לחשבון — לא תקלה, זו הגדרה שלך. "
                    "העלה או הסר אותה ב-Console → Settings → Billing.")
        if any(k in e for k in ("insufficient", "credit", "billing", "payment", "402", "balance")):
            return "💳 נגמרו הקרדיטים או בעיית חיוב — היכנס לחשבון הספק וטען/עדכן אמצעי תשלום"
        if any(k in e for k in ("invalid api key", "invalid x-api-key", "unauthorized", "authentication", "401", "403", "permission")):
            return "🔑 מפתח ה-API לא תקין או נחסם — בדוק את המשתנה ב-Railway מול המפתח אצל הספק"
        # Checked before the generic 429: xAI answers 429 "resource-exhausted"
        # with "the model is currently at capacity due to high demand" when
        # its own servers are full. That is the provider overloaded, not this
        # account over a limit, and blaming another app on the account sent
        # the reader looking in the wrong place.
        if any(k in e for k in ("at capacity", "high demand", "overloaded")):
            return ("🌐 עומס זמני אצל הספק עצמו (השרתים שלו מלאים) — לא בעיה בחשבון שלך. "
                    "חולף לרוב תוך דקות; אין מה לעשות.")
        if any(k in e for k in ("429", "rate limit", "quota", "resource_exhausted", "resource exhausted")):
            return ("⏳ חריגת קצב זמנית (בקשות/טוקנים לדקה) — חולף תוך שניות עד דקות. "
                    "הקצב משותף לכל האפליקציות באותו חשבון, אז אפליקציה אחרת עמוסה יכולה לגרום לזה.")
        if any(k in e for k in ("not found", "404", "no such model", "decommissioned", "deprecated")):
            return "🏷️ שם המודל לא קיים אצל הספק — ייתכן שהוצא משימוש וצריך לעדכן את שם המודל"
        if any(k in e for k in ("timeout", "timed out", "connection", "unavailable", "overloaded", "500", "502", "503", "529")):
            return "🌐 תקלה זמנית בצד הספק — לרוב חולפת מעצמה; אם נמשכת מעל כמה שעות, בדוק את עמוד הסטטוס של הספק"
        return "❓ שגיאה לא מזוהה — ראה את הפירוט הטכני למעלה"

    ENGINES = {
        "Claude (ניתוח והחלטה)": _ping_claude,
        "GPT (חדשות)": _ping_gpt,
        "Gemini (מאקרו)": _ping_gemini,
        "Grok (סנטימנט X)": _ping_grok,
    }

    r = aioredis.from_url(settings.REDIS_URL)
    tg = get_telegram_service()
    try:
        for name, ping in ENGINES.items():
            key = f"investment_ai:engine_health:{name}"
            prev_raw = await r.get(key)
            prev = prev_raw.decode() if prev_raw else None
            try:
                result = await _asyncio.wait_for(ping(), timeout=60)
                if result is None:
                    continue  # engine not configured — nothing to watch
                state, err = "up", ""
            except Exception as exc:
                state, err = "down", str(exc)[:200]

            await r.set(key, state, ex=7 * 24 * 3600)

            if state == "down" and prev != "down":
                await tg.send_admin_alert(
                    f"🔴 <b>מנוע AI נפל: {name}</b>\n\n"
                    f"שגיאה: <code>{err}</code>\n\n"
                    f"<b>אבחון:</b> {_diagnose(err)}\n\n"
                    f"המערכת ממשיכה לעבוד עם שאר המנועים, אבל איכות הניתוח נפגעת "
                    f"עד שהמנוע יחזור."
                )
                logger.warning(f"[engine_health] {name} DOWN: {err}")
            elif state == "up" and prev == "down":
                await tg.send_admin_alert(f"🟢 <b>מנוע AI התאושש: {name}</b>\n\nחזר לפעול תקין.")
                logger.info(f"[engine_health] {name} recovered")
    except Exception as exc:
        logger.error(f"[engine_health] check failed: {exc}")
    finally:
        await r.aclose()


# ─── Scheduler factory ────────────────────────────────────────────────────────

async def _latest_spy() -> float | None:
    """SPY's latest close, for benchmarking alerts. None if unavailable."""
    try:
        from app.agents.technical.shadow_indicators import benchmark_closes
        series = await benchmark_closes("SPY")
        return float(series.iloc[-1]) if series is not None and len(series) else None
    except Exception:
        return None


async def record_alert_outcome(symbol: str, kind: str, signal: str, price,
                               recommendation_id=None, ta: dict | None = None) -> None:
    """Note an alert and its price, to be scored later. Never raises: losing
    a measurement must not cost anyone the alert itself.

    With `ta`, the alert also records the shadow indicators' readings, and
    every alert records the market regime and SPY, so the report can say
    whether the alert beat the market and which conditions would have
    improved it."""
    if not price:
        return
    try:
        from app.core.database import AsyncSessionLocal
        from app.db.models.alert_outcome import AlertOutcome
        from app.agents.technical.shadow_indicators import conditions

        context: dict = {}
        try:
            import redis.asyncio as aioredis
            from app.core.config import settings
            from app.services import market_regime as mr
            _r = aioredis.from_url(settings.REDIS_URL)
            try:
                state = await mr.current(_r)
            finally:
                await _r.aclose()
            if state:
                context["market_regime"] = state.get("regime")
        except Exception:
            pass
        if ta:
            context.update(conditions(ta.get("shadow")))
            # Whether the alert went against a clear trend, so that the
            # outcome report keeps measuring what the old gate used to block.
            trend = (ta.get("trend_warning") or {}).get("rule")
            context["against_trend"] = bool(trend)

        async with AsyncSessionLocal() as db:
            db.add(AlertOutcome(symbol=symbol, kind=kind, signal=signal,
                                price_at_alert=float(price),
                                recommendation_id=recommendation_id,
                                spy_at_alert=await _latest_spy(),
                                context=context or None))
            await db.commit()
    except Exception as exc:
        logger.warning(f"[outcomes] could not record {kind} alert for {symbol}: {exc}")


async def _requeue_for_reanalysis(r, symbol: str) -> None:
    """Put a symbol at the front of the analysis queue. While paid analyses
    are paused it simply waits there."""
    from app.workers.quarterly_scanner import REDIS_PREFIX, TTL_SECONDS

    pending = {p.decode() if isinstance(p, bytes) else p
               for p in await r.lrange(REDIS_PREFIX + "todo", 0, -1)}
    await r.srem(REDIS_PREFIX + "done", symbol)
    if symbol not in pending:
        await r.rpush(REDIS_PREFIX + "todo", symbol)  # rpop'd first
    if not await r.get(REDIS_PREFIX + "active"):
        await r.set(REDIS_PREFIX + "active", "1", ex=TTL_SECONDS)


async def check_recommendation_levels() -> dict:
    """Tell holders and watchers when a live recommendation's stop or target
    is reached at the close.

    Every recommendation carries a stop loss and a target, and nothing watched
    either. BMRN was bought on a recommendation with a $55 stop and fell from
    $64.84 to $56.22 in a month; had it closed at $54, nobody would have been
    told, and the card would still have shown a green BUY. A stop that nobody
    watches is decoration.

    Rules:
      * Judged on the price after the close, not intraday: a stop is a
        decision about where the stock settled, and a dip of a few minutes
        that recovers by the bell must not tell anyone to sell.
      * Once per recommendation per level. A stock that closes below its stop
        and back above it is NOT announced as a buy again — that is the
        whipsaw this replaces. The recommendation is queued for a fresh
        analysis instead, and a new BUY, if it comes, comes from that.
      * A broken stop marks the recommendation (Redis, see LEVEL_HIT_PREFIX):
        the card shows it, and no "entry point" alert is sent for it again.
    """
    from datetime import datetime, timezone, timedelta
    from sqlalchemy import select
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.db.models.asset import Asset
    from app.db.models.portfolio import Portfolio
    from app.db.models.watchlist import Watchlist
    from app.db.models.notification import NotificationType
    from app.db.models.recommendation import (
        Recommendation, RecommendationStatus, RecommendationType,
    )
    from app.services.notifications.service import NotificationService

    LONG = (RecommendationType.BUY, RecommendationType.STRONG_BUY)
    SHORT = (RecommendationType.SELL, RecommendationType.STRONG_SELL)
    now = datetime.now(timezone.utc)
    # The TA scan refreshes Asset.last_price every 30 minutes for every symbol
    # with a live recommendation. A price older than this is not "the close".
    fresh_after = now - timedelta(hours=3)

    async with AsyncSessionLocal() as db:
        rows = (await db.execute(
            select(Recommendation, Asset.last_price, Asset.updated_at, Asset.name)
            .join(Asset, Asset.id == Recommendation.asset_id)
            .where(
                Recommendation.status.in_([
                    RecommendationStatus.APPROVED,
                    RecommendationStatus.PRESENTED_TO_USER,
                    RecommendationStatus.ACTIONED,
                ]),
                Recommendation.recommendation_type.in_(LONG + SHORT),
            )
        )).all()

    r = aioredis.from_url(settings.REDIS_URL)
    sent = checked = stale = 0
    try:
        for rec, price, updated_at, name in rows:
            if not price:
                continue
            ts = updated_at if (updated_at is None or updated_at.tzinfo) else updated_at.replace(tzinfo=timezone.utc)
            if ts is None or ts < fresh_after:
                stale += 1
                continue
            checked += 1
            long = rec.recommendation_type in LONG

            hits = []
            if rec.stop_loss and (price < rec.stop_loss if long else price > rec.stop_loss):
                hits.append("STOP")
            if rec.target_price and (price >= rec.target_price if long else price <= rec.target_price):
                hits.append("TARGET")

            for kind in hits:
                key = f"{LEVEL_HIT_PREFIX}{rec.id}:{kind}"
                if not await r.set(key, _json_dumps({"price": price, "at": now.isoformat()}),
                                   ex=120 * 24 * 3600, nx=True):
                    continue  # already announced for this recommendation

                name_str = f" ({name})" if name else ""
                since = rec.created_at.strftime("%d/%m") if rec.created_at else ""
                entry = rec.current_price_at_recommendation
                entry_str = f", כניסה ${entry:.2f}" if entry else ""
                if kind == "STOP" and long:
                    title = (f"🛑 {rec.symbol}{name_str}: נסגרה מתחת לסטופ לוס ${rec.stop_loss:.2f} "
                             f"— מחיר סגירה ${price:.2f}. המלצת הקנייה (מ-{since}{entry_str}) כבר אינה בתוקף. "
                             f"שקול לצאת מהפוזיציה. המניה תנותח מחדש, ואם תחזור להיות קנייה — תישלח המלצה חדשה.")
                elif kind == "STOP":
                    title = (f"🛑 {rec.symbol}{name_str}: נסגרה מעל הסטופ ${rec.stop_loss:.2f} של המלצת המכירה "
                             f"— מחיר סגירה ${price:.2f}. ההמלצה (מ-{since}) כבר אינה בתוקף. "
                             f"המניה תנותח מחדש.")
                elif long:
                    title = (f"🎯 {rec.symbol}{name_str}: הגיעה ליעד ${rec.target_price:.2f} "
                             f"— מחיר סגירה ${price:.2f}. שקול לממש רווח, או לפחות להעלות את הסטופ לוס. "
                             f"המניה תנותח מחדש כדי לקבוע אם יש לה יעד חדש.")
                else:
                    title = (f"🎯 {rec.symbol}{name_str}: ירדה ליעד ${rec.target_price:.2f} של המלצת המכירה "
                             f"— מחיר סגירה ${price:.2f}. המניה תנותח מחדש.")

                from app.services.market_regime import context_line
                title += await context_line(r)

                async with AsyncSessionLocal() as db:
                    holders = {row[0] for row in (await db.execute(
                        select(Portfolio.user_id).where(
                            Portfolio.symbol == rec.symbol, Portfolio.quantity > 0).distinct()
                    )).all()}
                    watchers = {row[0] for row in (await db.execute(
                        select(Watchlist.user_id).where(
                            Watchlist.symbol == rec.symbol,
                            Watchlist.alert_on_technical_signal == True,
                        ).distinct()
                    )).all()}
                    svc = NotificationService()
                    for uid in holders | watchers:
                        await svc.send_notification(
                            user_id=uid, recommendation_id=rec.id,
                            internal_detail={"symbol": rec.symbol, "signal": kind,
                                             "current_price": price,
                                             "stop_loss": rec.stop_loss,
                                             "target_price": rec.target_price,
                                             "trigger": f"REC_{kind}"},
                            db=db, notification_type=NotificationType.ALERT, title=title,
                        )
                sent += 1
                await record_alert_outcome(rec.symbol, kind, f"{kind}_{'LONG' if long else 'SHORT'}",
                                           price, recommendation_id=rec.id)
                try:
                    await _requeue_for_reanalysis(r, rec.symbol)
                except Exception as exc:
                    logger.warning(f"[levels] requeue {rec.symbol} failed: {exc}")
                logger.info(f"[levels] {rec.symbol} #{rec.id} {kind} at ${price:.2f} "
                            f"→ {len(holders | watchers)} users")
    finally:
        await r.aclose()

    result = {"checked": checked, "stale_price": stale, "alerts": sent}
    logger.info(f"[levels] done: {result}")
    return result


def _json_dumps(v) -> str:
    import json
    return json.dumps(v)


async def job_check_recommendation_levels():
    try:
        await check_recommendation_levels()
    except Exception as exc:
        logger.error(f"[levels] failed: {exc}")


async def evaluate_market_regime() -> dict:
    """Read the market's regime after the close; on a confirmed change, tell
    every active user what changed and how it touches the stocks they follow.

    A change must show on CONFIRM_READINGS consecutive readings first, as stock
    signals must survive a scan: a market sitting on a threshold would
    otherwise flip the reading, and the users, back and forth. The first
    reading ever is a baseline and alerts nobody.
    """
    import json as _json
    from sqlalchemy import select
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.db.models.asset import Asset
    from app.db.models.notification import NotificationType
    from app.db.models.recommendation import Recommendation, RecommendationStatus
    from app.db.models.user import User
    from app.db.models.watchlist import Watchlist
    from app.services import market_regime as mr
    from app.services.notifications.service import NotificationService

    inputs = await mr.fetch_inputs()
    if inputs.get("spy") is None and inputs.get("VIXCLS") is None:
        return {"skipped": "no market data"}
    reading = mr.assess(inputs)
    now_iso = reading["as_of"]

    async def _save(committed: str, changed: bool = False) -> None:
        # The Market screen's history and charts. Never blocks the reading.
        try:
            from app.db.models.market_regime_reading import MarketRegimeReading
            async with AsyncSessionLocal() as _db:
                _db.add(MarketRegimeReading(reading=reading["regime"], committed=committed,
                                            changed=changed, score=reading["score"], data=reading))
                await _db.commit()
        except Exception as exc:
            logger.warning(f"[regime] could not save reading: {exc}")

    r = aioredis.from_url(settings.REDIS_URL)
    # Missing data scores as zero, so a FRED outage would read as a sudden
    # recovery and tell everyone the risk had passed. Too few inputs: keep the
    # reading for diagnostics, change nothing, tell nobody.
    if reading["inputs_available"] < 4:
        try:
            await r.set(mr.REDIS_KEY + ":latest", _json.dumps(reading), ex=14 * 24 * 3600)
        finally:
            await r.aclose()
        return {"skipped": "too few inputs", "available": reading["inputs_available"]}
    try:
        await r.set(mr.REDIS_KEY + ":latest", _json.dumps(reading), ex=14 * 24 * 3600)
        prev = await mr.current(r)
        if prev is None:
            reading["since"] = now_iso
            await r.set(mr.REDIS_KEY, _json.dumps(reading))
            await _save(reading["regime"])
            return {"baseline": reading["regime"], "score": reading["score"]}
        if reading["regime"] == prev.get("regime"):
            await r.delete(mr.PENDING_KEY)
            # Fresher reasons, same regime: the date it began is kept.
            reading["since"] = prev.get("since") or prev.get("as_of") or now_iso
            await r.set(mr.REDIS_KEY, _json.dumps(reading))
            await _save(reading["regime"])
            return {"regime": reading["regime"], "score": reading["score"], "changed": False}

        raw = await r.get(mr.PENDING_KEY)
        pending = _json.loads(raw) if raw else {}
        count = int(pending.get("count", 0)) + 1 if pending.get("regime") == reading["regime"] else 1
        if count < mr.CONFIRM_READINGS:
            await r.set(mr.PENDING_KEY, _json.dumps({"regime": reading["regime"], "count": count}),
                        ex=7 * 24 * 3600)
            await _save(prev["regime"])
            return {"regime": prev["regime"], "pending": reading["regime"], "count": count}

        await r.delete(mr.PENDING_KEY)
        reading["since"] = now_iso
        await r.set(mr.REDIS_KEY, _json.dumps(reading))
        await _save(reading["regime"], changed=True)
    finally:
        await r.aclose()

    old, new = prev["regime"], reading["regime"]
    order = [mr.HEALTHY, mr.CORRECTION, mr.STRESS]
    worse = order.index(new) > order.index(old)
    old_he, new_he, emoji = mr.LABELS[old][1], mr.LABELS[new][1], mr.LABELS[new][2]
    why = "; ".join(x["he"] for x in sorted(reading["reasons"], key=lambda x: -x["points"])[:3])

    async with AsyncSessionLocal() as db:
        users = (await db.execute(select(User.id).where(
            User.is_active == True, User.notify_market_regime == True))).scalars().all()
        follows = (await db.execute(select(Watchlist.user_id, Watchlist.symbol))).all()
        symbols = {s for _, s in follows}
        assets = {a.symbol: a for a in (await db.execute(
            select(Asset).where(Asset.symbol.in_(symbols)))).scalars().all()} if symbols else {}
        stops = {sym: stop for sym, stop in (await db.execute(
            select(Recommendation.symbol, Recommendation.stop_loss).where(
                Recommendation.symbol.in_(symbols),
                Recommendation.status.in_([RecommendationStatus.APPROVED,
                                           RecommendationStatus.PRESENTED_TO_USER,
                                           RecommendationStatus.ACTIONED]))
        )).all() if stop} if symbols else {}

    by_user: dict = {}
    for uid, sym in follows:
        by_user.setdefault(uid, []).append(sym)

    svc = NotificationService()
    sent = 0
    async with AsyncSessionLocal() as db:
        for uid in users:
            mine = by_user.get(uid, [])
            near_stop, volatile = [], []
            for sym in mine:
                a = assets.get(sym)
                price = a.last_price if a else None
                stop = stops.get(sym)
                if price and stop and 0 <= (price - stop) / price * 100 < 3:
                    near_stop.append(sym)
                if a and a.beta and a.beta > 1.3:
                    volatile.append(sym)
            if worse:
                personal = ""
                if mine:
                    parts = []
                    if near_stop:
                        parts.append(f"קרובות לסטופ (פחות מ-3%): {', '.join(near_stop)}")
                    if volatile:
                        parts.append(f"תנודתיות גבוהה, שבדרך כלל נפגעות יותר בירידות: {', '.join(volatile)}")
                    personal = (f" מתוך {len(mine)} המניות שאתה עוקב אחריהן — " + "; ".join(parts) + "."
                                if parts else
                                f" אף אחת מ-{len(mine)} המניות שאתה עוקב אחריהן אינה קרובה לסטופ.")
                title = (f"{emoji} מצב השוק השתנה — היה: {old_he}, עכשיו: {new_he}. "
                         f"הסיבות: {why}.{personal} "
                         f"זו אינה המלצה למכור: זהו מידע על רמת הסיכון. מה שקובע אם להמשיך "
                         f"להחזיק מניה הוא הסטופ שלה.")
            else:
                title = (f"{emoji} מצב השוק השתפר — היה: {old_he}, עכשיו: {new_he}. "
                         f"הסיכון הכללי בשוק ירד" + (f" ({why})" if why else "") + ".")
            try:
                await svc.send_notification(
                    user_id=uid, recommendation_id=None,
                    internal_detail={"trigger": "MARKET_REGIME", "regime": new,
                                     "previous_regime": old, "score": reading["score"]},
                    db=db, notification_type=NotificationType.RISK_WARNING if worse
                    else NotificationType.ALERT,
                    title=title,
                )
                sent += 1
            except Exception as exc:
                logger.warning(f"[regime] notify {uid} failed: {exc}")

    # Measured like any alert: a worse regime was right if SPY then fell.
    await record_alert_outcome("SPY", "MARKET", f"MARKET_{new}", inputs.get("spy"))
    logger.info(f"[regime] {old} -> {new} (score {reading['score']}) → {sent} users")
    return {"regime": new, "previous": old, "changed": True, "notified": sent}


async def baseline_market_regime_once() -> None:
    """Take the first market reading at start-up rather than waiting for the
    next weekday close, so the regime is known from the first day. Only when
    no reading exists: a restart must not count as a confirming reading."""
    try:
        import redis.asyncio as aioredis
        from app.core.config import settings
        from app.services import market_regime as mr

        r = aioredis.from_url(settings.REDIS_URL)
        try:
            exists = await r.exists(mr.REDIS_KEY)
        finally:
            await r.aclose()
        if not exists:
            logger.info(f"[regime] baseline: {await evaluate_market_regime()}")
        else:
            # A reading made by older code (no global layer) is refreshed now.
            r2 = aioredis.from_url(settings.REDIS_URL)
            try:
                result = await mr.refresh_outdated_reading(r2)
            finally:
                await r2.aclose()
            if result:
                logger.info(f"[regime] outdated reading: {result}")
    except Exception as exc:
        logger.warning(f"[regime] baseline failed: {exc}")


async def job_evaluate_market_regime():
    try:
        result = await evaluate_market_regime()
        logger.info(f"[regime] {result}")
    except Exception as exc:
        logger.error(f"[regime] failed: {exc}")


async def evaluate_alert_outcomes() -> dict:
    """Fill in the price a week and a month after each alert, from the
    prices the TA scan keeps current."""
    from datetime import datetime, timezone, timedelta
    from sqlalchemy import select, or_
    from app.core.database import AsyncSessionLocal
    from app.db.models.alert_outcome import AlertOutcome
    from app.db.models.asset import Asset

    now = datetime.now(timezone.utc)
    filled = 0
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(
            select(AlertOutcome).where(
                or_(
                    (AlertOutcome.price_1w.is_(None)) & (AlertOutcome.created_at <= now - timedelta(days=7)),
                    (AlertOutcome.price_1m.is_(None)) & (AlertOutcome.created_at <= now - timedelta(days=28)),
                )
            )
        )).scalars().all()
        if not rows:
            return {"filled": 0}
        prices = {s: p for s, p in (await db.execute(
            select(Asset.symbol, Asset.last_price).where(
                Asset.symbol.in_({o.symbol for o in rows}))
        )).all() if p}
        if "SPY" not in prices and any(o.symbol == "SPY" for o in rows):
            # Market-regime alerts are scored on SPY, which need not be an
            # asset the scans keep priced.
            from app.services.performance_service import spy_closes
            spy = await spy_closes()
            if spy:
                prices["SPY"] = spy[max(spy)]
        spy_now = await _latest_spy()
        for o in rows:
            p = prices.get(o.symbol)
            if not p:
                continue
            created = o.created_at if o.created_at.tzinfo else o.created_at.replace(tzinfo=timezone.utc)
            if o.price_1w is None and created <= now - timedelta(days=7):
                o.price_1w = p
                o.spy_1w = spy_now if o.spy_at_alert else None
                filled += 1
            if o.price_1m is None and created <= now - timedelta(days=28):
                o.price_1m = p
                o.spy_1m = spy_now if o.spy_at_alert else None
                filled += 1
        await db.commit()
    return {"filled": filled}


async def job_evaluate_alert_outcomes():
    try:
        result = await evaluate_alert_outcomes()
        logger.info(f"[outcomes] {result}")
    except Exception as exc:
        logger.error(f"[outcomes] evaluation failed: {exc}")


def create_scheduler(sync_db_url: str) -> AsyncIOScheduler:
    """
    Build an AsyncIOScheduler with a PostgreSQL job store.
    NOTE: must only be started in ONE worker process — the caller (main.py
    lifespan) enforces this with a PostgreSQL advisory lock.
    """
    jobstore = SQLAlchemyJobStore(url=sync_db_url)

    scheduler = AsyncIOScheduler(
        jobstores={"default": jobstore},
        job_defaults={
            "coalesce": True,       # collapse missed fire into one run
            "max_instances": 1,     # never run same job twice in parallel
            "misfire_grace_time": 3600,  # if server was down, still run within 1h
        },
        timezone="Asia/Jerusalem",
    )

    # Weekly universe refresh — Sunday 07:00 IL
    scheduler.add_job(
        job_load_universe,
        CronTrigger(day_of_week="sun", hour=7, minute=0, timezone="Asia/Jerusalem"),
        id="scheduled_load_universe",
        replace_existing=True,
    )

    # SEC issuer identifiers — Sunday 07:20 IL, between the universe refresh
    # and the beta backfill. New index members arrive without a CIK, and
    # without one they can never be recognised as a sibling listing.
    scheduler.add_job(
        job_backfill_ciks,
        CronTrigger(day_of_week="sun", hour=7, minute=20, timezone="Asia/Jerusalem"),
        id="scheduled_cik_backfill",
        replace_existing=True,
    )

    # Volatility backfill — Sunday 07:40 IL, right after the universe refresh
    # brings in new symbols. Measures beta for any stock that has never had it
    # measured, so the card's volatility band and the user's allows_volatile
    # setting work on the whole universe instead of only on stocks the pipeline
    # happened to re-analyse.
    scheduler.add_job(
        job_backfill_beta,
        CronTrigger(day_of_week="sun", hour=7, minute=40, timezone="Asia/Jerusalem"),
        id="scheduled_beta_backfill",
        replace_existing=True,
    )

    # Stale recommendations — 06:00 IL daily, independent of any scan.
    scheduler.add_job(
        job_retire_stale_recommendations,
        CronTrigger(hour=6, minute=0, timezone="Asia/Jerusalem"),
        id="scheduled_stale_recommendations",
        replace_existing=True,
    )

    # Stop / target check — weekdays 16:45 New York, after the close and after
    # the TA scan has refreshed every live recommendation's price with it.
    scheduler.add_job(
        job_check_recommendation_levels,
        CronTrigger(day_of_week="mon-fri", hour=16, minute=45, timezone="America/New_York"),
        id="scheduled_rec_levels",
        replace_existing=True,
    )

    # Market regime — weekdays 17:30 New York, after the close; FRED's daily
    # series (VIX, credit spreads) update for the previous day by then.
    scheduler.add_job(
        job_evaluate_market_regime,
        CronTrigger(day_of_week="mon-fri", hour=17, minute=30, timezone="America/New_York"),
        id="scheduled_market_regime",
        replace_existing=True,
    )

    # Alert outcomes — weekdays 17:15 New York, on the same closing prices.
    scheduler.add_job(
        job_evaluate_alert_outcomes,
        CronTrigger(day_of_week="mon-fri", hour=17, minute=15, timezone="America/New_York"),
        id="scheduled_alert_outcomes",
        replace_existing=True,
    )

    # Daily pre-screener — 08:00 IL: momentum-score the universe, refresh the
    # active pool (top 80 LONG + 20 SHORT) that ta_scan and full_scan work on.
    scheduler.add_job(
        job_run_prescreener,
        # Tuesday, the day before the weekly scan. The pool has exactly one
        # scheduled consumer — that scan — so re-ranking daily churned the list
        # for six days that nobody read, and that churn was what forced the
        # sticky window in the first place: a stock could enter on Monday and
        # be dropped on Tuesday without ever being analysed. Ranking once,
        # immediately before it is used, removes the noise at its source.
        CronTrigger(day_of_week="tue", hour=8, minute=0, timezone="Asia/Jerusalem"),
        id="scheduled_prescreener",
        replace_existing=True,
    )

    # Weekly active-pool scan — every Wednesday 09:00 IL
    # Runs full Claude AI pipeline on all ~100 active pool stocks so recommendations
    # stay fresh between quarterly earnings seasons (events, rate changes, geopolitics).
    scheduler.add_job(
        job_run_full_scan,
        CronTrigger(day_of_week="wed", hour=9, minute=0, timezone="Asia/Jerusalem"),
        id="scheduled_weekly_full_scan",
        replace_existing=True,
    )

    # Daily earnings check — 07:30 IL (only fires during 4 earnings seasons)
    from app.workers.earnings_watcher import job_earnings_queue_check
    scheduler.add_job(
        job_earnings_queue_check,
        CronTrigger(hour=7, minute=30, timezone="Asia/Jerusalem"),
        id="scheduled_earnings_watcher",
        replace_existing=True,
    )

    # Heads-up before a followed stock reports — runs after the watcher so the
    # calendar it reads is the one just refreshed.
    scheduler.add_job(
        job_earnings_reminders,
        CronTrigger(hour=7, minute=45, timezone="Asia/Jerusalem"),
        id="scheduled_earnings_reminders",
        replace_existing=True,
    )

    # Technical analysis scan — every 30 minutes (free: pandas-ta + yfinance, no Claude)
    #
    # next_run_time pulls the first pass forward to startup. An interval
    # trigger otherwise schedules its first run one full interval out, so
    # every restart bought another 30 minutes of silence — and a day with
    # several deploys could reset that window before the scan ever ran, which
    # is exactly how the panel came to say "no completed pass recorded" while
    # the job was configured correctly and the process was healthy. This is
    # the one job holders depend on for alerts; it should not wait for
    # permission to start.
    from datetime import datetime as _dt
    scheduler.add_job(
        job_daily_ta_scan,
        "interval",
        minutes=30,
        next_run_time=_dt.now(),
        id="scheduled_ta_scan",
        replace_existing=True,
    )

    # News & social watcher — every 30 minutes
    from app.workers.news_watcher import job_watch_news
    scheduler.add_job(
        job_watch_news,
        "interval",
        minutes=30,
        id="scheduled_news_watcher",
        replace_existing=True,
    )

    # Quarterly scan batch — 12:00 IL, every day (exits immediately if no scan active)
    from app.workers.quarterly_scanner import job_quarterly_scan_batch
    scheduler.add_job(
        job_quarterly_scan_batch,
        CronTrigger(hour=12, minute=0, timezone="Asia/Jerusalem"),
        id="scheduled_quarterly_scan_batch",
        replace_existing=True,
    )

    # Recovery pass — every 3 hours. The daily batch is a single shot: an
    # outage at 12:00 (Claude out of credits, market data down) halted it and
    # nothing tried again until noon the following day, so topping the account
    # up an hour later changed nothing and the whole day's analyses were lost.
    # The batch already exits immediately unless a sweep is active, the engine
    # and data are healthy, and budget remains — so this cannot double-spend:
    # the daily budget stays the binding limit, it just stops being forfeited.
    scheduler.add_job(
        job_quarterly_scan_batch,
        "interval",
        hours=3,
        id="scheduled_quarterly_recovery",
        replace_existing=True,
    )

    # Digest sender — every 30 min, batches external alerts for digest-mode users
    scheduler.add_job(
        job_send_digests,
        "interval",
        minutes=30,
        id="scheduled_digest_sender",
        replace_existing=True,
    )

    # Performance outcome tracking — daily 02:00 IL (off-hours, low impact)
    scheduler.add_job(
        job_track_outcomes,
        CronTrigger(hour=2, minute=0, timezone="Asia/Jerusalem"),
        id="scheduled_track_outcomes",
        replace_existing=True,
    )

    # Watchlist price alert check — every 10 minutes during market hours
    scheduler.add_job(
        job_check_price_alerts,
        "interval",
        minutes=10,
        id="scheduled_price_alerts",
        replace_existing=True,
    )

    # Daily portfolio snapshot — 18:00 IL (after US market close)
    scheduler.add_job(
        job_portfolio_snapshot,
        CronTrigger(hour=18, minute=0, timezone="Asia/Jerusalem"),
        id="scheduled_portfolio_snapshot",
        replace_existing=True,
    )

    # Personal Telegram linking — poll the bot for /start codes
    scheduler.add_job(
        job_poll_telegram_links,
        "interval",
        seconds=30,
        id="scheduled_telegram_link_poll",
        replace_existing=True,
    )

    # AI engine health check — every 6h, admin alert on down/recovery
    scheduler.add_job(
        job_engine_health_check,
        "interval",
        hours=6,
        id="scheduled_engine_health",
        replace_existing=True,
    )

    # Free system checks — no paid calls. The watchdog alerts the admin when
    # the technical scan, the market regime or alert delivery stops working,
    # and before the analysis pause expires; the morning status message means
    # a quiet admin channel is never the only signal that all is well.
    from app.workers.system_health import job_daily_status, job_system_watchdog
    scheduler.add_job(
        job_system_watchdog,
        "interval",
        minutes=30,
        id="scheduled_system_watchdog",
        replace_existing=True,
    )
    # Morning brief — hourly; each run sends to the languages whose zone is
    # at 08:00 on a Tuesday-to-Saturday morning (see morning_brief.py).
    from app.workers.morning_brief import job_morning_brief
    scheduler.add_job(
        job_morning_brief,
        CronTrigger(minute=2),
        id="scheduled_morning_brief",
        replace_existing=True,
    )
    scheduler.add_job(
        job_daily_status,
        CronTrigger(hour=8, minute=13, timezone="Asia/Jerusalem"),
        id="scheduled_daily_status",
        replace_existing=True,
    )

    return scheduler

async def job_backfill_ciks():
    """Fill in the SEC issuer identifier for any asset missing it.

    Nothing downstream works without this: share-class grouping is keyed on
    CIK, so until it is populated GOOGL and GOOG remain two unrelated
    companies and the card says nothing. That silence is the safe failure —
    no CIK means no grouping, never a guessed one.

    Only missing values are written, so this never overwrites a correction.
    """
    from app.core.database import AsyncSessionLocal
    from app.services.share_classes.service import backfill_ciks

    try:
        async with AsyncSessionLocal() as db:
            result = await backfill_ciks(db)
        logger.info(f"[cik_backfill] {result}")
    except Exception as e:
        # Never fatal. A failed backfill leaves the previous state intact and
        # the next run tries again; the only cost is that share-class notes
        # stay hidden for another week.
        logger.warning(f"[cik_backfill] failed: {e}")


# Every job id the CURRENT code registers. Anything else found in the
# PostgreSQL job store is a leftover from an older code version — the store
# survives deploys, so renamed/removed jobs keep firing forever otherwise
# (a stale daily-09:00 full scan haunted us exactly this way).
KNOWN_JOB_IDS = {
    "scheduled_load_universe",
    "scheduled_cik_backfill",
    "scheduled_beta_backfill",
    "scheduled_stale_recommendations",
    "scheduled_rec_levels",
    "scheduled_alert_outcomes",
    "scheduled_market_regime",
    "scheduled_prescreener",
    "scheduled_weekly_full_scan",
    "scheduled_earnings_watcher",
    "scheduled_earnings_reminders",
    "scheduled_ta_scan",
    "scheduled_news_watcher",
    "scheduled_quarterly_scan_batch",
    "scheduled_quarterly_recovery",
    "scheduled_digest_sender",
    "scheduled_track_outcomes",
    "scheduled_price_alerts",
    "scheduled_portfolio_snapshot",
    "scheduled_telegram_link_poll",
    "scheduled_engine_health",
    "scheduled_system_watchdog",
    "scheduled_daily_status",
    "scheduled_morning_brief",
}


def remove_stale_jobs(scheduler: AsyncIOScheduler) -> list[str]:
    """Purge job-store entries that the current code no longer defines.
    Call right after scheduler.start(). Returns the removed job ids."""
    removed: list[str] = []
    try:
        for job in scheduler.get_jobs():
            if job.id not in KNOWN_JOB_IDS:
                scheduler.remove_job(job.id)
                removed.append(job.id)
                logger.warning(f"[scheduler] removed STALE job from store: {job.id} (trigger={job.trigger})")
    except Exception as exc:
        logger.error(f"[scheduler] stale-job cleanup failed: {exc}")
    return removed


async def dedupe_live_recommendations() -> int:
    """
    One-shot maintenance (called at startup by the scheduler-lock winner):
    keep only the NEWEST live (APPROVED/PRESENTED) recommendation per symbol,
    dismiss the rest. Cleans up duplicates created by pre-fix parallel
    schedulers. Idempotent — safe to run on every boot.
    """
    from sqlalchemy import select, update
    from app.core.database import AsyncSessionLocal
    from app.db.models.recommendation import Recommendation, RecommendationStatus

    live = [
        RecommendationStatus.APPROVED,
        RecommendationStatus.PRESENTED_TO_USER,
        RecommendationStatus.ACTIONED,
    ]
    dismissed = 0
    try:
        async with AsyncSessionLocal() as db:
            rows = await db.execute(
                select(Recommendation.id, Recommendation.symbol)
                .where(Recommendation.status.in_(live))
                .order_by(Recommendation.symbol, Recommendation.created_at.desc())
            )
            keep_seen: set[str] = set()
            to_dismiss: list[int] = []
            for rec_id, symbol in rows.all():
                if symbol in keep_seen:
                    to_dismiss.append(rec_id)
                else:
                    keep_seen.add(symbol)
            if to_dismiss:
                await db.execute(
                    update(Recommendation)
                    .where(Recommendation.id.in_(to_dismiss))
                    .values(status=RecommendationStatus.DISMISSED)
                )
                await db.commit()
                dismissed = len(to_dismiss)
                logger.info(f"[maintenance] dismissed {dismissed} duplicate live recommendations")
    except Exception as exc:
        logger.error(f"[maintenance] recommendation dedup failed: {exc}")
    return dismissed


async def restore_actioned_recommendations() -> int:
    """
    One-shot repair (startup): the old UI auto-dismissed a recommendation the
    moment the user recorded a BUY on it — hiding the analysis for a stock
    they now hold. Restore such recs to ACTIONED so they reappear in the feed.
    Identified precisely: DISMISSED recs referenced by an EXECUTED BUY order.
    """
    from sqlalchemy import select, update
    from app.core.database import AsyncSessionLocal
    from app.db.models.recommendation import Recommendation, RecommendationStatus
    from app.db.models.order import Order, OrderType, OrderStatus

    try:
        async with AsyncSessionLocal() as db:
            rows = await db.execute(
                select(Order.recommendation_id).where(
                    Order.recommendation_id.is_not(None),
                    Order.order_type == OrderType.BUY,
                    Order.status == OrderStatus.EXECUTED,
                ).distinct()
            )
            rec_ids = [r[0] for r in rows.all()]
            if not rec_ids:
                return 0
            result = await db.execute(
                update(Recommendation)
                .where(
                    Recommendation.id.in_(rec_ids),
                    Recommendation.status == RecommendationStatus.DISMISSED,
                )
                .values(status=RecommendationStatus.ACTIONED)
            )
            await db.commit()
            restored = result.rowcount or 0
            if restored:
                logger.info(f"[maintenance] restored {restored} bought-then-hidden recommendations to ACTIONED")
            return restored
    except Exception as exc:
        logger.error(f"[maintenance] restore_actioned failed: {exc}")
        return 0


async def restore_paused_expiries() -> int:
    """
    One-shot repair (startup): until abc1127 the daily stale sweep kept
    retiring recommendations at 45 days while analyses were paused, so no
    re-validation was ever attempted and the feed lost a card a day — GOOGL
    among them. Restore those to APPROVED.

    Identified as: DISMISSED, created 45–75 days ago (a pause lasts at most
    30 days), and still the newest recommendation of any status for its
    symbol — a superseded or rejected one always has a newer row, so only
    expiry (or the user's own dismiss, which leaves no different trace)
    matches. Runs once, guarded by a Redis flag, and only while paused: once
    analyses resume, the sweep re-validates these properly.
    """
    from datetime import datetime, timezone, timedelta
    from sqlalchemy import select, update, exists
    from sqlalchemy.orm import aliased
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.db.models.recommendation import Recommendation, RecommendationStatus
    from app.workers.cost_guard import is_analysis_paused

    flag = "investment_ai:maintenance:restore_paused_expiries:v1"
    if not await is_analysis_paused():
        return 0
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        if not await r.set(flag, "1", nx=True):
            return 0
        try:
            now = datetime.now(timezone.utc)
            newer = aliased(Recommendation)
            async with AsyncSessionLocal() as db:
                result = await db.execute(
                    update(Recommendation)
                    .where(
                        Recommendation.status == RecommendationStatus.DISMISSED,
                        Recommendation.created_at < now - timedelta(days=45),
                        Recommendation.created_at >= now - timedelta(days=75),
                        ~exists().where(
                            newer.symbol == Recommendation.symbol,
                            newer.created_at > Recommendation.created_at,
                        ),
                    )
                    .values(status=RecommendationStatus.APPROVED)
                    .execution_options(synchronize_session=False)
                )
                await db.commit()
                restored = result.rowcount or 0
            logger.info(f"[maintenance] restored {restored} recommendations retired during the analysis pause")
            # Kept as the flag's value so the alert-state panel can show
            # whether this ran, when, and what it brought back.
            import json as _json
            await r.set(flag, _json.dumps({"ran_at": now.isoformat(), "restored": restored}))
            return restored
        except Exception:
            await r.delete(flag)  # let the next boot try again
            raise
    except Exception as exc:
        logger.error(f"[maintenance] restore_paused_expiries failed: {exc}")
        return 0
    finally:
        await r.aclose()


async def measure_day30_outcomes() -> dict:
    """Nightly and at startup: the day-30 result of every call that has none."""
    from app.core.database import AsyncSessionLocal
    from app.services.performance_service import measure_day30

    try:
        async with AsyncSessionLocal() as db:
            result = await measure_day30(db)
            await db.commit()
        logger.info(f"[day30] {result}")
        return result
    except Exception as exc:
        logger.error(f"[day30] failed: {exc}")
        return {"error": str(exc)}


async def fill_missing_names() -> dict:
    """Startup: give followed and recommended stocks saved under their ticker
    a company name (SPCX was shown and announced as just "SPCX")."""
    from sqlalchemy import select
    from app.core.database import AsyncSessionLocal
    from app.db.models.asset import Asset
    from app.db.models.recommendation import Recommendation
    from app.db.models.watchlist import Watchlist
    from app.services.market_data.alpaca_service import get_alpaca_service

    filled = 0
    try:
        async with AsyncSessionLocal() as db:
            rows = (await db.execute(select(Asset).where(
                Asset.name == Asset.symbol,
                Asset.symbol.in_(select(Watchlist.symbol)) | Asset.symbol.in_(select(Recommendation.symbol)),
            ).limit(50))).scalars().all()
            for a in rows:
                if a.symbol.endswith(".TA"):
                    continue
                name = await get_alpaca_service().get_company_name(a.symbol)
                if name and name.upper() != a.symbol:
                    a.name = name[:255]
                    filled += 1
            await db.commit()
        if filled:
            logger.info(f"[maintenance] filled {filled} missing company names")
    except Exception as exc:
        logger.error(f"[maintenance] fill_missing_names failed: {exc}")
    return {"filled": filled}


async def recompute_vs_market_once() -> dict:
    """One-shot (startup): re-measure every tracked recommendation's "vs S&P
    500" against what SPY actually did, replacing the prorated-10%-a-year
    figure. Guarded by a Redis flag; the flag is left unset when SPY's
    history cannot be fetched, so the next boot tries again."""
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.services.performance_service import recompute_vs_market

    flag = "investment_ai:maintenance:recompute_vs_market:v1"
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        if await r.get(flag):
            return {"skipped": "already done"}
        async with AsyncSessionLocal() as db:
            result = await recompute_vs_market(db)
            await db.commit()
        if result.get("updated"):
            import json as _json
            await r.set(flag, _json.dumps(result))
        logger.info(f"[maintenance] vs-market recompute: {result}")
        return result
    except Exception as exc:
        logger.error(f"[maintenance] vs-market recompute failed: {exc}")
        return {"error": str(exc)}
    finally:
        await r.aclose()


async def job_send_digests():
    """
    Every 30 min — for users in digest mode (EVERY_4_HOURS / DAILY), send one
    generic external summary if new notifications accumulated since the last
    digest and the window has elapsed. Inbox rows are always real-time; this
    only batches the external push/SMS/email pings.
    """
    from datetime import datetime, timezone, timedelta
    from sqlalchemy import select, func
    from app.core.database import AsyncSessionLocal
    from app.db.models.user import User
    from app.db.models.notification import Notification
    from app.services.notifications.service import get_notification_service

    WINDOWS = {"EVERY_4_HOURS": timedelta(hours=4), "DAILY": timedelta(hours=24)}
    now = datetime.now(timezone.utc)
    svc = get_notification_service()
    sent = 0
    try:
        async with AsyncSessionLocal() as db:
            rows = await db.execute(
                select(User).where(User.is_active == True, User.alert_frequency.in_(list(WINDOWS)))
            )
            users = rows.scalars().all()

            for user in users:
                window = WINDOWS[user.alert_frequency]
                since = user.last_digest_sent_at or (now - window)
                if user.last_digest_sent_at and now - user.last_digest_sent_at < window:
                    continue

                count_row = await db.execute(
                    select(func.count(Notification.id)).where(
                        Notification.user_id == user.id,
                        Notification.sent_at > since,
                    )
                )
                pending = count_row.scalar() or 0
                if pending == 0:
                    continue

                channels = await svc.send_digest(user, pending)
                user.last_digest_sent_at = now
                sent += 1
                logger.info(f"[digest] user={user.id} pending={pending} channels={channels}")

            await db.commit()
        if sent:
            logger.info(f"[digest] done: {sent} digests sent")
    except Exception as exc:
        logger.error(f"[digest] failed: {exc}")


async def job_track_outcomes():
    """Daily 02:00 IL — track WIN/LOSS/NEUTRAL outcomes for recommendations ≥30 days old."""
    from app.core.database import AsyncSessionLocal
    from app.services.performance_service import get_performance_service

    logger.info("[scheduler] track_outcomes started")
    try:
        svc = get_performance_service()
        async with AsyncSessionLocal() as db:
            result = await svc.track_pending_outcomes(db)
            await db.commit()
        logger.info(f"[scheduler] track_outcomes done: {result}")
        await measure_day30_outcomes()
    except Exception as exc:
        logger.error(f"[scheduler] track_outcomes failed: {exc}")


async def job_earnings_reminders():
    """Daily — warn holders and watchers that a stock they follow reports soon.

    The quarterly report is the event most likely to invalidate the thesis
    someone is holding on, and until now nobody was told it was coming: the
    first they heard was the revised recommendation a day AFTER the numbers
    landed. A day's notice is the difference between deciding and reacting.

    Fetches the calendar once for every followed symbol rather than once per
    user, and remembers what it has already sent so a two-day window does not
    become two identical alerts.
    """
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.db.models.portfolio import Portfolio
    from app.db.models.watchlist import Watchlist
    from app.db.models.notification import NotificationType
    from app.services.notifications.service import NotificationService
    from app.workers.earnings_watcher import _finnhub_upcoming
    from sqlalchemy import select
    from datetime import date as _date, datetime as _dt, timedelta as _td, timezone as _tz
    import redis.asyncio as aioredis

    DAYS_AHEAD = 2  # alert on the report and the day before it

    try:
        async with AsyncSessionLocal() as db:
            held = await db.execute(
                select(Portfolio.symbol, Portfolio.user_id).where(Portfolio.quantity > 0)
            )
            watched = await db.execute(
                select(Watchlist.symbol, Watchlist.user_id).where(
                    Watchlist.alert_on_technical_signal == True
                )
            )
            followers: dict = {}
            for sym, uid in list(held.all()) + list(watched.all()):
                followers.setdefault(sym, set()).add(uid)

        if not followers:
            return

        upcoming = await _finnhub_upcoming(set(followers.keys()), days_ahead=DAYS_AHEAD + 1)
        if not upcoming:
            logger.info("[earnings_reminder] no followed stock reports in the next few days")
            return

        today = _dt.now(_tz.utc).date()
        r = aioredis.from_url(settings.REDIS_URL)
        sent = 0
        try:
            for symbol, date_str in upcoming.items():
                try:
                    report_date = _date.fromisoformat(date_str)
                except ValueError:
                    continue
                days_until = (report_date - today).days
                if not 0 <= days_until <= DAYS_AHEAD:
                    continue

                when = ("היום אחרי סגירת המסחר" if days_until == 0
                        else "מחר" if days_until == 1
                        else f"בעוד {days_until} ימים")
                title = (
                    f"📅 {symbol}: דוח כספי {when} ({date_str})\n"
                    f"זה האירוע שהכי עשוי לשנות את ההמלצה על המניה. "
                    f"המערכת תנתח אותה מחדש מיד עם פרסום התוצאות."
                )
                from app.services.market_regime import context_line
                title += await context_line(r)

                for uid in followers.get(symbol, ()):
                    # One reminder per user per symbol per report date.
                    key = f"investment_ai:earnings_reminder:{uid}:{symbol}:{date_str}"
                    if await r.get(key):
                        continue
                    await r.set(key, "1", ex=14 * 24 * 3600)
                    async with AsyncSessionLocal() as db:
                        await NotificationService().send_notification(
                            user_id=uid, recommendation_id=None,
                            internal_detail={"symbol": symbol, "signal": "EARNINGS_SOON",
                                             "earnings_date": date_str,
                                             "days_until": days_until,
                                             "trigger": "EARNINGS_REMINDER"},
                            db=db, notification_type=NotificationType.ALERT, title=title,
                        )
                    sent += 1
        finally:
            await r.aclose()

        logger.info(f"[earnings_reminder] sent {sent} reminders")
    except Exception as exc:
        logger.error(f"[earnings_reminder] failed: {exc}")


async def job_check_price_alerts():
    """Every 10 min — check watchlist price alerts, notify users on trigger."""
    from app.core.database import AsyncSessionLocal
    from app.services.performance_service import get_performance_service

    try:
        svc = get_performance_service()
        async with AsyncSessionLocal() as db:
            result = await svc.check_price_alerts(db)
            await db.commit()
        if result and result.get("triggered", 0) > 0:
            logger.info(f"[scheduler] price_alerts: {result['triggered']} triggered")
    except Exception as exc:
        logger.error(f"[scheduler] price_alerts failed: {exc}")


async def job_portfolio_snapshot():
    """Daily 18:00 IL — snapshot all user portfolio values for historical chart."""
    from app.core.database import AsyncSessionLocal
    from app.services.performance_service import get_performance_service

    try:
        svc = get_performance_service()
        async with AsyncSessionLocal() as db:
            result = await svc.take_portfolio_snapshot(db)
            await db.commit()
        logger.info(f"[scheduler] portfolio_snapshot done: {result}")
    except Exception as exc:
        logger.error(f"[scheduler] portfolio_snapshot failed: {exc}")
