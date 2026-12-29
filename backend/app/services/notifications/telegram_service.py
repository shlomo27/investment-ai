"""
Telegram Bot Notification Service
Sends investment alerts to a configured Telegram chat.
"""
import httpx
from typing import Optional
import structlog

from app.core.config import settings

logger = structlog.get_logger(__name__)


class TelegramService:
    BASE_URL = "https://api.telegram.org"

    def __init__(self):
        self._bot_token = settings.TELEGRAM_BOT_TOKEN
        self._chat_id = settings.TELEGRAM_CHAT_ID

    def is_configured(self) -> bool:
        return bool(
            self._bot_token
            and self._chat_id
            and not self._bot_token.startswith("your_")
        )

    async def send_message(self, text: str, parse_mode: str = "HTML",
                           chat_id: Optional[str] = None, preview: bool = True) -> bool:
        """`preview`: whether a link in it is shown with the page's picture."""
        target = chat_id or self._chat_id
        if not (self._bot_token and not self._bot_token.startswith("your_") and target):
            logger.debug("Telegram skipped — not configured")
            return False
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.post(
                    f"{self.BASE_URL}/bot{self._bot_token}/sendMessage",
                    json={
                        "chat_id": target,
                        "text": text,
                        "parse_mode": parse_mode,
                        **({} if preview else {"link_preview_options": {"is_disabled": True}}),
                    },
                )
                if resp.status_code == 200:
                    logger.debug("Telegram message sent")
                    return True
                logger.warning("Telegram send failed", status=resp.status_code)
                return False
        except Exception as e:
            logger.warning("Telegram notification failed", error=str(e))
            return False

    async def send_admin_alert(self, text: str, dedup_hours: int = 6) -> bool:
        """Send an operational alert to the ADMIN channel (not the public one).
        Falls back to the public channel if no admin chat id is configured.

        Identical alerts are suppressed for dedup_hours. An outage that lasts a
        day — Claude out of credits, a provider down — is re-detected on every
        scheduled run, and each detection sent the same message again: the same
        five paragraphs every thirty minutes, until the channel was unreadable
        and the alert that actually mattered was buried among its own repeats.
        Pass dedup_hours=0 for an alert that must always go out.
        """
        admin_chat = settings.TELEGRAM_ADMIN_CHAT_ID or self._chat_id

        if dedup_hours > 0:
            import hashlib

            key = ("investment_ai:admin_alert_sent:"
                   + hashlib.sha256(text.encode("utf-8")).hexdigest()[:32])
            try:
                import redis.asyncio as aioredis

                client = aioredis.from_url(settings.REDIS_URL)
                try:
                    # SET NX: only the first sender in the window wins.
                    fresh = await client.set(key, "1", ex=dedup_hours * 3600, nx=True)
                finally:
                    await client.aclose()
                if not fresh:
                    logger.info("Admin alert suppressed as a repeat", preview=text[:60])
                    return True
            except Exception:
                pass  # de-duplication is a convenience — never drop an alert over it

        return await self.send_message(text, chat_id=admin_chat)

    async def send_investment_alert(
        self,
        symbol: str,
        rec_type: str,
        confidence: float,
        language: str = "he",
        entry_price: float | None = None,
        target_price: float | None = None,
        stop_loss: float | None = None,
    ) -> bool:
        """Alert for a new recommendation.

        The alert used to carry the confidence percentage and nothing else.
        Measured across a week of live signals that number spans 11 points with
        a standard deviation of 3, so every alert read the same and the reader
        could not tell a strong idea from a weak one. The trade itself — entry,
        target, stop, and the risk/reward they imply — actually varies, and it
        is what the reader needs in order to decide anything.
        """
        cur = "₪" if symbol.endswith(".TA") else "$"
        trade_he = trade_en = ""
        if entry_price and target_price and stop_loss:
            reward = abs(target_price - entry_price)
            risk = abs(entry_price - stop_loss)
            up_pct = reward / entry_price * 100
            down_pct = risk / entry_price * 100
            rr = f"1:{reward / risk:.1f}" if risk > 0 else "—"
            trade_he = (
                f"💵 <b>מחיר:</b> {cur}{entry_price:,.2f}\n"
                f"🎯 <b>יעד:</b> {cur}{target_price:,.2f} (+{up_pct:.1f}%)\n"
                f"🛑 <b>סטופ:</b> {cur}{stop_loss:,.2f} (-{down_pct:.1f}%)\n"
                f"⚖️ <b>סיכוי/סיכון:</b> {rr}\n"
            )
            trade_en = (
                f"💵 <b>Price:</b> {cur}{entry_price:,.2f}\n"
                f"🎯 <b>Target:</b> {cur}{target_price:,.2f} (+{up_pct:.1f}%)\n"
                f"🛑 <b>Stop:</b> {cur}{stop_loss:,.2f} (-{down_pct:.1f}%)\n"
                f"⚖️ <b>Risk/reward:</b> {rr}\n"
            )

        if language == "he":
            view = "חיובי" if "BUY" in rec_type else "שלילי" if "SELL" in rec_type else "ניטרלי"
            text = (
                f"🔎 <b>InvestAI — ניתוח {view}</b>\n\n"
                f"📊 <b>מניה:</b> <code>{symbol}</code>\n"
                f"{trade_he}"
                f"🎯 <b>ביטחון:</b> {confidence:.0f}%\n\n"
                f"⚠️ כנס למערכת לצפייה בניתוח המלא"
            )
        else:
            text = (
                f"🔎 <b>InvestAI — new analysis</b>\n\n"
                f"📊 <b>Symbol:</b> <code>{symbol}</code>\n"
                f"{trade_en}"
                f"🎯 <b>Confidence:</b> {confidence:.0f}%\n\n"
                f"⚠️ Login to view full analysis"
            )
        return await self.send_message(text)

    async def send_test_message(self) -> bool:
        return await self.send_message(
            "🧪 <b>InvestAI — Telegram מחובר בהצלחה!</b>\n\nכאן יגיעו ההתראות ועדכון הבוקר."
        )


_telegram_service: Optional[TelegramService] = None


def get_telegram_service() -> TelegramService:
    global _telegram_service
    if _telegram_service is None:
        _telegram_service = TelegramService()
    return _telegram_service


async def bot_username() -> str:
    """The username of the bot this server actually holds the token for.

    The deep link used TELEGRAM_BOT_USERNAME, a separate setting with a
    default, and nothing checked it named the same bot as the token. When it
    did not, "Connect Telegram" opened somebody else's bot: the user sent the
    code into a chat this server never reads, and nothing ever answered.
    Asked of Telegram (getMe) and cached for a day; the setting is only the
    fallback when Telegram cannot be reached.
    """
    import httpx
    import redis.asyncio as aioredis

    key = "investment_ai:tg_bot_username"
    token = settings.TELEGRAM_BOT_TOKEN
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        cached = await r.get(key)
        if cached:
            return cached.decode() if isinstance(cached, bytes) else cached
        if token and not token.startswith("your_"):
            async with httpx.AsyncClient(timeout=10) as client:
                data = (await client.get(f"https://api.telegram.org/bot{token}/getMe")).json()
            name = (data.get("result") or {}).get("username")
            if data.get("ok") and name:
                await r.set(key, name, ex=24 * 3600)
                return name
    except Exception as exc:
        logger.warning("Telegram getMe failed — using TELEGRAM_BOT_USERNAME", error=str(exc))
    finally:
        await r.aclose()
    return settings.TELEGRAM_BOT_USERNAME
