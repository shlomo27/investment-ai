"""
Multi-Channel Notification Service
Sends generic external alerts (push/SMS/email) and stores full details internally.
External message is always generic - full AI analysis only visible after login.
"""
import html
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import structlog
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.config import settings
from app.core.languages import from_the_right
from app.db.models.notification import Notification, NotificationType
from app.db.models.user import User
from app.workers.system_health import record_delivery, record_delivery_error

logger = structlog.get_logger(__name__)

EXTERNAL_MESSAGE_HE = "יש לך עדכון השקעות חדש. אנא היכנס למערכת לצפייה בפרטים."
EXTERNAL_MESSAGE_EN = "You have a new investment update. Please log in to view details."


def _push_data(
    recommendation_id: Optional[int], notification_id: Optional[int], path: Optional[str] = None
) -> Dict[str, str]:
    """Build the FCM data payload that tells the app where to land.

    FCM rejects a message whose data values are not all strings, and it
    rejects the whole send — so None is dropped rather than stringified.

    This deliberately carries ids only, never the analysis itself: the
    external message stays generic by design (see the module docstring), and
    a notification payload is readable on a lock screen without logging in.
    """
    data: Dict[str, str] = {"type": "investment_update", "action": "open_app"}
    if recommendation_id is not None:
        data["recommendation_id"] = str(recommendation_id)
        data["path"] = f"/research/{recommendation_id}"
    elif path:
        data["path"] = path
    if notification_id is not None:
        data["notification_id"] = str(notification_id)
    return data


def push_tokens_of(user) -> List[str]:
    """Every device token for the user, newest first."""
    tokens = list(getattr(user, "push_tokens", None) or [])
    if user.push_token and user.push_token not in tokens:
        tokens.insert(0, user.push_token)
    return tokens


def _sms_configured() -> bool:
    sid, token = settings.TWILIO_ACCOUNT_SID or "", settings.TWILIO_AUTH_TOKEN or ""
    return bool(sid and token and not sid.startswith("your_") and not token.startswith("your_"))


def _brevo_configured() -> bool:
    return bool((settings.BREVO_API_KEY or "").strip() and (settings.BREVO_FROM_EMAIL or "").strip())


def _sendgrid_configured() -> bool:
    key = settings.SENDGRID_API_KEY or ""
    return bool(key and not key.startswith("SG.xxx") and len(key) >= 20)


def _email_configured() -> bool:
    return _brevo_configured() or _sendgrid_configured()


async def deliver_email(to: str, name: str, subject: str, html: str) -> tuple[bool, str]:
    """Send one email through whichever provider is configured — Brevo first,
    SendGrid as the fallback. Returns (sent, error)."""
    import asyncio

    if _brevo_configured():
        import httpx
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                resp = await client.post(
                    "https://api.brevo.com/v3/smtp/email",
                    headers={"api-key": settings.BREVO_API_KEY.strip(), "accept": "application/json"},
                    json={
                        "sender": {"name": settings.BREVO_FROM_NAME or "Investment AI",
                                   "email": settings.BREVO_FROM_EMAIL.strip()},
                        "to": [{"email": to, **({"name": name} if name else {})}],
                        "subject": subject,
                        "htmlContent": html,
                    },
                )
            if resp.status_code in (200, 201, 202):
                return True, ""
            return False, f"Brevo HTTP {resp.status_code}: {resp.text[:200]}"
        except Exception as e:
            return False, f"Brevo: {e}"

    if _sendgrid_configured():
        try:
            from sendgrid import SendGridAPIClient
            from sendgrid.helpers.mail import Mail

            message = Mail(from_email=(settings.SENDGRID_FROM_EMAIL, settings.SENDGRID_FROM_NAME),
                           to_emails=to, subject=subject, html_content=html)
            response = await asyncio.get_event_loop().run_in_executor(
                None, lambda: SendGridAPIClient(settings.SENDGRID_API_KEY).send(message))
            if response.status_code in (200, 201, 202):
                return True, ""
            return False, f"SendGrid HTTP {response.status_code}: {getattr(response, 'body', b'')!r}"
        except Exception as e:
            # SendGrid's HTTPError keeps the reason in .body, not in str(e).
            return False, f"SendGrid: {e} {getattr(e, 'body', '') or ''}"

    return False, "no email provider configured"


