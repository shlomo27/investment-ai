from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, validator
from typing import Optional, List
import secrets


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", case_sensitive=False)

    # Application
    APP_NAME: str = "InvestmentAI"
    APP_VERSION: str = "1.1.0"
    DEBUG: bool = False
    ENVIRONMENT: str = "production"
    # The two localhost entries are the Vite dev server. The capacitor://
    # and https://localhost entries are the native iOS and Android builds:
    # a Capacitor app serves its bundled assets from a local origin, so every
    # call it makes to the backend is cross-origin and is blocked outright
    # without these. They are fixed strings, identical for every install, and
    # grant nothing to a browser — no web page can claim them as its origin.
    ALLOWED_ORIGINS: List[str] = [
        "http://localhost:3000",
        "http://localhost:5173",
        "capacitor://localhost",  # iOS
        "https://localhost",      # Android (androidScheme: "https")
        "ionic://localhost",      # older iOS webview scheme, harmless to keep
    ]

    @property
    def cors_origins(self) -> List[str]:
        """ALLOWED_ORIGINS plus the native app origins, always.

        Setting ALLOWED_ORIGINS as an env var *replaces* the list above
        rather than extending it, so a deployment that pins it to the web
        frontend's URL would silently lock the iOS and Android builds out of
        the API — with no error anywhere on the server, just failed requests
        on the phone. These three origins are constants baked into the app
        binaries, so union them in unconditionally.
        """
        native = ["capacitor://localhost", "https://localhost", "ionic://localhost"]
        merged = list(self.ALLOWED_ORIGINS)
        merged.extend(o for o in native if o not in merged)
        return merged

    # Security — must be set via env var in production; dev fallback is stable
    SECRET_KEY: str = "dev-stable-secret-key-change-in-production-via-SECRET_KEY-env-var"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30

    # Database — Railway provides postgresql://, we need postgresql+asyncpg://
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/investment_ai"

    @property
    def async_database_url(self) -> str:
        url = self.DATABASE_URL
        if url.startswith("postgresql://"):
            url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
        if url.startswith("postgres://"):
            url = url.replace("postgres://", "postgresql+asyncpg://", 1)
        return url
    DATABASE_POOL_SIZE: int = 20
    DATABASE_MAX_OVERFLOW: int = 10

    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"
    REDIS_CACHE_TTL: int = 300  # 5 minutes

    # Anthropic / Claude
    ANTHROPIC_API_KEY: str = ""
    CLAUDE_MODEL: str = "claude-sonnet-4-6"
    CLAUDE_MAX_TOKENS: int = 8192  # fundamental JSON (scenarios+thesis_breakers+moat) truncated at 4096

    # OpenAI / GPT
    OPENAI_API_KEY: str = ""
    TRANSLATION_MODEL: str = "gpt-6-luna"
    # Only the news reader of the old committee, which is switched off. OpenAI
    # closes this model on 14 January 2027; before the committee is ever used
    # again its reader needs another one, and another way to ask it.
    OPENAI_MODEL: str = "gpt-4o-mini"

    # Google Gemini (Macro Context)
    GEMINI_API_KEY: str = ""
    GOOGLE_AI_API_KEY: str = ""  # alias accepted from Railway
    GEMINI_MODEL: str = "gemini-2.5-flash"  # 1.5 was retired by Google mid-2025

    # xAI Grok (X/Twitter sentiment via live search — only model grounded on X)
    XAI_API_KEY: str = ""
    XAI_MODEL: str = "grok-4-fast"

    # Sign in with Google / Apple. The audiences an ID token may be issued for:
    # Google — the OAuth client IDs, comma-separated (web, iOS, Android);
    # Apple — the bundle ID for the iOS app (plus a Services ID if the web
    # ever offers it). A token for any other audience is rejected, which is
    # what stops a token minted for someone else's app being replayed here.
    GOOGLE_CLIENT_IDS: str = ""
    APPLE_CLIENT_IDS: str = "com.investmentai.app"

    # Twitter/X API v2
    TWITTER_BEARER_TOKEN: str = ""
    TWITTER_API_KEY: str = ""
    TWITTER_API_SECRET: str = ""
    TWITTER_ACCESS_TOKEN: str = ""
    TWITTER_ACCESS_TOKEN_SECRET: str = ""

    # Reddit
    REDDIT_CLIENT_ID: str = ""
    REDDIT_CLIENT_SECRET: str = ""
    REDDIT_USER_AGENT: str = "InvestmentAI/1.0"

    # News APIs
    NEWSAPI_KEY: str = ""
    ALPHA_VANTAGE_KEY: str = ""

    # Financial Modeling Prep — fundamentals + earnings (free tier: 250 req/day)
    FMP_API_KEY: str = ""

    # Alpaca Markets — reliable US market data + paper trading
    ALPACA_API_KEY: str = ""
    ALPACA_API_SECRET: str = ""
    ALPACA_PAPER: bool = True          # True = paper trading (safe default)
    ALPACA_PAPER_PORTFOLIO_VALUE: float = 100000.0  # virtual $100k portfolio

    # Polygon.io — previous-day OHLCV + ticker details (free tier, 15-min delay)
    POLYGON_API_KEY: str = ""

    # Finnhub — real-time quotes + company news + basic financials (free: 60 req/min)
    FINNHUB_API_KEY: str = ""

    # Telegram Bot — instant push notifications to a chat/channel
    TELEGRAM_BOT_TOKEN: str = ""
    TELEGRAM_BOT_USERNAME: str = "my_invest_ai_bot"  # for t.me deep links
    TELEGRAM_CHAT_ID: str = ""
    TELEGRAM_ADMIN_CHAT_ID: str = ""  # separate channel for ops alerts (engine failures, spend cap)

    # The product explains the stocks people follow (services/explanations.py).
    # Looking for stocks to buy is off: the weekly scan, the quarterly sweep and
    # the analysis of every company that reports. Over eight years no way of
    # choosing beat the index, and it was most of the bill.
    SCAN_MARKET_FOR_BUYS: bool = False
    # Reading X through Grok. xAI bills it per post found, so one look can cost
    # more than explaining a company.
    X_SEARCH_ENABLED: bool = False

    # What known news accounts post on X about followed stocks, through X's own
    # API (services/market_data/x_posts.py). It runs when TWITTER_BEARER_TOKEN
    # is set: the Bearer Token of an app at console.x.com. X charges for every
    # post that is read and nothing for a search that finds none. 0 switches
    # the reading off. The accounts are in order: the first four that still
    # post are read, and the others take the place of one that stops.
    X_NEWS_ACCOUNTS: str = "DeItaone,FirstSquawk,ReutersBiz,business,LiveSquawk,CNBC,financialjuice"
    X_MONTHLY_BUDGET_USD: float = 10.0
    X_POST_USD: float = 0.005
    X_USER_USD: float = 0.010

    # Operational guardrails
    # Everything the AI providers charge in a calendar month (UTC), together.
    # At this sum paid work stops until the next month.
    MONTHLY_AI_BUDGET_USD: float = 60.0
    DAILY_CLAUDE_BUDGET_USD: float = 0.0   # 0 = disabled; when >0, scans stop for the day once hit
    EST_COST_PER_FULL_ANALYSIS_USD: float = 0.20  # Claude+GPT+Grok per one full stock analysis

    # Grok x_search is billed per live search. Watching X in near-real-time is
    # the point, so there is deliberately NO daily cap by default — a viral post
    # must be caught while it matters, not hours later. What is controlled is
    # waste: the cache window is kept just under the 30-minute watcher cadence,
    # so it only collapses duplicate asks about the same symbol inside one cycle
    # and never delays detection.
    GROK_CACHE_TTL_MIN: int = 20
    DAILY_GROK_CALL_LIMIT: int = 0         # 0 = no cap (default). Emergency brake only.
    GROK_DAILY_ALERT_CALLS: int = 800      # alert-only: flags abnormal volume, never blocks

    # Twilio (SMS). Off, as on the screens (frontend/src/features.ts), until
    # Twilio takes the account's key again.
    SMS_ENABLED: bool = False
    TWILIO_ACCOUNT_SID: str = ""
    TWILIO_AUTH_TOKEN: str = ""
    TWILIO_FROM_NUMBER: str = ""

    # Brevo (Email) — used when set; free up to 300 emails a day. The sender
    # address must be verified in Brevo (Senders, Domains & Dedicated IPs).
    BREVO_API_KEY: str = ""
    BREVO_FROM_EMAIL: str = ""
    BREVO_FROM_NAME: str = "Investment AI"

    # SendGrid (Email) — fallback when Brevo is not set
    SENDGRID_API_KEY: str = ""
    SENDGRID_FROM_EMAIL: str = "noreply@investment-ai.com"
    SENDGRID_FROM_NAME: str = "Investment AI"

    # Subscriptions (RevenueCat, in front of the App Store and Play Store)
    # RevenueCat posts subscription events to /api/v1/billing/webhook/revenuecat
    # with this value in the Authorization header. The endpoint refuses to run
    # when it is unset — an unauthenticated version of it hands a free
    # subscription to anyone who finds the URL.
    REVENUECAT_WEBHOOK_SECRET: str = ""

    # Firebase (Push Notifications)
    FIREBASE_CREDENTIALS_PATH: str = "/app/secrets/firebase-credentials.json"
    FIREBASE_CREDENTIALS_JSON: str = ""  # JSON string env var, takes priority over path

    # Risk Management
    MAX_SINGLE_ASSET_EXPOSURE: float = 0.03  # 3% of portfolio per asset
    MAX_SECTOR_EXPOSURE: float = 0.20  # 20% per sector
    MAX_PORTFOLIO_RISK_SCORE: int = 80

    # Agent Configuration
    AGENT_SCAN_INTERVAL_SECONDS: int = 300  # 5 minutes
    FUNDAMENTAL_CONFIDENCE_THRESHOLD: float = 0.25
    SENIOR_APPROVAL_THRESHOLD: float = 0.30
    MAX_CONCURRENT_SCANS: int = 10
    MIN_EARNINGS_TRIGGER: int = 20  # stocks with fresh earnings needed to trigger quarterly scan

    # Market Hours (Israel Time UTC+3)
    TASE_OPEN_HOUR: int = 9
    TASE_CLOSE_HOUR: int = 17
    US_OPEN_HOUR_UTC: int = 14  # 9:30 ET = 14:30 UTC
    US_CLOSE_HOUR_UTC: int = 21  # 16:00 ET = 21:00 UTC

    # TASE API
    TASE_API_BASE_URL: str = "https://api.tase.co.il/api"
    MAYA_BASE_URL: str = "https://mayaapi.tase.co.il/api"

    # Frontend URL (for email links)
    FRONTEND_URL: str = "http://localhost:3000"

    # Websocket
    WS_HEARTBEAT_INTERVAL: int = 30

    # Notification message (Hebrew - generic external)
    NOTIFICATION_EXTERNAL_MESSAGE: str = "יש לך עדכון השקעות חדש. אנא היכנס למערכת לצפייה בפרטים."
    NOTIFICATION_EXTERNAL_MESSAGE_EN: str = "You have a new investment update. Please log in to view details."


settings = Settings()


#: The public site. Links in emails (password reset, email confirmation)
#: are built on it.
PUBLIC_SITE_URL = "https://eloquent-optimism-production-52cd.up.railway.app"


def public_site_url() -> str:
    """FRONTEND_URL when it is set to a real address, else the public site.

    The setting defaults to http://localhost:3000 for local development, and
    it was never set on the server — so every reset link sent pointed at
    localhost and opened "This site can't be reached" on the reader's own
    computer."""
    url = (settings.FRONTEND_URL or "").strip().rstrip("/")
    if not url or "localhost" in url or "127.0.0.1" in url:
        return PUBLIC_SITE_URL
    return url

