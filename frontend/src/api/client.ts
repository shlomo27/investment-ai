import axios, { AxiosInstance, AxiosRequestConfig } from "axios";
import {
  AuthResponse,
  User,
  Recommendation,
  Notification,
  WatchlistItem,
  RiskProfile,
  TechnicalAnalysis,
  ChartReading,
} from "../types";
import { isNative } from "../platform";

/**
 * On the web build this stays empty and every call is relative — nginx
 * proxies /api/ through to the backend (see nginx.conf.template).
 *
 * A native build has no nginx. The page is served from capacitor://localhost,
 * so a relative /api/v1/... resolves inside the app bundle and every request
 * 404s against a file that does not exist. VITE_API_URL must therefore be
 * baked in at build time for iOS and Android — it is set in codemagic.yaml.
 *
 * Failing loudly here matters: without it the app builds and installs fine
 * and then simply cannot log in, with nothing in the UI to say why.
 */
const BASE_URL = import.meta.env.VITE_API_URL || "";

if (isNative() && !BASE_URL) {
  console.error(
    "[api] VITE_API_URL is empty in a native build — every request will fail. " +
      "Set it to the absolute backend URL (https://…) before running `npx cap sync`."
  );
}

// ─── Axios Instance ──────────────────────────────────────────────────────────

const api: AxiosInstance = axios.create({
  baseURL: `${BASE_URL}/api/v1`,
  headers: {
    "Content-Type": "application/json",
  },
  timeout: 30000,
});

// ─── Request Interceptor: Attach JWT Token ───────────────────────────────────

api.interceptors.request.use(
  (config) => {
    const token = localStorage.getItem("access_token");
    if (token) {
      config.headers.Authorization = `Bearer ${token}`;
    }
    return config;
  },
  (error) => Promise.reject(error)
);

// ─── Response Interceptor: Handle Token Refresh ──────────────────────────────

let isRefreshing = false;
let failedQueue: Array<{
  resolve: (value: any) => void;
  reject: (reason?: any) => void;
}> = [];

const processQueue = (error: any, token: string | null = null) => {
  failedQueue.forEach((prom) => {
    if (error) {
      prom.reject(error);
    } else {
      prom.resolve(token);
    }
  });
  failedQueue = [];
};

api.interceptors.response.use(
  (response) => response,
  async (error) => {
    const originalRequest = error.config as AxiosRequestConfig & {
      _retry?: boolean;
    };

    // A 401 from a sign-in request means wrong credentials, not an expired
    // session. Treating it as one cleared storage and reloaded /login, so a
    // wrong password left an empty form with no message at all.
    const url = String(originalRequest?.url || "");
    const isAuthAttempt = /\/auth\/(login|register|social|2fa\/login|password-reset|refresh|verify-email)/.test(url);

    if (error.response?.status === 401 && !originalRequest._retry && !isAuthAttempt) {
      if (isRefreshing) {
        return new Promise((resolve, reject) => {
          failedQueue.push({ resolve, reject });
        })
          .then((token) => {
            originalRequest.headers!["Authorization"] = `Bearer ${token}`;
            return api(originalRequest);
          })
          .catch((err) => Promise.reject(err));
      }

      originalRequest._retry = true;
      isRefreshing = true;

      const refreshToken = localStorage.getItem("refresh_token");
      if (!refreshToken) {
        localStorage.clear();
        window.location.href = "/login";
        return Promise.reject(error);
      }

      try {
        const response = await axios.post(`${BASE_URL}/api/v1/auth/refresh`, {
          refresh_token: refreshToken,
        });
        const { access_token, refresh_token } = response.data;
        localStorage.setItem("access_token", access_token);
        localStorage.setItem("refresh_token", refresh_token);

        api.defaults.headers.common["Authorization"] = `Bearer ${access_token}`;
        processQueue(null, access_token);
        return api(originalRequest);
      } catch (refreshError) {
        processQueue(refreshError, null);
        localStorage.clear();
        window.location.href = "/login";
        return Promise.reject(refreshError);
      } finally {
        isRefreshing = false;
      }
    }

    return Promise.reject(error);
  }
);

