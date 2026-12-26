"""
Authentication API routes
POST /register, POST /login, POST /logout, GET /me, PUT /profile
"""
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional
import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, EmailStr, Field, validator
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.database import get_db
from app.core.languages import normalize
from app.core.security import (
    verify_password,
    get_password_hash,
    create_token_pair,
    create_pre_auth_token,
    verify_pre_auth_token,
    verify_token,
    get_current_active_user,
    Token,
)
from app.db.models.user import User, RiskProfile

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/auth", tags=["Authentication"])

# Version of the terms and risk disclosure the user agreed to, stored with the
# acceptance. Bump it whenever the substance of /terms.html changes, so a
# dispute can be answered with which text that account actually saw — a bare
# "accepted: true" cannot distinguish today's wording from last year's.
TERMS_VERSION = "2026-09-14"


# ─── Request/Response Schemas ──────────────────────────────────────────────────

class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=2, max_length=255)
    phone: Optional[str] = None
    preferred_language: str = "he"

    # Acceptance of the terms and the risk warning, recorded at sign-up.
    #
    # Required rather than assumed: for a service that publishes investment
    # analysis, "the user agreed to the risk disclosure" is a claim that has
    # to be evidenced with a timestamp and the version they saw, not inferred
    # from the fact that they managed to create an account.
    accepted_terms: bool = False
    accepted_terms_version: str = TERMS_VERSION

    # Sent by clients that have the "check your email" screen. The apps in
    # the stores before 1.1 do not: they read tokens from the reply and show
    # "Registration failed" when there are none.
    supports_verification: bool = False

    @validator("password")
    def validate_password(cls, v):
        if not any(c.isdigit() for c in v):
            raise ValueError("Password must contain at least one digit")
        return v

    @validator("accepted_terms")
    def must_accept(cls, v):
        if not v:
            raise ValueError(
                "You must accept the terms of use and risk disclosure to register"
            )
        return v


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str


class ProfileUpdateRequest(BaseModel):
    full_name: Optional[str] = None
    phone: Optional[str] = None
    risk_profile: Optional[RiskProfile] = None
    risk_score: Optional[int] = Field(None, ge=0, le=100)
    preferred_language: Optional[str] = None
    notification_email: Optional[bool] = None
    notification_sms: Optional[bool] = None
    notification_push: Optional[bool] = None
    max_single_asset_exposure: Optional[float] = Field(None, ge=0.005, le=0.25)
    push_token: Optional[str] = None
    age_group: Optional[str] = None
    investment_horizon_months: Optional[int] = None
    allows_short: Optional[bool] = None
    allows_volatile: Optional[bool] = None
    alert_frequency: Optional[str] = None  # REALTIME | EVERY_4_HOURS | DAILY
    notify_market_regime: Optional[bool] = None
    notify_morning_brief: Optional[bool] = None

    @validator("alert_frequency")
    def _validate_alert_frequency(cls, v):
        if v is not None and v not in ("REALTIME", "EVERY_4_HOURS", "DAILY"):
            raise ValueError("alert_frequency must be REALTIME, EVERY_4_HOURS or DAILY")
        return v


class OnboardingRequest(BaseModel):
    risk_profile: RiskProfile
    risk_score: int = Field(ge=0, le=100)
    investment_type: str = "BOTH"          # STOCKS | ETFS | BOTH
    allows_volatile: bool = False
    allows_leveraged: bool = False
    allows_short: bool = False
    notification_email: bool = True
    notification_sms: bool = True
    notification_push: bool = True


class UserResponse(BaseModel):
    id: int
    email: str
    full_name: str
    phone: Optional[str]
    risk_profile: RiskProfile
    risk_score: int
    cash_balance: float
    max_single_asset_exposure: float
    investment_type: str = "BOTH"
    allows_volatile: bool = False
    allows_leveraged: bool = False
    allows_short: bool = False
    is_active: bool
    is_onboarded: bool
    is_admin: bool
    preferred_language: str
    notification_email: bool
    notification_sms: bool
    notification_push: bool
    created_at: datetime
    age_group: Optional[str] = None
    investment_horizon_months: Optional[int] = None
    alert_frequency: str = "REALTIME"
    notify_market_regime: bool = True
    notify_morning_brief: bool = True
    totp_enabled: bool = False
    telegram_linked: bool = False
    #: "apple" / "google" when the account was created by social sign-in.
    auth_provider: Optional[str] = None
    #: False only for a social sign-up that has not yet accepted the terms —
    #: the app then shows the terms (and an optional phone) before anything
    #: else. Accounts that predate recorded acceptance are not re-prompted.
    terms_accepted: bool = True

    # ── Subscription ────────────────────────────────────────────────────────
    # Sent on every /auth/me so the app renders the right state on launch
    # without a second round trip. These describe the tier; they never grant
    # it — every limit is enforced server-side regardless of what the client
    # believes it is entitled to.
    subscription_tier: str = "FREE"
    is_pro: bool = False
    subscription_expires_at: Optional[datetime] = None
    watchlist_limit: Optional[int] = None
    recommendation_limit: Optional[int] = None

    class Config:
        from_attributes = True

    @classmethod
    def from_user(cls, user: User) -> "UserResponse":
        """Build the response including the resolved entitlements.

        from_orm() cannot fill watchlist_limit/recommendation_limit — they are
        not columns, they are the output of entitlements_for() — so every route
        that returns a user goes through here instead. One constructor means a
        route added later cannot accidentally ship a response that omits the
        tier and leaves the app showing a paid user the free-tier prompts.
        """
        from app.core.entitlements import entitlements_for

        ent = entitlements_for(user)
        obj = cls.from_orm(user)
        obj.subscription_tier = (
            user.subscription_tier.value
            if hasattr(user.subscription_tier, "value")
            else str(user.subscription_tier)
        )
        # Says whether they subscribe, which hides the Upgrade button. A demo
        # account reaches everything without subscribing (ent, above), and a
        # store reviewer has to be able to find the purchase.
        demo = (user.email or "").lower().endswith(f"@{DEMO_EMAIL_DOMAIN}")
        obj.is_pro = bool(user.is_pro) if demo else ent.tier == "PRO"
        obj.subscription_expires_at = user.subscription_expires_at
        obj.watchlist_limit = ent.watchlist_limit
        obj.recommendation_limit = ent.recommendation_limit
        obj.terms_accepted = not (user.auth_provider and user.accepted_terms_at is None)
        return obj