# A channel with no provider configured is not a failed delivery — it is a
# channel that does not exist yet. Counting those as failures (SMS and email
# are both unconfigured, and email is on by default) made the delivery check
# report "alerts are failing" after the very first alert of the day.


class NotificationService:
    """
    Sends multi-channel notifications to users.
    Critical design: external channels get ONLY the generic message.
    Full AI analysis details are ONLY accessible through the authenticated app.
    """

    def __init__(self):
        self._firebase_app = None
        self._twilio_client = None
        self._sendgrid_client = None
        self._telegram_sent_rec_ids: set = set()

    async def send_notification(
        self,
        user_id: int,
        recommendation_id: Optional[int],
        internal_detail: Dict[str, Any],
        db: AsyncSession,
        notification_type: NotificationType = NotificationType.RECOMMENDATION,
        title: Optional[str] = None,
        localized: bool = False,
        external_message: Optional[str] = None,
    ) -> Optional[Notification]:
        """
        Main method: creates notification record and sends via all enabled channels.
        External channels receive only the generic message.
        """
        try:
            user_result = await db.execute(select(User).where(User.id == user_id))
            user = user_result.scalar_one_or_none()

            if not user or not user.is_active:
                return None

            # Use language preference for external message
            external_msg = external_message or (
                EXTERNAL_MESSAGE_HE if user.preferred_language == "he"
                else EXTERNAL_MESSAGE_EN
            )

            full_title = title or ("עדכון השקעות" if user.preferred_language == "he" else "Investment Update")

            # Alerts are composed in Hebrew. For a reader in another language,
            # translate once here and store the translation as the inbox
            # title, so the first view is already in their language. The
            # inbox used to translate lazily on view — the first view showed
            # Hebrew, and every alert's title is unique (prices, scores), so
            # the cache almost never helped. Bounded: on failure or timeout
            # the Hebrew is stored and the inbox's lazy path still applies.
            reader_lang = (user.preferred_language or "he")
            if not localized and reader_lang != "he" and title:
                try:
                    import asyncio as _asyncio
                    from app.core.languages import normalize as _norm
                    from app.services.translation.service import translate_texts
                    # What to take from it is shown when the alert is opened.
                    advice = (internal_detail or {}).get("guidance_for_me")
                    got = await _asyncio.wait_for(
                        translate_texts({"t": full_title, **({"g": advice} if advice else {})}, _norm(reader_lang), db,
                                        symbol=(internal_detail or {}).get("symbol")),
                        timeout=12,
                    )
                    translated = got.get("t")
                    if advice and got.get("g"):
                        internal_detail = {**internal_detail, "guidance_for_me": got["g"]}
                    if translated and translated != full_title:
                        internal_detail = {**(internal_detail or {}), "title_original": full_title,
                                           "localized": True}
                        full_title = translated
                        localized = True
                except Exception as exc:
                    logger.info("Alert title not translated at send", error=str(exc)[:120])

            def _row(t: str) -> Notification:
                return Notification(
                    user_id=user_id,
                    recommendation_id=recommendation_id,
                    notification_type=notification_type,
                    external_message=external_msg,
                    internal_detail=internal_detail,
                    title=t,
                    channels_sent=[],
                    is_read=False,
                    sent_at=datetime.now(timezone.utc),
                )

            notification = _row(full_title)
            db.add(notification)
            try:
                await db.flush()
            except Exception as exc:
                # The inbox row must never be what stops an alert. A title
                # longer than the column (String(255) until migration 019)
                # failed this flush, the whole send was abandoned, and the
                # alert reached neither the inbox nor Telegram. Store a
                # shortened title and carry on; Telegram still gets the
                # full text below.
                logger.warning("Inbox insert failed — retrying with a short title",
                               user_id=user_id, error=str(exc)[:200])
                await db.rollback()
                # A rollback expires every loaded object, and reading an
                # expired attribute in an async session raises — reload.
                user = (await db.execute(select(User).where(User.id == user_id))).scalar_one()
                notification = _row(full_title[:240] + "…")
                db.add(notification)
                await db.flush()

            channels_sent: List[str] = []

            # Digest mode: the inbox row above is created in real time, but
            # external channels wait for the periodic digest (job_send_digests).
            realtime = getattr(user, "alert_frequency", "REALTIME") in (None, "", "REALTIME")
            if not realtime:
                logger.debug(
                    "External send deferred to digest",
                    user_id=user_id, frequency=user.alert_frequency,
                )

            is_brief = (internal_detail or {}).get("trigger") == "MORNING_BRIEF"

            # Send push notification
            if realtime and user.notification_push:
                if push_tokens_of(user):
                    lines = (notification.title or "").split("\n")
                    if is_brief:
                        # Long and self-contained: a short headline, and its
                        # first lines as the body.
                        p_title, p_body = external_msg, "\n".join(lines[:2])
                    else:
                        # What happened, when the alert says it in a second line.
                        p_title, p_body = lines[0], (lines[1] if len(lines) > 1 else "") or external_msg
                    p_title, p_body = from_the_right(p_title), from_the_right(p_body)
                    success = await self._push_to_user(
                        user, db, title=p_title, body=p_body,
                        recommendation_id=recommendation_id,
                        notification_id=notification.id,
                        path="/recommendations" if (internal_detail or {}).get("trigger") == "MONTHLY_LIST" else None,
                    )
                    await record_delivery("push", bool(success))
                    if success:
                        channels_sent.append("push")
                else:
                    logger.info("Push skipped — user has no push_token registered", user_id=user_id)

            # Send SMS
            if realtime and user.notification_sms:
                if user.phone:
                    success = await self._send_sms(
                        phone=user.phone,
                        message=external_msg,
                    )
                    if _sms_configured():
                        await record_delivery("sms", bool(success))
                    if success:
                        channels_sent.append("sms")
                else:
                    logger.info("SMS skipped — user has no phone number", user_id=user_id)

            # Send email
            if realtime and user.notification_email:
                if user.email:
                    success = await self._send_email(
                        email=user.email,
                        name=user.full_name,
                        subject="Investment Update" if user.preferred_language != "he" else "עדכון השקעות",
                        body=external_msg,
                    )
                    if _email_configured():
                        await record_delivery("email", bool(success))
                    if success:
                        channels_sent.append("email")
                else:
                    logger.info("Email skipped — user has no email", user_id=user_id)

            from app.services.notifications.telegram_service import get_telegram_service
            tg = get_telegram_service()
            personal_chat = getattr(user, "telegram_chat_id", None)

            # Personal Telegram — the user's own private chat with the bot.
            # Private like the app itself, so the real alert title is allowed
            # (email/push/SMS stay generic by design).
            if realtime and personal_chat:
                # The alert is composed in Hebrew; a reader in another
                # language gets it translated here. Bounded: an alert that
                # arrives in Hebrew beats one that arrives late or not at all.
                tg_title = full_title
                tg_footer = "הפרטים המלאים באפליקציה."
                lang = (user.preferred_language or "he")
                # The article itself when there is one, nothing under the
                # morning brief, and otherwise where the details are.
                link = (internal_detail or {}).get("link") or {}
                link = link if str(link.get("url") or "").startswith(("https://", "http://")) else {}
                self_contained = is_brief or bool(link)
                if lang != "he" and not (self_contained and localized):
                    try:
                        import asyncio as _asyncio
                        from app.core.languages import normalize as _norm
                        from app.services.translation.service import translate_texts
                        want = {"f": tg_footer} if localized else {"t": full_title, "f": tg_footer}
                        got = await _asyncio.wait_for(
                            translate_texts(want, _norm(lang), db,
                                            symbol=(internal_detail or {}).get("symbol")),
                            timeout=10,
                        )
                        if not localized:
                            tg_title = got.get("t") or full_title
                        tg_footer = got.get("f") or tg_footer
                    except Exception:
                        pass
                # HTML mode: "&" and "<" in a headline must not read as markup.
                text = "🤖 <b>InvestAI</b>\n\n" + html.escape(tg_title, quote=False)
                if not self_contained:
                    text += "\n\n" + html.escape(tg_footer, quote=False)
                if link:
                    name = link.get("name") or link["url"].split("/")[2]
                    text += f'\n\n🔗 <a href="{html.escape(link["url"])}">{html.escape(name, quote=False)}</a>'
                text = from_the_right(text)
                sent_personal = await tg.send_message(text, chat_id=personal_chat, preview=not link)
                await record_delivery("telegram_personal", bool(sent_personal))
                if sent_personal:
                    channels_sent.append("telegram_personal")

            # Shared channel (once per EVENT, not per user). recommendation_id
            # is None for every signal-change and news alert, so keying the
            # dedup set on it collapsed ALL None-id alerts in one worker run
            # into a single Telegram post (only the first symbol got through).
            # Key on the content instead so each distinct event posts once.
            symbol = (internal_detail or {}).get("symbol", "")
            dedup_key = (
                recommendation_id
                if recommendation_id is not None
                else f"{symbol}|{full_title}"
            )
            if dedup_key not in self._telegram_sent_rec_ids:
                self._telegram_sent_rec_ids.add(dedup_key)
                rec_type = (internal_detail or {}).get("recommendation_type", "")
                confidence = float((internal_detail or {}).get("confidence_score") or 0)
                tg_success = False
                if rec_type and symbol:
                    # New-recommendation broadcast — goes to the shared channel
                    # for everyone regardless of personal linking.
                    def _num(key):
                        try:
                            v = (internal_detail or {}).get(key)
                            return float(v) if v is not None else None
                        except (TypeError, ValueError):
                            return None

                    tg_success = await tg.send_investment_alert(
                        symbol=symbol,
                        rec_type=rec_type,
                        confidence=confidence,
                        language=user.preferred_language or "he",
                        entry_price=_num("entry_price"),
                        target_price=_num("target_price"),
                        stop_loss=_num("stop_loss"),
                    )
                elif symbol and (
                    (internal_detail or {}).get("signal")
                    or (internal_detail or {}).get("type") == "NEWS_PLUS_TA"
                ):
                    # Holder-targeted alerts (signal changes AND news alerts)
                    # are about ONE user's watchlist, so they go to that
                    # user's private chat or nowhere on Telegram. They used to
                    # fall back to the shared channel for users without a
                    # linked chat, which showed every subscriber of the
                    # channel what a stranger was following. Those users
                    # still get the alert in the app and by push.
                    pass
                if tg_success:
                    channels_sent.append("telegram")

            notification.channels_sent = channels_sent
            # Commit here — background workers pass sessions that are closed
            # (rolled back) without commit, which silently discarded the inbox
            # row while Telegram/email already went out. API sessions commit
            # again in get_db, which is harmless.
            await db.commit()

            logger.info(
                "Notification sent",
                user_id=user_id,
                notification_id=notification.id,
                channels=channels_sent,
            )

            return notification

        except Exception as e:
            logger.error("send_notification failed", user_id=user_id, error=str(e))
            return None

    async def mark_as_read(
        self, notification_id: int, user_id: int, db: AsyncSession
    ) -> bool:
        """Mark a notification as read."""
        try:
            result = await db.execute(
                select(Notification).where(
                    Notification.id == notification_id,
                    Notification.user_id == user_id,
                )
            )
            notification = result.scalar_one_or_none()
            if not notification:
                return False

            notification.is_read = True
            notification.read_at = datetime.now(timezone.utc)
            await db.flush()
            return True

        except Exception as e:
            logger.error("mark_as_read failed", notification_id=notification_id, error=str(e))
            return False

    async def _push_to_user(self, user: User, db: Optional[AsyncSession], title: str, body: str,
                            recommendation_id: Optional[int] = None,
                            notification_id: Optional[int] = None, path: Optional[str] = None) -> bool:
        """Send to every device the user is signed in on. Devices FCM no
        longer knows (app removed, signed out) are dropped from the list."""
        tokens = push_tokens_of(user)
        dead: List[str] = []
        ok = False
        for tok in tokens:
            res = await self._send_push(push_token=tok, title=title, body=body,
                                        recommendation_id=recommendation_id,
                                        notification_id=notification_id, dead=dead, path=path)
            ok = ok or res
        if dead:
            alive = [t for t in tokens if t not in dead]
            user.push_tokens = alive
            if user.push_token in dead:
                user.push_token = alive[0] if alive else None
            logger.info("Pruned dead push tokens", user_id=user.id, removed=len(dead))
            if db is not None:
                try:
                    await db.flush()
                except Exception:
                    pass
        return ok

    async def _send_push(
        self,
        push_token: str,
        title: str,
        body: str,
        recommendation_id: Optional[int] = None,
        notification_id: Optional[int] = None,
        dead: Optional[List[str]] = None,
        path: Optional[str] = None,
    ) -> bool:
        """Send Firebase Cloud Messaging push notification.

        The data payload carries the recommendation id so tapping the alert
        on a phone opens that stock's research page. Without it the tap just
        opens the app on whatever screen it was last on, leaving the user to
        hunt for the stock the alert was about — which for a time-sensitive
        entry signal defeats the point of sending it.
        """
        try:
            import firebase_admin
            from firebase_admin import credentials, messaging

            if not firebase_admin._apps:
                try:
                    if settings.FIREBASE_CREDENTIALS_JSON:
                        import json
                        cred = credentials.Certificate(json.loads(settings.FIREBASE_CREDENTIALS_JSON))
                    elif settings.FIREBASE_CREDENTIALS_PATH:
                        cred = credentials.Certificate(settings.FIREBASE_CREDENTIALS_PATH)
                    else:
                        return False
                    firebase_admin.initialize_app(cred)
                    self._firebase_app = firebase_admin.get_app()
                except Exception as e:
                    logger.warning("Firebase init failed", error=str(e))
                    return False

            message = messaging.Message(
                notification=messaging.Notification(
                    title=title,
                    body=body,
                ),
                token=push_token,
                data=_push_data(recommendation_id, notification_id, path),
            )

            import asyncio
            response = await asyncio.get_event_loop().run_in_executor(
                None, lambda: messaging.send(message)
            )
            logger.debug("Push sent", message_id=response)
            return True

        except Exception as e:
            name = type(e).__name__
            if dead is not None and (name in ("UnregisteredError", "SenderIdMismatchError")
                                     or "registration-token-not-registered" in str(e)
                                     or "Requested entity was not found" in str(e)):
                dead.append(push_token)
            logger.warning("Push notification failed", error=str(e), kind=name)
            if push_token not in (dead or []):
                await record_delivery_error("push", f"{name}: {e}")
            return False

    async def _send_sms(self, phone: str, message: str) -> bool:
        """Send SMS via Twilio."""
        try:
            sid = settings.TWILIO_ACCOUNT_SID
            token = settings.TWILIO_AUTH_TOKEN
            if not sid or not token or sid.startswith("your_") or token.startswith("your_"):
                logger.debug("SMS skipped — Twilio credentials not configured")
                return False

            from twilio.rest import Client
            import asyncio

            def _send():
                client = Client(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN)
                return client.messages.create(
                    body=message,
                    from_=settings.TWILIO_FROM_NUMBER,
                    to=phone,
                )

            msg = await asyncio.get_event_loop().run_in_executor(None, _send)
            logger.debug("SMS sent", sid=msg.sid)
            return True

        except Exception as e:
            logger.warning("SMS notification failed", error=str(e))
            await record_delivery_error("sms", str(e))
            return False

    async def _send_email(
        self,
        email: str,
        name: str,
        subject: str,
        body: str,
    ) -> bool:
        """Send an alert email through the configured provider."""
        if not _email_configured():
            logger.debug("Email skipped — no email provider configured")
            return False
        from app.core.config import public_site_url
        frontend_url = public_site_url()
        html = f"""
                <html>
                <body dir="auto">
                <p>שלום {name},</p>
                <p>{body}</p>
                <p>
                    <a href="{frontend_url}" style="
                        background-color: #1a73e8;
                        color: white;
                        padding: 12px 24px;
                        text-decoration: none;
                        border-radius: 4px;
                        display: inline-block;
                        margin-top: 16px;
                    ">
                        כניסה למערכת / Login
                    </a>
                </p>
                <p style="color: #888; font-size: 12px;">
                    Investment AI | אל תגיב להודעה זו
                </p>
                </body>
                </html>
                """
        ok, err = await deliver_email(email, name, subject, html)
        if not ok:
            logger.warning("Email notification failed", error=err)
            await record_delivery_error("email", err)
        return ok

    async def send_digest(self, user: User, pending_count: int) -> List[str]:
        """
        Send ONE generic digest message via the user's enabled external channels.
        No inbox row is created — the individual notifications are already there.
        The message stays generic (count only), same privacy rule as always.
        """
        if user.preferred_language == "he":
            title = "סיכום עדכונים"
            body = f"יש לך {pending_count} עדכוני השקעות חדשים. היכנס למערכת לצפייה בפרטים."
        else:
            title = "Updates Digest"
            body = f"You have {pending_count} new investment updates. Log in to view details."

        channels_sent: List[str] = []
        if user.notification_push and push_tokens_of(user):
            if await self._push_to_user(user, None, title=title, body=body):
                channels_sent.append("push")
        if user.notification_sms and user.phone:
            if await self._send_sms(phone=user.phone, message=body):
                channels_sent.append("sms")
        if user.notification_email and user.email:
            if await self._send_email(email=user.email, name=user.full_name, subject=title, body=body):
                channels_sent.append("email")
        if getattr(user, "telegram_chat_id", None):
            from app.services.notifications.telegram_service import get_telegram_service
            if await get_telegram_service().send_message(
                from_the_right(f"🤖 <b>InvestAI — {title}</b>\n\n{body}"), chat_id=user.telegram_chat_id
            ):
                channels_sent.append("telegram_personal")
        return channels_sent

    async def send_system_notification(
        self,
        user_id: int,
        message: str,
        db: AsyncSession,
        title: str = "System Alert",
    ) -> Optional[Notification]:
        """Send a system-level notification (not investment related)."""
        return await self.send_notification(
            user_id=user_id,
            recommendation_id=None,
            internal_detail={"message": message, "type": "SYSTEM"},
            db=db,
            notification_type=NotificationType.SYSTEM,
            title=title,
        )