// ─── Auth API ────────────────────────────────────────────────────────────────

export const authApi = {
  createDemoAccount: async (label: string): Promise<{
    email: string;
    password: string;
    label: string;
    already_existed: boolean;
  }> => {
    const response = await api.post("/auth/demo-account", { label });
    return response.data;
  },

  listDemoAccounts: async (): Promise<Array<{
    id: number;
    email: string;
    label: string;
    is_active: boolean;
    created_at: string;
    last_login_at: string | null;
    login_count: number;
  }>> => {
    const response = await api.get("/auth/demo-accounts");
    return response.data;
  },

  /** Admin only: sign-ups, activity, subscribers (real users, no demo/admin). */
  userStats: async (): Promise<{
    total: number;
    signups: { today: number; week: number; month: number };
    active: { today: number; week: number; month: number };
    pro: number;
    following: number;
    telegram: number;
    push: number;
    providers: Record<string, number>;
    languages: Record<string, number>;
    signups_by_day: [string, number][];
  }> => {
    const response = await api.get("/auth/admin/user-stats");
    return response.data;
  },

  revokeDemoAccount: async (id: number): Promise<any> => {
    const response = await api.post(`/auth/demo-accounts/${id}/revoke`);
    return response.data;
  },

  register: async (data: {
    email: string;
    password: string;
    full_name: string;
    phone?: string;
    preferred_language?: string;
    // The server rejects a registration without this. It records when the
    // account accepted the risk disclosure and which version it saw — for a
    // service publishing investment analysis that has to be evidenced, not
    // inferred from the fact that an account exists.
    accepted_terms: boolean;
    accepted_terms_version?: string;
  }): Promise<AuthResponse | { requires_verification: true; email: string }> => {
    const response = await api.post("/auth/register", { ...data, supports_verification: true });
    // A password sign-up gets no session until the emailed link is opened.
    if (response.data.requires_verification) return response.data;
    const { tokens } = response.data as AuthResponse;
    localStorage.setItem("access_token", tokens.access_token);
    localStorage.setItem("refresh_token", tokens.refresh_token);
    return response.data;
  },

  verifyEmail: async (token: string): Promise<AuthResponse> => {
    const response = await api.post<AuthResponse>("/auth/verify-email", { token });
    const { tokens } = response.data;
    localStorage.setItem("access_token", tokens.access_token);
    localStorage.setItem("refresh_token", tokens.refresh_token);
    return response.data;
  },

  resendVerification: async (email: string): Promise<void> => {
    await api.post("/auth/verify-email/resend", { email });
  },

  /**
   * Ask for a reset link. Resolves the same way whether or not the address
   * has an account — the server deliberately gives no signal either way, and
   * the UI must not invent one.
   */
  requestPasswordReset: async (email: string): Promise<{ ok: boolean }> => {
    const response = await api.post("/auth/password-reset/request", { email });
    return response.data;
  },

  confirmPasswordReset: async (
    token: string,
    newPassword: string
  ): Promise<{ ok: boolean }> => {
    const response = await api.post("/auth/password-reset/confirm", {
      token,
      new_password: newPassword,
    });
    return response.data;
  },

  login: async (email: string, password: string): Promise<AuthResponse | { requires_2fa: true; pre_auth_token: string }> => {
    const response = await api.post("/auth/login", { email, password });
    if (response.data.requires_2fa) return response.data;
    const { tokens } = response.data as AuthResponse;
    localStorage.setItem("access_token", tokens.access_token);
    localStorage.setItem("refresh_token", tokens.refresh_token);
    return response.data as AuthResponse;
  },

  complete2FALogin: async (preAuthToken: string, code: string): Promise<AuthResponse> => {
    const response = await api.post<AuthResponse>("/auth/2fa/login", null, {
      params: { pre_auth_token: preAuthToken, code },
    });
    const { tokens } = response.data;
    localStorage.setItem("access_token", tokens.access_token);
    localStorage.setItem("refresh_token", tokens.refresh_token);
    return response.data;
  },

  setup2FA: async (): Promise<{ secret: string; otp_uri: string; qr_code: string }> => {
    const response = await api.post("/auth/2fa/setup");
    return response.data;
  },

  enable2FA: async (code: string): Promise<void> => {
    await api.post("/auth/2fa/enable", null, { params: { code } });
  },

  disable2FA: async (code: string): Promise<void> => {
    await api.post("/auth/2fa/disable", null, { params: { code } });
  },

  logout: async (): Promise<void> => {
    try {
      await api.post("/auth/logout");
    } finally {
      localStorage.removeItem("access_token");
      localStorage.removeItem("refresh_token");
    }
  },

  getMe: async (): Promise<User> => {
    const response = await api.get<User>("/auth/me");
    return response.data;
  },

  updateProfile: async (data: Partial<User> & { push_token?: string }): Promise<User> => {
    const response = await api.put<User>("/auth/profile", data);
    return response.data;
  },

  /**
   * What the server says this account is entitled to.
   *
   * Called after a purchase and on resume. Deliberately asks the server
   * rather than trusting the store SDK on the device: the webhook is the only
   * thing that grants PRO, and the SDK's view can be optimistic or stale.
   */
  subscriptionStatus: async (): Promise<{
    tier: string;
    is_pro: boolean;
    expires_at: string | null;
    source: string | null;
    watchlist_limit: number | null;
    recommendation_limit: number | null;
    full_research: boolean;
  }> => {
    const response = await api.get("/billing/status");
    return response.data;
  },

  /**
   * Permanently delete the signed-in account. Required by both stores for
   * any app with sign-up; Apple checks for it by hand during review.
   */
  deleteAccount: async (password?: string): Promise<{ deleted: boolean }> => {
    // An account created by Apple/Google sign-in has no password its owner
    // knows; the server accepts the DELETE confirmation alone for those.
    const response = await api.post("/auth/account/delete", {
      password: password || null,
      confirm: "DELETE",
    });
    return response.data;
  },

  /** Sign in (or up) with an Apple / Google ID token, verified by the server. */
  social: async (
    provider: "apple" | "google",
    idToken: string,
    fullName?: string,
    preferredLanguage?: string
  ): Promise<(AuthResponse & { created: boolean }) | { requires_2fa: true; pre_auth_token: string }> => {
    const response = await api.post("/auth/social", {
      provider,
      id_token: idToken,
      full_name: fullName || null,
      preferred_language: preferredLanguage || null,
    });
    if (response.data.requires_2fa) return response.data;
    const { tokens } = response.data as AuthResponse;
    localStorage.setItem("access_token", tokens.access_token);
    localStorage.setItem("refresh_token", tokens.refresh_token);
    return response.data;
  },

  /** A social sign-up accepts the terms here — what the sign-up form does. */
  acceptTerms: async (data: { accepted_terms_version: string; phone?: string }): Promise<User> => {
    const response = await api.post<User>("/auth/accept-terms", {
      accepted_terms: true,
      accepted_terms_version: data.accepted_terms_version,
      phone: data.phone || null,
    });
    return response.data;
  },

  telegramLinkCode: async (): Promise<{ link: string; expires_in: number }> => {
    const response = await api.post("/auth/telegram/link-code");
    return response.data;
  },

  telegramStatus: async (): Promise<{ linked: boolean }> => {
    const response = await api.get("/auth/telegram/status");
    return response.data;
  },

  telegramUnlink: async (): Promise<{ linked: boolean }> => {
    const response = await api.delete("/auth/telegram/link");
    return response.data;
  },

  completeOnboarding: async (data: {
    risk_profile: RiskProfile;
    risk_score: number;
    investment_type: string;
    allows_volatile: boolean;
    allows_leveraged: boolean;
    allows_short: boolean;
    notification_email: boolean;
    notification_sms: boolean;
    notification_push: boolean;
  }): Promise<User> => {
    const response = await api.post<User>("/auth/onboarding", data);
    return response.data;
  },
};