class AuthResponse(BaseModel):
    user: UserResponse
    tokens: Token


# ─── Routes ────────────────────────────────────────────────────────────────────

@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(
    request: RegisterRequest,
    http_request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Register a new user account."""
    # Public sign-up is open to the internet now. Without a cap on the source,
    # one script creates accounts until the database is full — and each one is
    # a free tier that consumes rows and push deliveries.
    await _rate_limit("register", _client_ip(http_request), limit=5, window_sec=3600)

    # The demo domain grants full access (see entitlements_for), so only the
    # admin's demo-account tool may create addresses on it.
    if request.email.lower().endswith(f"@{DEMO_EMAIL_DOMAIN}"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This email domain cannot be used to sign up",
        )

    # Check if email already exists
    result = await db.execute(select(User).where(User.email == request.email.lower()))
    existing = result.scalar_one_or_none()

    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )

    user = User(
        email=request.email.lower(),
        hashed_password=get_password_hash(request.password),
        full_name=request.full_name.strip(),
        phone=request.phone,
        preferred_language=normalize(request.preferred_language),
        risk_profile=RiskProfile.PASSIVE,
        risk_score=50,
        cash_balance=0.0,
        is_active=True,
        is_onboarded=False,
        # Recorded from the server clock and against the version the client
        # reported seeing, so the evidence does not depend on a device's clock.
        accepted_terms_at=datetime.now(timezone.utc),
        accepted_terms_version=request.accepted_terms_version or TERMS_VERSION,
        email_verified=False,
    )
    db.add(user)
    await db.flush()
    logger.info("New user registered", user_id=user.id, email=user.email)

    # No session until the address is confirmed: an account under an address
    # nobody holds is a free tier no one can be reached on, and it inflates
    # every sign-up count. If no email provider is configured the link could
    # never arrive, so the account is opened as before rather than locked.
    # The same for app versions from before verification existed. Drop that
    # exception once 1.1 is the oldest version in use.
    from app.services.notifications.service import _email_configured
    if not _email_configured() or not request.supports_verification:
        user.email_verified = True
        await db.flush()
        return AuthResponse(user=UserResponse.from_user(user),
                            tokens=create_token_pair(user.id, user.email))

    await _send_verification(user)
    return {"requires_verification": True, "email": user.email}


VERIFY_TOKEN_TTL_SEC = 48 * 3600


def _verify_key(token: str) -> str:
    import hashlib

    return "investment_ai:verify:" + hashlib.sha256(token.encode()).hexdigest()


async def _send_verification(user: "User") -> None:
    """Store a single-use token (hashed, like the reset token) and email it."""
    import secrets as _secrets

    from app.core.config import settings as _settings

    token = _secrets.token_urlsafe(32)
    try:
        import redis.asyncio as aioredis

        r = aioredis.from_url(_settings.REDIS_URL)
        try:
            await r.set(_verify_key(token), str(user.id), ex=VERIFY_TOKEN_TTL_SEC)
        finally:
            await r.aclose()
    except Exception as e:
        logger.error("Verification token storage failed", error=str(e))
        return
    from app.core.config import public_site_url as _site
    base = _site()
    from app.services.notifications.service import send_verification_email

    await send_verification_email(user.email, user.full_name, f"{base}/verify-email?token={token}",
                                  user.preferred_language or "he")


class VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=16, max_length=256)


class ResendVerificationRequest(BaseModel):
    email: EmailStr


@router.post("/verify-email")
async def verify_email(
    request: VerifyEmailRequest,
    http_request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Confirm the address from the emailed link, and sign the user in."""
    await _rate_limit("verify", _client_ip(http_request), limit=20, window_sec=3600)
    from app.core.config import settings as _settings

    user_id = None
    try:
        import redis.asyncio as aioredis

        r = aioredis.from_url(_settings.REDIS_URL)
        try:
            raw = await r.get(_verify_key(request.token))
            if raw:
                user_id = int(raw)
                await r.delete(_verify_key(request.token))
        finally:
            await r.aclose()
    except Exception as e:
        logger.error("Verification lookup failed", error=str(e))

    user = None
    if user_id is not None:
        user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="VERIFY_LINK_INVALID")

    user.email_verified = True
    user.last_login_at = datetime.now(timezone.utc)
    user.login_count = (user.login_count or 0) + 1
    await db.flush()
    logger.info("Email verified", user_id=user.id)
    return AuthResponse(user=UserResponse.from_user(user),
                        tokens=create_token_pair(user.id, user.email))