_notification_service: Optional[NotificationService] = None


def get_notification_service() -> NotificationService:
    global _notification_service
    if _notification_service is None:
        _notification_service = NotificationService()
    return _notification_service


async def send_verification_email(email: str, name: str, verify_url: str, lang: str = "he") -> bool:
    """Email the link that confirms a new account's address."""
    try:
        if not _email_configured():
            logger.warning("Verification email skipped — no email provider configured")
            return False
        subject = "אימות כתובת האימייל / Confirm your email — Investment AI"
        button = f"""<p><a href="{verify_url}" style="background:#2563eb;color:#fff;padding:12px 24px;
                 text-decoration:none;border-radius:8px;display:inline-block;margin:16px 0">
                 אימות החשבון / Confirm my email</a></p>"""
        html = f"""
            <html><body dir="auto" style="font-family:system-ui,Arial,sans-serif">
            <p>שלום {name},</p>
            <p>תודה שנרשמת ל־Investment AI. כדי להפעיל את החשבון, אשר את כתובת האימייל.
               הקישור תקף ל־48 שעות.</p>
            {button}
            <p style="color:#666;font-size:13px">אם לא נרשמת, אפשר להתעלם מהודעה זו.</p>
            <hr style="border:none;border-top:1px solid #eee;margin:24px 0">
            <p>Hello {name},</p>
            <p>Thanks for signing up to Investment AI. Confirm your email address to
               activate the account. The link is valid for 48 hours.</p>
            <p style="color:#666;font-size:13px">If you did not sign up, you can ignore this email.</p>
            <p style="color:#888;font-size:12px">Investment AI | אל תגיב להודעה זו</p>
            </body></html>
            """
        ok, err = await deliver_email(email, name, subject, html)
        if not ok:
            logger.warning("Verification email failed", error=err)
            from app.workers.system_health import record_delivery_error as _rde
            await _rde("email", f"verification: {err}")
        return ok
    except Exception as e:
        logger.warning("Verification email failed", error=str(e))
        return False


