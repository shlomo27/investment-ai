import axios, { AxiosInstance, AxiosRequestConfig, AxiosResponse } from "axios";
import {
  AuthResponse,
  User,
  Token,
  PortfolioPosition,
  PortfolioSummary,
  Order,
  OrderType,
  Recommendation,
  Notification,
  WatchlistItem,
  RiskMetrics,
  RebalancingSuggestion,
  ExposureCheck,
  Asset,
  RiskProfile,
  TechnicalAnalysis,
  UniverseStats,
  UniversePool,
  ScreenerStatus,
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

// ─── Portfolio API ────────────────────────────────────────────────────────────

export const portfolioApi = {
  getPortfolio: async (): Promise<PortfolioPosition[]> => {
    const response = await api.get<PortfolioPosition[]>("/portfolio/");
    return response.data;
  },

  removePosition: async (symbol: string): Promise<{ removed: boolean; symbol: string }> => {
    const response = await api.delete(`/portfolio/${symbol}`);
    return response.data;
  },

  getSummary: async (): Promise<PortfolioSummary> => {
    const response = await api.get<PortfolioSummary>("/portfolio/summary");
    return response.data;
  },

  getRisk: async (): Promise<RiskMetrics> => {
    const response = await api.get<RiskMetrics>("/portfolio/risk");
    return response.data;
  },

  getRebalancingSuggestions: async (): Promise<RebalancingSuggestion[]> => {
    const response = await api.get<RebalancingSuggestion[]>("/portfolio/rebalancing");
    return response.data;
  },

  updateSettings: async (maxExposurePct: number): Promise<void> => {
    await api.post("/portfolio/settings", {
      max_single_asset_exposure_pct: maxExposurePct,
    });
  },

  getAssetPosition: async (symbol: string): Promise<PortfolioPosition> => {
    const response = await api.get<PortfolioPosition>(`/portfolio/${symbol}`);
    return response.data;
  },
};

// ─── Orders API ──────────────────────────────────────────────────────────────

export const ordersApi = {
  createOrder: async (data: {
    symbol: string;
    order_type: OrderType;
    quantity: number;
    price: number;
    recommendation_id?: number;
    notes?: string;
  }): Promise<Order> => {
    const response = await api.post<Order>("/orders/", data);
    return response.data;
  },

  getOrders: async (
    statusFilter?: string,
    limit = 50,
    offset = 0
  ): Promise<Order[]> => {
    const response = await api.get<Order[]>("/orders/", {
      params: { status_filter: statusFilter, limit, offset },
    });
    return response.data;
  },

  getOrder: async (orderId: number): Promise<Order> => {
    const response = await api.get<Order>(`/orders/${orderId}`);
    return response.data;
  },

  cancelOrder: async (orderId: number): Promise<void> => {
    await api.delete(`/orders/${orderId}`);
  },

  confirmOrder: async (orderId: number): Promise<Order> => {
    const response = await api.post<Order>(`/orders/${orderId}/confirm`);
    return response.data;
  },

  checkExposure: async (symbol: string, amount: number): Promise<ExposureCheck> => {
    const response = await api.get<ExposureCheck>("/orders/exposure-check", {
      params: { symbol, amount },
    });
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

  getScanActivity: async (days = 7): Promise<{
    days: number;
    total: number;
    shown: number;
    counts: Record<string, number>;
    confidence_stats: {
      count: number;
      min: number;
      max: number;
      median: number;
      mean: number;
      spread: number;
      stdev: number;
      buckets: Record<string, number>;
    } | null;
    items: Array<{
      id: number;
      symbol: string;
      recommendation_type: string;
      status: string;
      bucket: string;
      abort_reason: string | null;
      confidence_score: number;
      created_at: string | null;
      reason: string;
      trigger_type: string | null;
    }>;
  }> => {
    const response = await api.get("/recommendations/scan-activity", { params: { days } });
    return response.data;
  },

  getScanReason: async (id: number): Promise<string> =>
    (await api.get(`/recommendations/scan-activity/${id}/reason`)).data.reason,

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

  getAssetPool: async (params?: {
    activeOnly?: boolean;
    exchange?: string;
    riskLevel?: string;
    sector?: string;
  }): Promise<Asset[]> => {
    const response = await api.get<Asset[]>("/market/pool", {
      params: {
        active_only: params?.activeOnly ?? true,
        exchange: params?.exchange,
        risk_level: params?.riskLevel,
        sector: params?.sector,
      },
    });
    return response.data;
  },

  getAssetData: async (
    symbol: string,
    includeTechnical = false
  ): Promise<any> => {
    const response = await api.get(`/market/asset/${symbol}`, {
      params: { include_technical: includeTechnical },
    });
    return response.data;
  },

  addToPool: async (symbol: string, exchange: string): Promise<void> => {
    await api.post("/market/pool/add", null, {
      params: { symbol, exchange },
    });
  },

  getUniverseStats: async (): Promise<UniverseStats> => {
    const response = await api.get<UniverseStats>("/market/universe/stats");
    return response.data;
  },

  // Every stock in the scan pool with whatever analysis it already has.
  getUniversePool: async (): Promise<UniversePool> => {
    const response = await api.get<UniversePool>("/market/universe/pool");
    return response.data;
  },

  runScreener: async (): Promise<any> => {
    const response = await api.post("/market/universe/screen");
    return response.data;
  },

  getScreenerStatus: async (): Promise<ScreenerStatus> => {
    const response = await api.get<ScreenerStatus>("/market/universe/screen-status");
    return response.data;
  },

  loadUniverse: async (): Promise<any> => {
    const response = await api.post("/market/universe/load");
    return response.data;
  },

  scanPoolNow: async (): Promise<any> => {
    const response = await api.post("/market/pool/scan-now");
    return response.data;
  },

  getScanStatus: async (): Promise<any> => {
    const response = await api.get("/market/pool/scan-status");
    return response.data;
  },

  getEarningsStatus: async (): Promise<any> => {
    const response = await api.get("/market/earnings/status");
    return response.data;
  },

  checkEarningsNow: async (): Promise<any> => {
    const response = await api.post("/market/earnings/check-now");
    return response.data;
  },

  resetEarnings: async (): Promise<any> => {
    const response = await api.post("/market/earnings/reset");
    return response.data;
  },

  simulateMorningBrief: async (): Promise<any> => {
    const response = await api.post("/market/simulate/morning-brief");
    return response.data;
  },

  simulateDailyStatus: async (): Promise<any> => {
    const response = await api.post("/market/simulate/daily-status");
    return response.data;
  },

  simulateTaScan: async (): Promise<any> => {
    const response = await api.post("/market/simulate/ta-scan-now");
    return response.data;
  },

  runQuarterlyBatch: async (): Promise<any> => {
    const response = await api.post("/market/quarterly/run-batch");
    return response.data;
  },

  /** Whether the scheduler is alive and when the technical scan next fires. */
  getSchedulerState: async (): Promise<any> => {
    const response = await api.get("/market/diagnostics/scheduler");
    return response.data;
  },

  /** How often each kind of alert was right, a week and a month later. */
  getAlertOutcomes: async (): Promise<any> => {
    const response = await api.get("/market/diagnostics/alert-outcomes");
    return response.data;
  },

  getTelegramDiagnostics: async (): Promise<any> => {
    const response = await api.get("/market/diagnostics/telegram");
    return response.data;
  },

  explanations: async (): Promise<ExplanationsOverview> => (await api.get("/market/explanations", { timeout: 60000 })).data,

  runExplanations: async (): Promise<{ started: boolean }> => (await api.post("/market/explanations/run")).data,

  explanation: async (symbol: string): Promise<StockExplanation> =>
    (await api.get(`/market/explanations/${encodeURIComponent(symbol)}`, { timeout: 60000 })).data,

  /** Admin: the evidence analyses of these stocks would stand on. No AI. */
  evidence: async (symbols: string): Promise<EvidenceReport> => {
    const response = await api.get("/market/diagnostics/evidence", { params: { symbols }, timeout: 240000 });
    return response.data;
  },

  coverage: async (): Promise<{ status: any; result: { text: string; finished_at: string } | null }> => {
    const response = await api.get("/market/diagnostics/coverage");
    return response.data;
  },

  runCoverage: async (): Promise<any> => {
    const response = await api.post("/market/diagnostics/coverage/run");
    return response.data;
  },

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

  getAnalysesPause: async (): Promise<{
    paused: boolean;
    until?: string;
    reason?: string;
    seconds_left?: number | null;
  }> => {
    const response = await api.get("/market/analyses/pause");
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

  /** Fetch SEC issuer ids now. Returns coverage, not just a count. */
  backfillCiks: async (): Promise<any> => {
    const response = await api.post("/market/share-classes/backfill-cik");
    return response.data;
  },

  /** Why a symbol does or does not show a sibling listing. */
  diagnoseShareClasses: async (symbol: string): Promise<any> => {
    const response = await api.get("/market/share-classes/diagnose", {
      params: { symbol },
    });
    return response.data;
  },

  retireStaleRecommendations: async (): Promise<any> => {
    const response = await api.post("/market/recommendations/retire-stale");
    return response.data;
  },

  getQuarterlyStatus: async (): Promise<{
    active: boolean;
    quarter: string;
    total: number;
    done: number;
    remaining: number;
    progress_pct: number;
    batch_running: boolean;
  }> => {
    const response = await api.get("/market/quarterly/status");
    return response.data;
  },

  requeueReporters: async (): Promise<any> => {
    const response = await api.post("/market/quarterly/requeue-reporters");
    return response.data;
  },

  backfillBeta: async (): Promise<any> => {
    const response = await api.post("/market/universe/backfill-beta");
    return response.data;
  },

  getBackfillBetaStatus: async (): Promise<{
    running: boolean;
    done?: number;
    total?: number;
  }> => {
    const response = await api.get("/market/universe/backfill-beta/status");
    return response.data;
  },

  simulateTestNotification: async (): Promise<any> => {
    const response = await api.post("/market/simulate/test-notification");
    return response.data;
  },

  simulateTestAdminAlert: async (): Promise<any> => {
    const response = await api.post("/market/simulate/test-admin-alert");
    return response.data;
  },

  // Full real one-stock analysis to verify all 3 AI engines fire (1-3 min).
  // Runs in the background on the server and polls for the result, so it
  // survives mobile connections that can't hold a long request open.
  simulateAiEnginesCheck: async (symbol: string): Promise<any> => {
    await api.post("/market/simulate/ai-engines-check", null, { params: { symbol } });
    const deadline = Date.now() + 5 * 60 * 1000; // 5-min safety cap
    // small helper — avoids pulling in extra deps
    const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
    while (Date.now() < deadline) {
      await wait(5000);
      const { data } = await api.get("/market/simulate/ai-engines-status");
      if (data && data.running === false) return data;
    }
    throw new Error("AI engines check timed out (still running after 5 min)");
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

  getBackupStatus: async (): Promise<any> => {
    const response = await api.get("/backup/status");
    return response.data;
  },

  // What every earnings calendar says about one symbol, plus the verdict the
  // watcher reaches — explains a row that looks stuck.
  checkEarningsForSymbol: async (symbol: string): Promise<any> => {
    const response = await api.get(`/market/diagnostics/earnings/${symbol}`);
    return response.data;
  },

  // Probes each price provider individually — free, no AI, answers "is it one
  // provider blocking us or are we down to nothing?"
  checkPriceSources: async (symbol: string): Promise<any> => {
    const response = await api.get("/market/diagnostics/price-sources", {
      params: { symbol },
    });
    return response.data;
  },

  simulateCreatePosition: async (symbol: string, quantity = 10, price = 100): Promise<any> => {
    const response = await api.post("/market/simulate/create-test-position", null, {
      params: { symbol, quantity, price },
    });
    return response.data;
  },

  simulateRemovePosition: async (symbol: string): Promise<any> => {
    const response = await api.delete("/market/simulate/remove-test-position", {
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

  updateSettings: async (
    id: number,
    alertOnSignal: boolean,
    notes?: string
  ): Promise<void> => {
    await api.put(`/watchlist/${id}/settings`, null, {
      params: { alert_on_technical_signal: alertOnSignal, notes },
    });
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

// ─── Stocks of the month ──────────────────────────────────────────────────────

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
};
export type MonthlyStock = { symbol: string; name: string; sector: string; place: number; rise: number; price: number; since: string; new: boolean;
  /** How sound the company is by its filings, against the others: 100 is the soundest. Missing on lists of the first rule. */ grade?: number | null;
  /** null: the filings could not be read. */ warnings: string[] | null };
/** The newest list this reader may see: backend services/monthly_list.py. */
export type MonthlyList = { open: boolean; preview: boolean; month: string | null; chosen_on?: string; size?: number; of?: number;
  stocks: MonthlyStock[]; left: Array<{ symbol: string; name: string }>; more: number };
export type MonthlyAdmin = { month: string | null; choosing: boolean; /** Filings read for the choice, "300/900". */ read?: string | null;
  /** Chosen by the rule before this one, and about to be replaced. */ old_rule?: boolean; chosen_on?: string; open?: boolean; of?: number; size?: number; explained?: number; warned?: number };
export type MonthlyResults = {
  months: Array<{ month: string; from: string; to: string; closed: boolean; ours: number; index: number; changes: number; unpriced: number;
    stocks: Array<{ symbol: string; ours: number; warnings: string[] | null }> }>;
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
  admin: async (): Promise<MonthlyAdmin> => (await api.get("/monthly-list/admin")).data,
  results: async (): Promise<MonthlyResults> => (await api.get("/monthly-list/results", { timeout: 120000 })).data,
  make: async (): Promise<void> => { await api.post("/monthly-list/make"); },
  open: async (open: boolean): Promise<void> => { await api.post("/monthly-list/open", { open }); },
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

export type EvidenceReport = {
  required_pct: number;
  stocks: { symbol: string; pct: number; missing: string[]; sector?: string | null; errors: string[]; text: string;
    target?: number | null; target_pct?: number | null; view?: string | null; results_on?: string | null; ruled_out?: string[] }[];
};

export type QualityRow = {
  key?: string; he?: string; en?: string; section?: string;
  n: number; avg: number | null; low: number | null; high: number | null; beat_pct: number | null; clear: boolean;
  /** Against the stocks refused in the same weeks, and after 90 days. */
  same_week?: QualityRow; day90?: QualityRow; before?: QualityRow; after?: QualityRow;
};
type DuelAverage = { ours: number; index: number; calls: number };
/** The system's own buy calls against the S&P 500, in percent, to today. */
export type Duel = {
  first_call: string | null;
  result: null | (DuelAverage & {
    won: number; gap: { avg: number | null; low: number | null; high: number | null; clear: boolean };
    line: Array<{ day: string; ours: number; index: number }>; months: Array<DuelAverage & { month: string }>;
  });
  calls: Array<{ symbol: string; day: string; ours: number; index: number }>;
  published: number; states: Partial<Record<"counted" | "repeat" | "starting_list" | "fund" | "manual" | "unpriced" | "tel_aviv", number>>;
  with_repeats: DuelAverage | null; with_not_chosen: DuelAverage | null;
  wrong_prices: Array<{ symbol: string; day: string; stored: number; low: number; high: number }>;
};
type Measured = { avg: number | null; low: number | null; high: number | null; months: number };
type Figure = Measured & { key: string; he: string; en: string; early: number | null; late: number | null; holds: boolean };
export type EvidenceTest = {
  status: null | { state: "running" | "done" | "failed"; done: number; total: number; step?: string; error?: string; at: string };
  result: null | { months: number; from: string; to: string; stocks: number; dear_pct: number | null; finished_at: string;
    left: number; left_found: number; covered_pct: number | null;
    figures: Figure[]; together?: Figure[];
    rules: Array<Measured & { rule: string; stocks: number }> };
};
type ReplayWorth = { calls: number; ours: number | null; index: number | null; won: number };
type ReplayLevel = ReplayWorth & { month: ReplayWorth };
export type ReplayPart = {
  levels: Record<"ranking" | "rules" | "approved" | "refused", ReplayLevel>;
  /** What to show like the published calls: the approved ones, or all that could be. */
  view: { of: "approved" | "rules"; result: Duel["result"]; calls?: Duel["calls"] };
  open: number; judged: number; skipped: number; targets: number;
  calls?: Array<{ id: number; symbol: string; day: string; score: number | null; approved: boolean; ours: number | null; index: number | null }>;
};
/** The new system on past days. `current`: judged by today's rules. */
export type ReplayReport = {
  status: null | { job: "look" | "committee"; state: "running" | "done" | "failed"; done: number; total: number; error?: string; at: string };
  cost_each_usd: number; ready: boolean; days: string[]; current: boolean; learn: ReplayPart | null; exam: ReplayPart | null;
};
type ExperimentResult = {
  weeks: number; stocks: number; positive: number; link: number | null; positive_vs_rest: number | null;
  spread: { avg: number | null; low: number | null; high: number | null };
  verdict: "waiting" | "works" | "no_edge" | "unclear";
};
export type ExperimentReport = {
  plan: { weeks: number; per_week: number; cost_usd: number; cost_week_usd: number; wanted_pct: number; cost_pct: number };
  experiment: null | { started_at: string; stopped: boolean; running: boolean; week: number; weeks: number; analysed: number;
    skipped: number; planned: number; positive: number; spent_usd: number; versions: number };
  day30?: ExperimentResult; day60?: ExperimentResult;
};
export type QualityReport = {
  calls: { calls: number; kinds: QualityRow[]; verdicts: QualityRow[]; sectors: QualityRow[]; horizons: (QualityRow & { days: number })[] };
  pool: null | { months: number; from: string; to: string; stocks: number; left_market: number; cost_pct: number; winner: string | null; live?: Array<{ month: string; ours: number; index: number }>;
    rules: (QualityRow & { early: number | null; late: number | null; turnover_pct: number | null;
      years: Record<string, number | null> })[] };
  pool_error?: string; finished_at: string;
};

/** One month of the track-record check. "assumed" counts results whose stored
 *  market figure is the 10%-a-year stand-in; "_30" is the close of day 30. */
export interface OutcomeAudit {
  month: string; calls: number; stocks: number; sells: number;
  days_min: number; days_median: number; days_max: number;
  win_rate: number | null; avg_return: number | null; avg_market: number | null;
  real_market: number | null; assumed_market: number;
  win_rate_30: number | null; avg_return_30: number | null; avg_market_30: number | null; measured_30: number;
  /** What the results page shows: each stock once per 30 days, at day 30. */
  once_n: number; once_win_rate: number | null; once_return: number | null; once_market: number | null;
}

export type BacktestStat = { n: number; hit_pct: number; avg: number; median: number;
  avg_vs_spy: number | null; beat_spy_pct: number | null };
export type BacktestBlock = { n: number; h5?: BacktestStat; h20?: BacktestStat; h60?: BacktestStat;
  drawdown20?: Record<string, number>; stopped_then_recovered?: Record<string, number> };
export type BacktestSide = { all: BacktestBlock; by_strength: Record<string, BacktestBlock>;
  by_trend: Record<string, BacktestBlock>; by_market: Record<string, BacktestBlock>;
  by_year: Record<string, BacktestBlock> };
export type BacktestReport = {
  meta: { years: number; symbols: string[]; skipped: string[]; from: string | null; to: string | null;
    finished_at: string; entry: string; horizons: number[] };
  baseline: { n: number; h20_avg: number | null; h20_up_pct: number | null; h20_vs_spy: number | null };
  buy: BacktestSide; sell: BacktestSide;
  buy_by_symbol: { best: { symbol: string; n: number; avg_vs_spy_20d: number }[];
    worst: { symbol: string; n: number; avg_vs_spy_20d: number }[] };
};

/** Today's rules beside the same rules with the missing indicators added. */
export type BacktestCompare = {
  meta: BacktestReport["meta"]; baseline: BacktestReport["baseline"];
  current: BacktestCompareSide; full: BacktestCompareSide;
  days: number; differ_pct: number | null; opposite_pct: number | null;
};
type BacktestCompareSide = Record<"buy" | "sell", { all: BacktestBlock; by_year: Record<string, BacktestBlock> }>;

export const performanceApi = {
  signalBacktest: async (): Promise<{ status: any; result: BacktestReport | null; compare?: BacktestCompare | null }> => {
    const response = await api.get("/performance/signal-backtest");
    return response.data;
  },

  runSignalBacktest: async (body: { years?: number; max_symbols?: number; symbols?: string[]; compare?: boolean }): Promise<any> => {
    const response = await api.post("/performance/signal-backtest/run", body);
    return response.data;
  },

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

  duel: async (start?: string, end?: string): Promise<Duel> =>
    (await api.get("/performance/duel", { params: { start, end }, timeout: 120000 })).data,

  evidenceTest: async (): Promise<EvidenceTest> => (await api.get("/performance/evidence-test")).data,

  runEvidenceTest: async (): Promise<any> => (await api.post("/performance/evidence-test/run")).data,

  replay: async (): Promise<ReplayReport> => (await api.get("/performance/replay", { timeout: 120000 })).data,

  lookReplay: async (): Promise<any> => (await api.post("/performance/replay/look")).data,

  runReplay: async (count: number): Promise<any> =>
    (await api.post("/performance/replay/run", null, { params: { count } })).data,

  replayReason: async (id: number): Promise<{ why?: string; against?: string; thesis?: string }> =>
    (await api.get(`/performance/replay/${id}`, { timeout: 60000 })).data,

  experiment: async (): Promise<ExperimentReport> => {
    const response = await api.get("/performance/experiment", { timeout: 90000 });
    return response.data;
  },

  startExperiment: async (): Promise<any> => (await api.post("/performance/experiment/start")).data,

  stopExperiment: async (): Promise<any> => (await api.post("/performance/experiment/stop")).data,

  qualityTests: async (): Promise<{ status: any; result: QualityReport | null }> => {
    const response = await api.get("/performance/quality-tests");
    return response.data;
  },

  runQualityTests: async (): Promise<any> => {
    const response = await api.post("/performance/quality-tests/run");
    return response.data;
  },

  /** Admin: how the track record was measured. Reads many price histories. */
  audit: async (): Promise<{ months: OutcomeAudit[]; total: OutcomeAudit | null }> => {
    const response = await api.get("/performance/audit", { timeout: 90000 });
    return response.data;
  },

  getComparison: async (): Promise<any> => {
    const response = await api.get("/performance/comparison");
    return response.data;
  },

  getTimeline: async (): Promise<any[]> => {
    const response = await api.get("/performance/timeline");
    return response.data;
  },

  getPortfolioHistory: async (days = 90): Promise<any[]> => {
    const response = await api.get("/performance/portfolio-history", {
      params: { days },
    });
    return response.data;
  },

  snapshotNow: async (): Promise<any> => {
    const response = await api.post("/performance/snapshot-now");
    return response.data;
  },

  trackNow: async (): Promise<any> => {
    const response = await api.post("/performance/track-now");
    return response.data;
  },

  getBacktest: async (initialCapital = 100000): Promise<any> => {
    const response = await api.get("/performance/backtest", {
      params: { initial_capital: initialCapital },
    });
    return response.data;
  },
};

// ─── Enhanced Market API additions ───────────────────────────────────────────

export const marketExtApi = {
  getEarningsCalendar: async (symbols?: string, daysAhead = 14): Promise<any[]> => {
    const response = await api.get("/market/earnings-calendar", {
      params: { symbols, days_ahead: daysAhead },
    });
    return response.data;
  },

  getSectors: async (): Promise<any> => {
    const response = await api.get("/market/sectors");
    return response.data;
  },

  compareStocks: async (symbols: string[], exchange = "NASDAQ"): Promise<any> => {
    const response = await api.post("/market/compare", { symbols, exchange });
    return response.data;
  },

  getInsiderActivity: async (symbol: string): Promise<any> => {
    const response = await api.get(`/market/insider/${symbol}`);
    return response.data;
  },

  getSecFilings: async (symbol: string): Promise<any> => {
    const response = await api.get(`/market/sec-filings/${symbol}`);
    return response.data;
  },
};

export default api;