@router.post("/verify-email/resend")
async def resend_verification(
    request: ResendVerificationRequest,
    http_request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Send the link again. Same answer whether or not the account exists."""
    await _rate_limit("verify_resend", _client_ip(http_request), limit=5, window_sec=3600)
    user = (await db.execute(
        select(User).where(User.email == request.email.lower()))).scalar_one_or_none()
    if user is not None and user.is_active and not user.email_verified:
        await _send_verification(user)
    return {"ok": True}


async def _rate_limit(bucket: str, key: str, limit: int, window_sec: int):
    """Fixed-window rate limit, keyed on whatever identifies the caller.

    The existing login lockout is keyed on the email address, which stops
    someone hammering one account but not someone scripting sign-ups or
    rotating through addresses. Public registration needs a limit on the
    source instead.

    Fails OPEN when Redis is unreachable, matching _login_lockout_check: a
    cache outage must not lock every user out of the product. That is the
    right trade here because this limits abuse volume rather than guarding a
    secret — the password check itself is never bypassed.
    """
    from app.core.config import settings

    try:
        import redis.asyncio as aioredis

        r = aioredis.from_url(settings.REDIS_URL)
        try:
            k = f"investment_ai:ratelimit:{bucket}:{key}"
            n = await r.incr(k)
            if n == 1:
                await r.expire(k, window_sec)
            if n > limit:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="יותר מדי בקשות. נסה שוב מאוחר יותר.",
                )
        finally:
            await r.aclose()
    except HTTPException:
        raise
    except Exception:
        pass  # redis down — do not block legitimate users


def _client_ip(request: Request) -> str:
    """Caller's address, trusting the proxy header Railway sets.

    Railway terminates TLS and forwards, so request.client.host is the
    proxy for every caller and would rate-limit the whole world as one
    client. The leftmost X-Forwarded-For entry is the originating address.
    """
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


async def _login_lockout_check(email: str):
    """Brute-force guard: after 8 failed attempts, lock the email for 15 min."""
    from app.core.config import settings
    try:
        import redis.asyncio as aioredis
        r = aioredis.from_url(settings.REDIS_URL)
        try:
            n = int(await r.get(f"investment_ai:login_fail:{email}") or 0)
            if n >= 8:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="יותר מדי ניסיונות התחברות. נסה שוב בעוד 15 דקות.",
                )
        finally:
            await r.aclose()
    except HTTPException:
        raise
    except Exception:
        pass  # redis down — don't block logins


async def _login_fail_record(email: str):
    from app.core.config import settings
    try:
        import redis.asyncio as aioredis
        r = aioredis.from_url(settings.REDIS_URL)
        try:
            k = f"investment_ai:login_fail:{email}"
            await r.incr(k)
            await r.expire(k, 15 * 60)
        finally:
            await r.aclose()
    except Exception:
        pass


async def _login_fail_clear(email: str):
    from app.core.config import settings
    try:
        import redis.asyncio as aioredis
        r = aioredis.from_url(settings.REDIS_URL)
        try:
            await r.delete(f"investment_ai:login_fail:{email}")
        finally:
            await r.aclose()
    except Exception:
        pass


@router.post("/login", response_model=AuthResponse)
async def login(
    request: LoginRequest,
    http_request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Login with email and password."""
    email = request.email.lower()
    # Two limits, because they stop different attacks. The per-email lockout
    # below stops someone hammering one account; it does nothing against
    # credential stuffing, which tries one password against thousands of
    # addresses and never trips a per-email counter. This caps the source.
    await _rate_limit("login", _client_ip(http_request), limit=30, window_sec=900)
    await _login_lockout_check(email)
    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()

    if not user or not verify_password(request.password, user.hashed_password):
        await _login_fail_record(email)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    await _login_fail_clear(email)

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated",
        )

    # The password was right, so saying the address is unconfirmed reveals
    # nothing a caller did not already know.
    if not getattr(user, "email_verified", True):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="EMAIL_NOT_VERIFIED")

    # If 2FA is enabled, return a pre-auth token instead of full tokens
    if getattr(user, "totp_enabled", False):
        pre_auth = create_pre_auth_token(user.id)
        logger.info("2FA required for login", user_id=user.id)
        return {"requires_2fa": True, "pre_auth_token": pre_auth}

    user.last_login_at = datetime.now(timezone.utc)
    user.login_count = (user.login_count or 0) + 1
    await db.flush()

    tokens = create_token_pair(user.id, user.email)
    logger.info("User logged in", user_id=user.id, email=user.email,
                login_count=user.login_count)

    return AuthResponse(
        user=UserResponse.from_user(user),
        tokens=tokens,
    )


class SocialLoginRequest(BaseModel):
    provider: str = Field(..., pattern="^(apple|google)$")
    id_token: str = Field(..., min_length=20, max_length=8192)
    #: Apple sends the user's name to the device once, on first sign-in, and
    #: never in the token; the app forwards it here so the account has one.
    full_name: Optional[str] = Field(None, max_length=255)
    preferred_language: Optional[str] = None