async def send_password_reset_email(email: str, name: str, reset_url: str) -> bool:
    """Email a one-time password reset link.

    Separate from NotificationService._send_email because that template always
    links to the site root — a reset mail has to carry its own single-use URL,
    and sending one whose button goes to the login page is worse than sending
    nothing.

    Returns False when SendGrid is not configured. The caller must NOT surface
    that difference to the user: "we could not email you" and "no such account"
    are the same response, or the endpoint becomes an account-enumeration
    oracle.
    """
    try:
        if not _email_configured():
            logger.warning("Password reset email skipped — no email provider configured")
            return False

        subject = "איפוס סיסמה / Password reset — Investment AI"
        html = f"""
            <html><body dir="auto" style="font-family:system-ui,Arial,sans-serif">
            <p>שלום {name},</p>
            <p>קיבלנו בקשה לאיפוס הסיסמה שלך. הקישור תקף ל־30 דקות וניתן לשימוש פעם אחת.</p>
            <p>
              <a href="{reset_url}" style="background:#2563eb;color:#fff;padding:12px 24px;
                 text-decoration:none;border-radius:8px;display:inline-block;margin:16px 0">
                 איפוס סיסמה / Reset password
              </a>
            </p>
            <p style="color:#666;font-size:13px">
              אם לא ביקשת לאפס את הסיסמה, אפשר להתעלם מהודעה זו — הסיסמה הנוכחית תישאר בתוקף.
            </p>
            <hr style="border:none;border-top:1px solid #eee;margin:24px 0">
            <p>Hello {name},</p>
            <p>We received a request to reset your password. This link is valid for 30
               minutes and can be used once.</p>
            <p style="color:#666;font-size:13px">
              If you did not request this, you can ignore this email — your current
              password remains active.
            </p>
            <p style="color:#888;font-size:12px">Investment AI | אל תגיב להודעה זו</p>
            </body></html>
            """
        ok, err = await deliver_email(email, name, subject, html)
        if not ok:
            logger.warning("Password reset email failed", error=err)
            from app.workers.system_health import record_delivery_error as _rde
            await _rde("email", f"password reset: {err}")
        return ok
    except Exception as e:
        logger.warning("Password reset email failed", error=str(e))
        return False