// ─── Recommendations API ─────────────────────────────────────────────────────

export const recommendationsApi = {
  getRecommendations: async (
    statusFilter?: string,
    limit = 200,
    offset = 0
  ): Promise<Recommendation[]> => {
    const response = await api.get<Recommendation[]>("/recommendations/", {
      params: { status_filter: statusFilter, limit, offset },
    });
    return response.data;
  },

  getInbox: async (
    unreadOnly = false,
    limit = 50,
    offset = 0,
    notificationType?: string,
  ): Promise<Notification[]> => {
    const response = await api.get<Notification[]>("/recommendations/inbox", {
      params: {
        unread_only: unreadOnly,
        limit,
        offset,
        ...(notificationType ? { notification_type: notificationType } : {}),
      },
    });
    return response.data;
  },

  getHiddenCount: async (): Promise<{
    hidden_total: number;
    hidden_short: number;
    hidden_volatile: number;
  }> => {
    const response = await api.get("/recommendations/hidden-count");
    return response.data;
  },

  deleteNotification: async (notificationId: number): Promise<void> => {
    await api.delete(`/recommendations/inbox/${notificationId}`);
  },

  clearReadNotifications: async (): Promise<number> => {
    const response = await api.delete<{ deleted: number }>("/recommendations/inbox");
    return response.data.deleted;
  },

  markAllNotificationsRead: async (): Promise<number> =>
    (await api.post<{ read: number }>("/recommendations/inbox/read-all")).data.read,

  getUnreadCount: async (): Promise<number> => {
    const response = await api.get<{ unread_count: number }>(
      "/recommendations/unread-count"
    );
    return response.data.unread_count;
  },

  getRecommendation: async (id: number): Promise<Recommendation> => {
    const response = await api.get<Recommendation>(`/recommendations/${id}`);
    return response.data;
  },

  acknowledgeRecommendation: async (id: number): Promise<void> => {
    await api.post(`/recommendations/${id}/acknowledge`);
  },

  markNotificationRead: async (notificationId: number): Promise<void> => {
    await api.post(`/recommendations/inbox/${notificationId}/read`);
  },

  requestTechnicalAnalysis: async (
    recommendationId: number
  ): Promise<{ technical_analysis: TechnicalAnalysis }> => {
    const response = await api.post<{ technical_analysis: TechnicalAnalysis }>(
      `/recommendations/${recommendationId}/request-technical`
    );
    return response.data;
  },

  recomputeQuantModels: async (
    recommendationId: number
  ): Promise<{ quantitative_models: any }> => {
    const response = await api.post<{ quantitative_models: any }>(
      `/recommendations/${recommendationId}/recompute-quant-models`
    );
    return response.data;
  },
};