@router.post("/social")
async def social_login(
    request: SocialLoginRequest,
    http_request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Sign in (or sign up) with Apple or Google.

    Finds the account by the provider's stable user id; failing that, links
    an existing account with the same address — but only when the provider
    attests the address is verified, or one person's Google login could open
    another person's password account. Otherwise creates one, which then
    accepts the terms in the app before anything else (terms_accepted=False).
    """
    import secrets as _secrets
    from app.core.social_auth import SocialTokenError, verify_id_token

    await _rate_limit("social", _client_ip(http_request), limit=30, window_sec=900)
    try:
        ident = await verify_id_token(request.provider, request.id_token)
    except SocialTokenError as exc:
        logger.warning("Social sign-in rejected", provider=request.provider, reason=str(exc))
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="Sign-in could not be verified")

    sub_col = User.apple_sub if ident.provider == "apple" else User.google_sub
    user = (await db.execute(select(User).where(sub_col == ident.sub))).scalar_one_or_none()
    created = False

    if user is None and ident.email:
        existing = (await db.execute(
            select(User).where(User.email == ident.email.lower())
        )).scalar_one_or_none()
        if existing is not None:
            if not ident.email_verified:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="An account with this email already exists — sign in with your password",
                )
            setattr(existing, f"{ident.provider}_sub", ident.sub)
            # The provider attests the address, so it is confirmed now.
            existing.email_verified = True
            user = existing
            logger.info("Social identity linked", user_id=user.id, provider=ident.provider)

    if user is None:
        if not ident.email:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="The provider did not share an email address",
            )
        name = (request.full_name or ident.name or ident.email.split("@")[0]).strip()[:255]
        user = User(
            email=ident.email.lower(),
            # Never used to sign in: the owner does not know it. It exists
            # because the column is required; a password can be set later
            # through the reset flow.
            hashed_password=get_password_hash(_secrets.token_urlsafe(32)),
            full_name=name or "—",
            phone=None,
            preferred_language=normalize(request.preferred_language),
            risk_profile=RiskProfile.PASSIVE,
            risk_score=50,
            cash_balance=0.0,
            is_active=True,
            is_onboarded=False,
            accepted_terms_at=None,
            auth_provider=ident.provider,
        )
        setattr(user, f"{ident.provider}_sub", ident.sub)
        db.add(user)
        created = True
        logger.info("New user registered via social sign-in", provider=ident.provider)

    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is deactivated")

    if getattr(user, "totp_enabled", False):
        await db.flush()
        return {"requires_2fa": True, "pre_auth_token": create_pre_auth_token(user.id)}

    user.last_login_at = datetime.now(timezone.utc)
    user.login_count = (user.login_count or 0) + 1
    await db.flush()

    return {
        "user": UserResponse.from_user(user),
        "tokens": create_token_pair(user.id, user.email),
        "created": created,
    }


class AcceptTermsRequest(BaseModel):
    accepted_terms: bool
    accepted_terms_version: str = TERMS_VERSION
    phone: Optional[str] = Field(None, max_length=20)

    @validator("accepted_terms")
    def must_accept(cls, v):
        if not v:
            raise ValueError("You must accept the terms of use and risk disclosure")
        return v


@router.post("/accept-terms", response_model=UserResponse)
async def accept_terms(
    request: AcceptTermsRequest,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Record a social sign-up's acceptance of the terms — the step a
    password registration does on its own form."""
    current_user.accepted_terms_at = datetime.now(timezone.utc)
    current_user.accepted_terms_version = request.accepted_terms_version or TERMS_VERSION
    if request.phone:
        current_user.phone = request.phone.strip()
    await db.flush()
    return UserResponse.from_user(current_user)


@router.post("/token", response_model=Token)
async def login_form(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db),
):
    """OAuth2 form-based login (for Swagger UI)."""
    result = await db.execute(select(User).where(User.email == form_data.username.lower()))
    user = result.scalar_one_or_none()

    if not user or not verify_password(form_data.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return create_token_pair(user.id, user.email)


@router.post("/refresh", response_model=Token)
async def refresh_token(
    body: RefreshRequest,
    db: AsyncSession = Depends(get_db),
):
    """Refresh access token using refresh token (sent in JSON body)."""
    token_data = verify_token(body.refresh_token, token_type="refresh")

    result = await db.execute(select(User).where(User.id == token_data.user_id))
    user = result.scalar_one_or_none()

    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive")

    return create_token_pair(user.id, user.email)


@router.post("/logout")
async def logout(current_user: User = Depends(get_current_active_user)):
    """Logout endpoint (client should discard tokens)."""
    logger.info("User logged out", user_id=current_user.id)
    return {"message": "Successfully logged out"}


@router.get("/me", response_model=UserResponse)
async def get_me(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Get current user profile. The app loads it on every start, which makes
    it the place to note that the account is in use (at most hourly)."""
    now = datetime.now(timezone.utc)
    seen = current_user.last_seen_at
    if seen is not None and seen.tzinfo is None:
        seen = seen.replace(tzinfo=timezone.utc)
    if seen is None or now - seen > timedelta(hours=1):
        current_user.last_seen_at = now
        await db.flush()
    return UserResponse.from_user(current_user)


@router.get("/admin/user-stats")
async def admin_user_stats(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Who is using the product: sign-ups, activity, subscribers, how they
    signed up and what they do. Demo and admin accounts are left out, so the
    numbers are real users only."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    from sqlalchemy import select as _select
    from app.db.models.watchlist import Watchlist

    real = (User.is_admin == False, ~User.email.like(f"%@{DEMO_EMAIL_DOMAIN}"))  # noqa: E712
    users = (await db.execute(_select(User).where(*real))).scalars().all()
    following = set((await db.execute(
        _select(Watchlist.user_id).distinct())).scalars().all())

    now = datetime.now(timezone.utc)

    def _utc(d):
        return None if d is None else (d if d.tzinfo else d.replace(tzinfo=timezone.utc))

    def _since(days):
        return now - timedelta(days=days)

    def _active_at(u):
        a, b = _utc(u.last_seen_at), _utc(u.last_login_at)
        return max([x for x in (a, b) if x is not None], default=None)

    signups_by_day: Dict[str, int] = {}
    for u in users:
        c = _utc(u.created_at)
        if c and c >= _since(30):
            k = c.strftime("%Y-%m-%d")
            signups_by_day[k] = signups_by_day.get(k, 0) + 1
    days = [(now - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(29, -1, -1)]

    def _count(pred):
        return sum(1 for u in users if pred(u))

    providers: Dict[str, int] = {}
    languages: Dict[str, int] = {}
    for u in users:
        p_ = u.auth_provider or "email"
        providers[p_] = providers.get(p_, 0) + 1
        languages[u.preferred_language or "he"] = languages.get(u.preferred_language or "he", 0) + 1

    return {
        "total": len(users),
        "signups": {
            "today": _count(lambda u: _utc(u.created_at) and _utc(u.created_at) >= _since(1)),
            "week": _count(lambda u: _utc(u.created_at) and _utc(u.created_at) >= _since(7)),
            "month": _count(lambda u: _utc(u.created_at) and _utc(u.created_at) >= _since(30)),
        },
        "active": {
            "today": _count(lambda u: _active_at(u) and _active_at(u) >= _since(1)),
            "week": _count(lambda u: _active_at(u) and _active_at(u) >= _since(7)),
            "month": _count(lambda u: _active_at(u) and _active_at(u) >= _since(30)),
        },
        "pro": _count(lambda u: u.is_pro),
        "following": _count(lambda u: u.id in following),
        "telegram": _count(lambda u: bool(u.telegram_chat_id)),
        "push": _count(lambda u: bool(u.push_token or u.push_tokens)),
        "providers": providers,
        "languages": dict(sorted(languages.items(), key=lambda x: -x[1])),
        "signups_by_day": [[d, signups_by_day.get(d, 0)] for d in days],
    }


@router.put("/profile", response_model=UserResponse)
async def update_profile(
    request: ProfileUpdateRequest,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Update user profile settings."""
    if request.full_name is not None:
        current_user.full_name = request.full_name.strip()
    if request.phone is not None:
        current_user.phone = request.phone
    if request.risk_profile is not None:
        current_user.risk_profile = request.risk_profile
    if request.risk_score is not None:
        current_user.risk_score = request.risk_score
    if request.preferred_language is not None:
        # Normalised, not stored as sent. The column is a plain string, so an
        # unrecognised tag would be written through and then read back by
        # every screen and by the analysis translator, which would find no
        # such language and quietly serve English forever.
        current_user.preferred_language = normalize(request.preferred_language)
    if request.notification_email is not None:
        current_user.notification_email = request.notification_email
    if request.notification_sms is not None:
        current_user.notification_sms = request.notification_sms
    if request.notification_push is not None:
        current_user.notification_push = request.notification_push
    if request.max_single_asset_exposure is not None:
        current_user.max_single_asset_exposure = request.max_single_asset_exposure
    if request.push_token is not None:
        current_user.push_token = request.push_token or None
        if request.push_token:
            tokens = [t for t in (current_user.push_tokens or []) if t != request.push_token]
            current_user.push_tokens = ([request.push_token] + tokens)[:MAX_PUSH_DEVICES]
            # A device belongs to whoever signed in on it last. Without this,
            # a phone handed to someone else kept receiving the first
            # account's alerts as well.
            from sqlalchemy import String as _Str, cast as _cast, or_ as _or, select as _sel
            others = (await db.execute(_sel(User).where(
                User.id != current_user.id,
                _or(User.push_token == request.push_token,
                    _cast(User.push_tokens, _Str).like(f'%"{request.push_token}"%')),
            ))).scalars().all()
            for o in others:
                o.push_tokens = [t for t in (o.push_tokens or []) if t != request.push_token]
                if o.push_token == request.push_token:
                    o.push_token = o.push_tokens[0] if o.push_tokens else None
    if request.age_group is not None:
        current_user.age_group = request.age_group
    if request.investment_horizon_months is not None:
        current_user.investment_horizon_months = request.investment_horizon_months
    if request.allows_short is not None:
        current_user.allows_short = request.allows_short
    if request.allows_volatile is not None:
        current_user.allows_volatile = request.allows_volatile
    if request.alert_frequency is not None:
        current_user.alert_frequency = request.alert_frequency
    if request.notify_market_regime is not None:
        current_user.notify_market_regime = request.notify_market_regime
    if request.notify_morning_brief is not None:
        current_user.notify_morning_brief = request.notify_morning_brief

    await db.flush()
    logger.info("Profile updated", user_id=current_user.id)

    return UserResponse.from_user(current_user)


@router.post("/onboarding", response_model=UserResponse)
async def complete_onboarding(
    request: OnboardingRequest,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Complete the onboarding process."""
    if current_user.is_onboarded:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User is already onboarded",
        )

    current_user.risk_profile = request.risk_profile
    current_user.risk_score = request.risk_score
    current_user.investment_type = request.investment_type
    current_user.allows_volatile = request.allows_volatile
    current_user.allows_leveraged = request.allows_leveraged
    current_user.allows_short = request.allows_short
    current_user.notification_email = request.notification_email
    current_user.notification_sms = request.notification_sms
    current_user.notification_push = request.notification_push
    current_user.is_onboarded = True

    await db.flush()

    logger.info(
        "Onboarding completed",
        user_id=current_user.id,
        risk_profile=request.risk_profile,
        investment_type=request.investment_type,
    )

    return UserResponse.from_user(current_user)


@router.post("/2fa/setup")
async def setup_2fa(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Generate TOTP secret and QR code for 2FA setup. Does not enable 2FA yet."""
    import pyotp
    import qrcode
    import io
    import base64

    secret = pyotp.random_base32()
    totp = pyotp.TOTP(secret)
    otp_uri = totp.provisioning_uri(name=current_user.email, issuer_name="Investment AI")

    qr = qrcode.QRCode(version=1, box_size=6, border=2)
    qr.add_data(otp_uri)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    qr_b64 = base64.b64encode(buffer.getvalue()).decode()

    current_user.totp_secret = secret
    await db.flush()

    return {
        "secret": secret,
        "otp_uri": otp_uri,
        "qr_code": f"data:image/png;base64,{qr_b64}",
    }


@router.post("/2fa/enable")
async def enable_2fa(
    code: str,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Verify TOTP code and permanently enable 2FA on this account."""
    import pyotp

    if not current_user.totp_secret:
        raise HTTPException(status_code=400, detail="Run /auth/2fa/setup first")

    if not pyotp.TOTP(current_user.totp_secret).verify(code, valid_window=1):
        raise HTTPException(status_code=400, detail="Invalid verification code")

    current_user.totp_enabled = True
    await db.flush()
    logger.info("2FA enabled", user_id=current_user.id)
    return {"enabled": True, "message": "Two-factor authentication is now active"}


@router.post("/2fa/disable")
async def disable_2fa(
    code: str,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Disable 2FA after verifying the current TOTP code."""
    import pyotp

    if not current_user.totp_enabled or not current_user.totp_secret:
        raise HTTPException(status_code=400, detail="2FA is not enabled")

    if not pyotp.TOTP(current_user.totp_secret).verify(code, valid_window=1):
        raise HTTPException(status_code=400, detail="Invalid verification code")

    current_user.totp_enabled = False
    current_user.totp_secret = None
    await db.flush()
    logger.info("2FA disabled", user_id=current_user.id)
    return {"disabled": True, "message": "Two-factor authentication has been disabled"}


@router.post("/2fa/login")
async def complete_2fa_login(
    pre_auth_token: str,
    code: str,
    db: AsyncSession = Depends(get_db),
):
    """Complete login after password verification: supply pre_auth_token + TOTP code."""
    import pyotp

    user_id = verify_pre_auth_token(pre_auth_token)
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()

    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="Invalid session")

    if not user.totp_enabled or not user.totp_secret:
        raise HTTPException(status_code=400, detail="2FA not configured for this user")

    if not pyotp.TOTP(user.totp_secret).verify(code, valid_window=1):
        raise HTTPException(status_code=401, detail="Invalid or expired 2FA code")

    user.last_login_at = datetime.now(timezone.utc)
    user.login_count = (user.login_count or 0) + 1
    await db.flush()

    tokens = create_token_pair(user.id, user.email)
    logger.info("2FA login successful", user_id=user.id)

    return AuthResponse(user=UserResponse.from_user(user), tokens=tokens)

# ─── Personal Telegram linking ─────────────────────────────────────────────────

class TelegramLinkResponse(BaseModel):
    link: str
    expires_in: int


@router.post("/telegram/link-code", response_model=TelegramLinkResponse)
async def telegram_link_code(current_user: User = Depends(get_current_active_user)):
    """Generate a one-time code and a t.me deep link that ties the user's
    private Telegram chat to their account (consumed by the bot poller)."""
    import secrets as pysecrets
    import redis.asyncio as aioredis
    from app.core.config import settings

    code = pysecrets.token_urlsafe(8)
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        await r.set(f"investment_ai:tg_link:{code}", str(current_user.id), ex=600)
    finally:
        await r.aclose()
    from app.services.notifications.telegram_service import bot_username

    return TelegramLinkResponse(
        link=f"https://t.me/{await bot_username()}?start={code}",
        expires_in=600,
    )


@router.get("/telegram/status")
async def telegram_status(current_user: User = Depends(get_current_active_user)):
    return {"linked": bool(current_user.telegram_chat_id)}


@router.delete("/telegram/link")
async def telegram_unlink(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    current_user.telegram_chat_id = None
    await db.flush()
    return {"linked": False}



# ─── Demo accounts for prospects ──────────────────────────────────────────────

DEMO_EMAIL_DOMAIN = "demo.investment-ai.app"
#: Devices kept per user for push. Dead ones are pruned when FCM rejects them.
MAX_PUSH_DEVICES = 5


class DemoAccountRequest(BaseModel):
    label: Optional[str] = None


class DemoAccountResponse(BaseModel):
    email: str
    password: str
    label: str
    already_existed: bool


class DemoAccountRow(BaseModel):
    id: int
    email: str
    label: str
    is_active: bool
    created_at: datetime
    last_login_at: Optional[datetime] = None
    login_count: int = 0


def _demo_slug(label: Optional[str]) -> str:
    """A filesystem-safe, email-safe handle for the prospect.

    Hebrew company names are common here and would not survive an email local
    part, so anything outside [a-z0-9-] is dropped and a stable fallback is
    used when nothing usable remains.
    """
    import re

    slug = re.sub(r"[^a-z0-9]+", "-", (label or "").strip().lower()).strip("-")[:24]
    return slug or "guest"



def _demo_password(length: int = 14) -> str:
    """A password that survives being read off a screen and typed on a phone.

    token_urlsafe produces hyphens and underscores, and the admin panel is a
    right-to-left page: a Latin string carrying punctuation gets reordered by
    the bidi algorithm, so the hyphen renders somewhere other than where it
    belongs and what the reader types is not what was generated. The alphabet
    below also drops the characters that look alike in most fonts — 0/O and
    1/l/I — since the recipient is usually retyping this by hand.
    """
    import secrets as pysecrets

    alphabet = ("ABCDEFGHJKLMNPQRSTUVWXYZ"
                "abcdefghijkmnopqrstuvwxyz"
                "23456789")
    while True:
        candidate = "".join(pysecrets.choice(alphabet) for _ in range(length))
        # Registration requires a digit; keep demo passwords to the same rule
        # so one can be reused to sign in anywhere the policy is enforced.
        if any(c.isdigit() for c in candidate) and any(c.isalpha() for c in candidate):
            return candidate


@router.post("/demo-account", response_model=DemoAccountResponse)
async def create_demo_account(
    request: DemoAccountRequest,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Provision a read-only demo account for one prospect.

    One account per prospect, keyed by label. A single shared demo account
    cannot work: rotating its password to close out one evaluation locks out
    every other prospect still looking, and nothing anyone does can be told
    apart. Re-requesting the same label rotates only that account's password.

    The account is a plain client: not an admin, onboarded so it lands on the
    signals feed rather than the questionnaire, every notification channel off
    and no Telegram link so it never sends anything to the viewer, and both
    display preferences on so the feed is not silently filtered.
    """
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")

    from sqlalchemy import select as _select

    slug = _demo_slug(request.label)
    email = f"{slug}@{DEMO_EMAIL_DOMAIN}"
    password = _demo_password()

    existing = (await db.execute(_select(User).where(User.email == email))).scalar_one_or_none()
    user = existing or User(email=email, full_name=f"Demo — {request.label or slug}")

    user.hashed_password = get_password_hash(password)
    user.is_admin = False
    user.is_active = True
    user.is_onboarded = True
    user.preferred_language = "he"
    user.risk_profile = RiskProfile.HYBRID
    user.risk_score = 50.0
    user.investment_type = "BOTH"
    # Both on: with either off the feed is filtered and the viewer sees a
    # thinner product than the one being sold, with nothing to say why.
    user.allows_volatile = True
    user.allows_short = True
    user.allows_leveraged = False
    # Silence every outbound channel — a prospect evaluating the product must
    # not start receiving its alerts.
    user.notification_email = False
    user.notification_sms = False
    user.notification_push = False
    user.telegram_chat_id = None
    user.totp_enabled = False

    if existing is None:
        db.add(user)
    await db.flush()

    # Clear any brute-force lockout on this address. Failed attempts with the
    # old password lock the email for fifteen minutes, so without this a fresh
    # password still could not be used — and the rotation looks broken exactly
    # when someone is trying hardest to get in.
    await _login_fail_clear(email)

    logger.info("Demo account provisioned", email=email, reset=bool(existing))
    return DemoAccountResponse(
        email=email, password=password, label=request.label or slug,
        already_existed=bool(existing),
    )


@router.get("/demo-accounts", response_model=List[DemoAccountRow])
async def list_demo_accounts(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Every demo account handed out, so access can be reviewed and revoked."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    from sqlalchemy import select as _select

    rows = (await db.execute(
        _select(User).where(User.email.like(f"%@{DEMO_EMAIL_DOMAIN}")).order_by(User.id.desc())
    )).scalars().all()
    return [
        DemoAccountRow(
            id=u.id, email=u.email, is_active=u.is_active, created_at=u.created_at,
            label=u.full_name.replace("Demo — ", "") if u.full_name else u.email,
            last_login_at=u.last_login_at, login_count=u.login_count or 0,
        )
        for u in rows
    ]


@router.post("/demo-accounts/{account_id}/revoke")
async def revoke_demo_account(
    account_id: int,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Close one prospect's access without touching anyone else's."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    from sqlalchemy import select as _select

    user = (await db.execute(_select(User).where(User.id == account_id))).scalar_one_or_none()
    if user is None or not user.email.endswith(f"@{DEMO_EMAIL_DOMAIN}"):
        raise HTTPException(status_code=404, detail="Not a demo account")
    user.is_active = False
    await db.flush()
    logger.info("Demo account revoked", email=user.email)
    return {"revoked": True, "email": user.email}


# ─── Account Deletion ────────────────────────────────────────────────────────
#
# Apple requires any app that lets a user create an account to let them
# delete it from inside the app — not by emailing support, not by a web form.
# It is a routine rejection reason and it is checked by hand during review.
# Google Play requires the same, plus a web-reachable deletion route.
#
# This is a real delete, not a deactivation: every table that references a
# user does so with ondelete="CASCADE" (portfolio, orders, watchlist,
# notifications, portfolio_history), so removing the row removes the personal
# data with it. Recommendations are not user-owned — they belong to assets and
# are shared by every account — so they are deliberately left in place.


class DeleteAccountRequest(BaseModel):
    #: Required for password accounts. An account created by Apple/Google
    #: sign-in has no password its owner knows, so it confirms with DELETE.
    password: Optional[str] = Field(None, description="Current password, to confirm intent")
    confirm: str = Field(..., description='Must be the literal string "DELETE"')


@router.post("/account/delete")
async def delete_account(
    request: DeleteAccountRequest,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Permanently delete the signed-in user's account and personal data."""
    # Two independent confirmations. Account deletion is irreversible and the
    # button necessarily sits in Settings next to things that are not.
    if request.confirm != "DELETE":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail='Type DELETE to confirm account deletion',
        )
    if not current_user.auth_provider and not verify_password(
        request.password or "", current_user.hashed_password
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Password is incorrect",
        )

    # Refuse to remove the last administrator. Without this, one mistaken tap
    # locks everyone out of the system permanently — there is no recovery path
    # that does not involve editing the database by hand.
    if current_user.is_admin:
        remaining = (
            await db.execute(
                select(User).where(
                    User.is_admin == True,  # noqa: E712 — SQL expression, not a bool
                    User.id != current_user.id,
                    User.is_active == True,  # noqa: E712
                )
            )
        ).scalars().first()
        if remaining is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "This is the only administrator account. Grant admin to "
                    "another user before deleting this one."
                ),
            )

    email = current_user.email
    await db.delete(current_user)
    await db.commit()
    logger.info("Account deleted", email=email)
    return {"deleted": True}


# ─── Password Reset ──────────────────────────────────────────────────────────
#
# A consumer app with no reset flow loses every user who forgets a password —
# they cannot get back in, and the only thing left to do is uninstall.
#
# Two properties this deliberately maintains:
#
#   No account enumeration. Both the "unknown email" and "email sent" paths
#   return the same body. Any difference — wording, status code, or response
#   time — turns this endpoint into a way to test whether an address has an
#   account here, which for a financial product tells an attacker who to
#   target.
#
#   Tokens are stored hashed. Redis holds SHA-256 of the token, not the token,
#   so a dump of the cache cannot be replayed into account takeovers.

RESET_TOKEN_TTL_SEC = 30 * 60


def _reset_key(token: str) -> str:
    import hashlib

    return "investment_ai:pwreset:" + hashlib.sha256(token.encode()).hexdigest()


class PasswordResetRequest(BaseModel):
    email: EmailStr


class PasswordResetConfirm(BaseModel):
    token: str = Field(min_length=16, max_length=256)
    new_password: str = Field(min_length=8, max_length=128)

    @validator("new_password")
    def validate_password(cls, v):
        if not any(c.isdigit() for c in v):
            raise ValueError("Password must contain at least one digit")
        return v


# Identical for every outcome, on purpose — see the note above.
_RESET_ACK = {
    "ok": True,
    "message_he": "אם קיים חשבון עם כתובת זו, נשלח אליו קישור לאיפוס סיסמה.",
    "message_en": "If an account exists for that address, a reset link has been sent.",
}


@router.post("/password-reset/request")
async def request_password_reset(
    request: PasswordResetRequest,
    http_request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Email a reset link, if the address has an account."""
    await _rate_limit("pwreset", _client_ip(http_request), limit=5, window_sec=3600)

    email = request.email.lower()
    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()

    # Inactive accounts are treated as absent: a revoked demo account must not
    # be recoverable by whoever still has the address.
    if user is None or not user.is_active:
        return _RESET_ACK

    import secrets as _secrets

    from app.core.config import settings as _settings

    token = _secrets.token_urlsafe(32)
    try:
        import redis.asyncio as aioredis

        r = aioredis.from_url(_settings.REDIS_URL)
        try:
            await r.set(_reset_key(token), str(user.id), ex=RESET_TOKEN_TTL_SEC)
        finally:
            await r.aclose()
    except Exception as e:
        # Redis down means the token cannot be verified later, so sending the
        # email would produce a link that fails. Fail closed here — unlike the
        # rate limiter, issuing a broken reset is worse than issuing none.
        logger.error("Password reset token storage failed", error=str(e))
        return _RESET_ACK

    from app.core.config import public_site_url as _site
    base = _site()
    reset_url = f"{base}/reset-password?token={token}"

    from app.services.notifications.service import send_password_reset_email

    await send_password_reset_email(user.email, user.full_name, reset_url)
    logger.info("Password reset requested", user_id=user.id)
    return _RESET_ACK


@router.post("/password-reset/confirm")
async def confirm_password_reset(
    request: PasswordResetConfirm,
    http_request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Set a new password using a token from the reset email."""
    await _rate_limit("pwreset_confirm", _client_ip(http_request), limit=10, window_sec=3600)

    from app.core.config import settings as _settings

    key = _reset_key(request.token)
    user_id = None
    try:
        import redis.asyncio as aioredis

        r = aioredis.from_url(_settings.REDIS_URL)
        try:
            raw = await r.get(key)
            if raw:
                user_id = int(raw)
                # Consume before use: a token that survives its own redemption
                # can be replayed from a browser history or a mail forward.
                await r.delete(key)
        finally:
            await r.aclose()
    except Exception as e:
        logger.error("Password reset lookup failed", error=str(e))

    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="הקישור אינו תקף או שפג תוקפו. בקש קישור חדש.",
        )

    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="הקישור אינו תקף או שפג תוקפו. בקש קישור חדש.",
        )

    user.hashed_password = get_password_hash(request.new_password)
    # The reset link reached this address, which confirms it.
    user.email_verified = True
    await db.commit()

    # Clear the brute-force lockout. Whoever just proved control of the mailbox
    # would otherwise be locked out by the failed attempts that sent them here.
    try:
        import redis.asyncio as aioredis

        r = aioredis.from_url(_settings.REDIS_URL)
        try:
            await r.delete(f"investment_ai:login_fail:{user.email}")
        finally:
            await r.aclose()
    except Exception:
        pass

    logger.info("Password reset completed", user_id=user.id)
    return {"ok": True}

# ─── Languages ───────────────────────────────────────────────────────────────


@router.get("/languages")
async def list_languages():
    """The languages the app is offered in.

    Served from the server so the client never carries a list that can drift
    out of step with what the translator actually supports — a picker
    offering a language the backend will not translate is worse than not
    offering it.
    """
    from app.core.languages import DEFAULT_LANGUAGE, LANGUAGES, SOURCE_LANGUAGE

    return {
        "source": SOURCE_LANGUAGE,
        "default": DEFAULT_LANGUAGE,
        "languages": [
            {
                "code": lang.code,
                "native_name": lang.native_name,
                "english_name": lang.english_name,
                "rtl": lang.rtl,
            }
            for lang in LANGUAGES
        ],
    }