// ─── Market API ──────────────────────────────────────────────────────────────

export type MarketRegimeReason = {
  layer: "trend" | "stress" | "breadth" | "global";
  points: number;
  en: string;
  he: string;
  code?: string;
  vars?: Record<string, number | string>;
};
export type MarketRegimeReading = {
  regime: "HEALTHY" | "CORRECTION" | "STRESS";
  score: number;
  reasons: MarketRegimeReason[];
  as_of: string;
  since?: string;
};
export type MarketIndicator = {
  key: string;
  layer: "trend" | "stress" | "breadth" | "global";
  value: number | null;
  drawdown?: number | null;
  status: "ok" | "warn" | "alert" | "unknown";
  note?: string;
};
export type MarketRegimeDetail = {
  current: MarketRegimeReading | null;
  latest: MarketRegimeReading | null;
  pending: { regime: MarketRegimeReading["regime"]; count: number } | null;
  indicators: MarketIndicator[];
  series: {
    spy: [string, number, number | null, number | null][];
    vix: [string, number][];
    hy_spread: [string, number][];
  };
  history: { at: string; from: string | null; to: string; score: number;
             spy_1w_pct: number | null; spy_1m_pct: number | null }[];
  exposure: {
    followed: number;
    /** Followed stocks with a stop that is still current; absent on an older server. */
    with_stop?: number;
    near_stop: { symbol: string; price: number; stop: number; gap_pct: number }[];
    volatile: { symbol: string; beta: number }[];
  };
};

export const marketApi = {
  getRegime: async (): Promise<{ current: MarketRegimeReading | null }> => {
    const response = await api.get("/market/regime");
    return response.data;
  },

  getRegimeDetail: async (): Promise<MarketRegimeDetail> => {
    const response = await api.get("/market/regime/detail");
    return response.data;
  },

  search: async (query: string, exchange?: string): Promise<any[]> => {
    const response = await api.get<any[]>("/market/search", {
      params: { q: query, exchange },
    });
    return response.data;
  },

  searchTASE: async (query: string): Promise<any[]> => {
    const response = await api.get<any[]>("/market/tase/search", {
      params: { q: query },
    });
    return response.data;
  },

  simulateMorningBrief: async (): Promise<any> => {
    const response = await api.post("/market/simulate/morning-brief");
    return response.data;
  },

  /** Whether the scheduler is alive and when the technical scan next fires. */
  getSchedulerState: async (): Promise<any> => {
    const response = await api.get("/market/diagnostics/scheduler");
    return response.data;
  },

  explanations: async (): Promise<ExplanationsOverview> => (await api.get("/market/explanations", { timeout: 60000 })).data,

  runExplanations: async (): Promise<{ started: boolean }> => (await api.post("/market/explanations/run")).data,

  explanation: async (symbol: string): Promise<StockExplanation> =>
    (await api.get(`/market/explanations/${encodeURIComponent(symbol)}`, { timeout: 60000 })).data,

  getSignalState: async (symbol: string): Promise<any> => {
    const response = await api.get(`/market/diagnostics/signal-state/${symbol}`);
    return response.data;
  },

  getTaScanDiagnostics: async (): Promise<{
    ran: boolean;
    detail?: string;
    last_run?: string;
    minutes_ago?: number | null;
    scanned?: number;
    success?: number;
    alerted?: number;
    errors?: number;
    analyses_paused?: boolean;
    news_scan?: {
      last_run?: string;
      minutes_ago?: number | null;
      symbols?: number;
      news_alerts?: number;
      paused?: boolean;
    } | null;
  }> => {
    const response = await api.get("/market/diagnostics/ta-scan");
    return response.data;
  },

  /** Any user: are new AI analyses paused right now? */
  getAnalysesStatus: async (): Promise<{ paused: boolean }> => {
    const response = await api.get("/market/analyses/status");
    return response.data;
  },

  pauseAnalyses: async (hours: number, reason = ""): Promise<any> => {
    const response = await api.post("/market/analyses/pause", null, { params: { hours, reason } });
    return response.data;
  },

  resumeAnalyses: async (): Promise<any> => {
    const response = await api.delete("/market/analyses/pause");
    return response.data;
  },

  simulateTestNotification: async (): Promise<any> => {
    const response = await api.post("/market/simulate/test-notification");
    return response.data;
  },

  // Downloads a full data backup (one CSV per table, zipped). Railway keeps
  // volume backups behind the Pro plan, so this is the actual safety net.
  downloadBackup: async (): Promise<any> => {
    const response = await api.get("/backup/export", { responseType: "blob" });
    const url = window.URL.createObjectURL(new Blob([response.data]));
    const a = document.createElement("a");
    a.href = url;
    const stamp = new Date().toISOString().slice(0, 19).replace(/[:T]/g, "");
    a.download = `investment-ai-backup-${stamp}.zip`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.URL.revokeObjectURL(url);
    const mb = (response.data.size / (1024 * 1024)).toFixed(2);
    return { downloaded: true, size_mb: mb };
  },

  // Probes each price provider individually — free, no AI, answers "is it one
  // provider blocking us or are we down to nothing?"
  checkPriceSources: async (symbol: string): Promise<any> => {
    const response = await api.get("/market/diagnostics/price-sources", {
      params: { symbol },
    });
    return response.data;
  },
};

// ─── Watchlist API ────────────────────────────────────────────────────────────

export const watchlistApi = {
  getWatchlist: async (): Promise<WatchlistItem[]> => {
    const response = await api.get<WatchlistItem[]>("/watchlist/");
    return response.data;
  },

  addToWatchlist: async (data: {
    symbol: string;
    exchange?: string;
    alert_on_technical_signal?: boolean;
    notes?: string;
  }): Promise<WatchlistItem> => {
    const response = await api.post<WatchlistItem>("/watchlist/", data);
    return response.data;
  },

  removeFromWatchlist: async (id: number): Promise<void> => {
    await api.delete(`/watchlist/${id}`);
  },

  runTechnicalAnalysis: async (
    id: number
  ): Promise<{ technical_analysis: TechnicalAnalysis; workflow_status: string }> => {
    const response = await api.post(`/watchlist/${id}/technical-analysis`);
    return response.data;
  },

  setPriceAlert: async (
    id: number,
    alertPriceAbove?: number | null,
    alertPriceBelow?: number | null
  ): Promise<void> => {
    await api.put(`/watchlist/${id}/alert`, {
      alert_price_above: alertPriceAbove ?? null,
      alert_price_below: alertPriceBelow ?? null,
    });
  },
};

// ─── The List of 20 ───────────────────────────────────────────────────────────

/** Where a stock stands on its chart at the last close: backend services/situation.py. */
export type SituationEvent = "breaks_support" | "back_above_support" | "touches_support" | "breaks_resistance"
  | "back_below_resistance" | "touches_resistance" | "enters_bull" | "enters_bear";
export type Situation = {
  as_of: string; price: number; zone: "bull" | "bear";
  average: { price: number; away_pct: number } | null;
  support: { price: number; away_pct: number } | null; resistance: { price: number; away_pct: number } | null;
  event: SituationEvent | null; event_day: string | null; event_level: number | null;
  /** Of 100 stocks in this situation since 2019, how many were higher three months later. */
  past: { rose: number; any: number; cases: number } | null;
  /** The days of the last month on which it closed 10% or more lower, dividends counted. */ falls?: Array<{ day: string; pct: number }>;
};
export type MonthlyStock = { symbol: string; name: string; sector: string; place: number; price: number; since: string; new: boolean;
  /** How good the company is by its filings, against the others: 100 is the best. */ grade?: number | null;
  /** Its place by that among the `of` companies of its size. */ rank?: number; of?: number;
  /** The day by whose close it took another's place. */ joined?: string;
  /** null: the filings could not be read. */ warnings: string[] | null;
  /** Filed since the list was chosen, and much weaker by it. `grade` is then the new one. */ weaker?: { day: string; was: number; now: number } | null };
/** The newest list this reader may see: backend services/monthly_list.py. */
export type MonthlyList = { open: boolean; preview: boolean; /** The half-year it is for, by its first month, and its last month. */ month: string | null; until?: string;
  chosen_on?: string; size?: number; of?: number; stocks: MonthlyStock[]; left: Array<{ symbol: string; name: string }>; more: number;
  /** What was replaced in the last weeks, the newest first. */
  changes?: Array<{ day: string; reason: "fell" | "bought" | "stopped" | "renamed" | "owner"; pct: number | null; out: ListName; in: ListName }> };
type ListName = { symbol: string; name: string };
export type MonthlyAdmin = { month: string | null; choosing: boolean; /** Filings read for the choice, "300/500". */ read?: string | null;
  /** Chosen by the rule before this one, and about to be replaced. */ old_rule?: boolean; until?: string; chosen_on?: string; open?: boolean; of?: number; size?: number; explained?: number; warned?: number;
  replaced?: number; stocks?: Array<ListName & { grade: number }> };
/** Who would take a stock's place. */
export type Replacement = { out: ListName & { grade: number }; in: ListName & { grade: number; of: number } };
export type MonthlyResults = {
  months: Array<{ month: string; from: string; to: string; closed: boolean; ours: number; index: number; changes: number; unpriced: number;
    stocks: Array<{ symbol: string; ours: number; warnings: string[] | null; /** Replaced in that month. */ left?: boolean }> }>;
  line: Array<{ day: string; ours: number; index: number }>; ours: number; index: number; won: number; closed: number;
  worst: { month: string; ours: number; index: number } | null;
  warned: { n: number; gap: number } | null; clear: { n: number; gap: number } | null;
};
export type ReaderExplanation = ({ status: "ready" } & StockExplanation) | { status: "preparing" | "paused" | "no_data" | "not_covered" };

export const monthlyApi = {
  list: async (): Promise<MonthlyList> => (await api.get("/monthly-list/")).data,
  /** Of up to 80 stocks. One without a year of prices is left out. */
  situations: async (symbols: string[]): Promise<Record<string, Situation>> =>
    symbols.length ? (await api.get("/monthly-list/situations", { params: { symbols: symbols.join(",") }, timeout: 60000 })).data.situations : {},
  explanation: async (symbol: string): Promise<ReaderExplanation> =>
    (await api.get(`/watchlist/explanations/${encodeURIComponent(symbol)}`, { timeout: 90000 })).data,
  /** The chart of a US stock with its indicators, of the last quarter of an hour. */
  chart: async (symbol: string): Promise<ChartReading> =>
    (await api.get(`/watchlist/technical/${encodeURIComponent(symbol)}`, { timeout: 60000 })).data,
  admin: async (): Promise<MonthlyAdmin> => (await api.get("/monthly-list/admin")).data,
  results: async (): Promise<MonthlyResults> => (await api.get("/monthly-list/results", { timeout: 120000 })).data,
  make: async (): Promise<void> => { await api.post("/monthly-list/make"); },
  open: async (open: boolean): Promise<void> => { await api.post("/monthly-list/open", { open }); },
  /** The symbols that were added to the watchlist. */
  followAll: async (): Promise<string[]> => (await api.post("/monthly-list/follow", {}, { timeout: 60000 })).data.followed,
  /** `preparing`: ask again in a few seconds. */
  replacement: async (symbol: string): Promise<Replacement | { preparing: true }> =>
    (await api.get("/monthly-list/replacement", { params: { symbol }, timeout: 60000 })).data,
  replace: async (symbol: string, by: string): Promise<void> => { await api.post("/monthly-list/replace", { symbol, by }, { timeout: 60000 }); },
  contest: async (): Promise<Contest> => (await api.get("/monthly-list/contest", { timeout: 120000 })).data,
  /** Asks those who have not chosen for this month. */
  contestAgain: async (): Promise<void> => { await api.post("/monthly-list/contest"); },
  advice: async (): Promise<Advice> => (await api.get("/monthly-list/advice")).data,
  /** Asks those who have not answered. */
  askAdvice: async (): Promise<void> => { await api.post("/monthly-list/advice"); },
};

/** What someone's 20 stocks made since a day, and the index since then, in %. */
type Standing = { key: string; since: string | null; ours: number; index: number; lead: number; won: number; closed: number };
/** The AI models that choose stocks beside the list: backend services/contest.py. */
export type Contest = {
  since: string | null; month: string; choosing: boolean; list: Standing | null;
  players: Array<Standing & { name: string; model: string | null; month: string; market: string | null; usd: number;
    stocks: Array<{ symbol: string; name: string; why: string; new: boolean; /** This month, in %. */ made: number | null }> }>;
  waiting: Array<{ key: string; name: string; /** It is asked again by itself. */ can: boolean; /** What went wrong, "no key" or "budget". */ why: string | null }>;
};

/** The ways of choosing stocks that the AI models write: backend services/advice.py. */
export type Advice = {
  asking: boolean;
  advisers: Array<{ key: string; name: string; thinking: boolean; /** Halves of the years that it still has to answer on. */ left: string[]; /** It can be asked on them. */ can: boolean;
    /** Why it did not answer, "no key" or "budget". */ why: string | null;
    /** `owner`: its lines for the owner. `problem`: why its algorithm cannot be read by a program. `before`: why its first model did not answer. */
    answers: Array<{ half: string; model: string; usd: number; at: string; owner: string; rest: string; problem: string | null; before: string | null }> }>;
};

// ─── Quick alerts, for the admin ──────────────────────────────────────────────

export type XTrouble = "key" | "credits" | "access" | "busy" | "query" | "network" | "no key";
/** The connection to X: backend services/market_data/x_posts.py. */
export type XState = { connected: boolean; accounts: string[]; known: string[];
  /** When each account last posted, as it was at `looked_up`. */ posted?: Record<string, string | null>; looked_up?: string | null;
  /** Accounts that are not read, because they closed or stopped posting. */ dropped?: Array<{ name: string; posted: string | null; gone: boolean }>; last: { ok: boolean; why: XTrouble | ""; said: string; at: string } | null;
  /** Dollars this month, and posts today and still to be read today. */ spent: number; cap: number; today: number; left: number };
export type QuickAlerts = {
  /** Minutes between two looks. */ every: number;
  last: { at: string; stocks: number; x?: { read?: number; told?: number; off?: string; down?: XTrouble; failed?: string };
    moves?: { part?: "before" | "in" | "after" | null; priced?: number; market?: number; told?: number; failed?: string;
      top?: Array<{ symbol: string; move: number; times: number }> } } | null;
  alerts: Array<{ at: string; kind: "move" | "x"; symbol: string; text: string; users: number }>;
  x: XState;
};
export type XCheck = { ok: boolean; why: XTrouble | ""; said: string; state: XState; posts: Array<{ account: string | null; text: string; at: string; url: string }> };

export const quickAlertsApi = {
  admin: async (): Promise<QuickAlerts> => (await api.get("/quick-alerts/admin")).data,
  /** About 12 cents. */
  checkX: async (): Promise<XCheck> => (await api.post("/quick-alerts/x-check", undefined, { timeout: 45000 })).data,
};

// ─── Performance API ──────────────────────────────────────────────────────────

/** A company explained to someone who follows it: backend services/explanations.py. */
export type StockExplanation = {
  symbol: string; name: string | null; written_at: string; price: number | null;
  business: string | null; summary: string; price_view: string | null; strengths: string[]; risks: string[];
  watch: Array<{ text: string; date: string | null }>;
  facts: { statements_to: string | null; next_results: string | null; warnings: string[]; target: number | null; target_pct: number | null;
    pe: number | null; group_pe: number | null; sales_growth: number | null; profit_margin: number | null;
    trend: { vs_ma50: number | null; vs_ma200: number | null; year: number | null; market_year: number | null } };
};
export type ExplanationsOverview = {
  status: null | { state: "running" | "done" | "stopped"; done: number; total: number; no_data: number; error?: string; at: string };
  pause: { paused: boolean; until?: string }; waiting: number; cost_usd: number;
  spend: { month: string; total: number; cap: number; by: Record<string, number> };
  stocks: Array<{ symbol: string; name: string | null; status: "ok" | "no_data" | null; waiting: "new" | "better" | "month" | "moved" | "results" | null;
    written_at: string | null; cost_usd: number | null }>;
};

export const performanceApi = {
  getSummary: async (): Promise<any> => {
    const response = await api.get("/performance/summary");
    return response.data;
  },

  getHistory: async (limit = 50, outcomeOnly = false): Promise<any[]> => {
    const response = await api.get("/performance/history", {
      params: { limit, outcome_only: outcomeOnly },
    });
    return response.data;
  },

  getComparison: async (): Promise<any> => {
    const response = await api.get("/performance/comparison");
    return response.data;
  },
};

export default api;
