import axios from "axios";

import type {
    CalibrationResponse,
    ChatSessionDetail,
    ChatSessionSummary,
    CoachDecisionType,
    CoachRespondResponse,
    CoverageMapResponse,
    DashboardFilters,
    DashboardPayload,
    DiagnosisResponse,
    FailuresResponse,
    FiltersResponse,
    JournalListResponse,
    JournalScorecard,
    JournalEntry,
    LogsResponse,
    MirrorResponse,
    OverviewResponse,
    PortfolioHealthResponse,
    PortfolioOverviewResponse,
    RegimeResponse,
    RevisitRespondResponse,
    ScenariosAllResponse,
    SendChatResponse,
    StartCoachSessionResponse,
    StartRevisitResponse,
    StockRankingsResponse,
    TargetedPredictionsResponse,
} from "@/lib/types";
import { getSupabaseClient } from "@/lib/supabase";

const api = axios.create({
    baseURL: process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000",
    timeout: 15000,
    withCredentials: true,  // required so browser stores Set-Cookie from cross-origin API responses
});

// Inject the Supabase JWT on every request so the FastAPI middleware can verify it.
api.interceptors.request.use(async (config) => {
    const { data } = await getSupabaseClient().auth.getSession();
    const token = data.session?.access_token;
    if (token) {
        config.headers = config.headers ?? {};
        config.headers["Authorization"] = `Bearer ${token}`;
    }
    return config;
});

function sanitizeFilters(filters: DashboardFilters) {
    const params = new URLSearchParams();

    if (filters.symbol) {
        params.set("symbol", filters.symbol);
    }
    if (typeof filters.horizon === "number") {
        params.set("horizon", String(filters.horizon));
    }
    if (filters.start_date) {
        params.set("start_date", filters.start_date);
    }
    if (filters.end_date) {
        params.set("end_date", filters.end_date);
    }

    return params;
}

function sanitizeRankingFilters(filters: DashboardFilters) {
    const params = new URLSearchParams();

    if (typeof filters.horizon === "number") {
        params.set("horizon", String(filters.horizon));
    }
    if (filters.start_date) {
        params.set("start_date", filters.start_date);
    }
    if (filters.end_date) {
        params.set("end_date", filters.end_date);
    }

    return params;
}

// ---------------------------------------------------------------------------
// Portfolio / broker types
// ---------------------------------------------------------------------------

export interface HoldingItem {
    symbol: string;
    exchange: string;
    isin: string | null;
    qty: number;
    avg_price: number;
    ltp: number;
    pnl: number;
    day_change: number;
}

export interface HoldingsResponse {
    holdings: HoldingItem[];
    as_of: string;
    stale: boolean;
}

export interface PositionItem {
    symbol: string;
    exchange: string;
    product: string;
    qty: number;
    overnight_qty: number;
    buy_price: number;
    sell_price: number;
    pnl: number;
    unrealised: number;
    realised: number;
}

export interface PositionsResponse {
    positions: PositionItem[];
    as_of: string;
}

export interface AccountSummary {
    broker: string;
    broker_user_id: string;
    status: "active" | "expired" | "revoked";
    token_expires_at: string;
    last_synced_at: string | null;
}

export interface ConnectResponse {
    oauth_url: string;
    state: string;
}

// ---------------------------------------------------------------------------
// Broker / portfolio API calls
// ---------------------------------------------------------------------------

export async function fetchBrokerAccounts(): Promise<AccountSummary[]> {
    const res = await api.get<AccountSummary[]>("/broker/accounts");
    return res.data;
}

export async function initiateConnect(broker = "zerodha"): Promise<ConnectResponse> {
    const res = await api.post<ConnectResponse>(`/broker/${broker}/connect`);
    return res.data;
}

export async function initiateReauth(broker = "zerodha"): Promise<ConnectResponse> {
    const res = await api.post<ConnectResponse>(`/broker/${broker}/reauth`);
    return res.data;
}

export interface GrowwConnectResponse {
    connected: boolean;
    broker_user_id: string;
}

// Groww is credential-based (not a login redirect): connect with an API key +
// TOTP seed. The backend generates + stores the token and auto-refreshes daily.
export async function connectGrowwCredentials(
    apiKey: string,
    totpSeed: string,
): Promise<GrowwConnectResponse> {
    const res = await api.post<GrowwConnectResponse>("/broker/groww/connect-credentials", {
        api_key: apiKey,
        totp_seed: totpSeed,
    });
    return res.data;
}

export async function disconnectBroker(broker = "zerodha"): Promise<void> {
    await api.delete(`/broker/${broker}/disconnect`);
}

export async function triggerBrokerSync(broker = "zerodha"): Promise<{ syncing: boolean; message: string }> {
    const res = await api.post(`/broker/${broker}/sync`);
    return res.data;
}

export interface SyncStatus {
    holdings_count: number;
    last_synced_at: string | null;
    trade_rows_today: number;
}

export async function fetchSyncStatus(broker = "zerodha"): Promise<SyncStatus> {
    const res = await api.get<SyncStatus>(`/broker/${broker}/sync-status`);
    return res.data;
}

export async function fetchHoldings(): Promise<HoldingsResponse> {
    const res = await api.get<HoldingsResponse>("/portfolio/holdings");
    return res.data;
}

export async function fetchPositions(): Promise<PositionsResponse> {
    const res = await api.get<PositionsResponse>("/portfolio/positions");
    return res.data;
}

// ---------------------------------------------------------------------------
// Home 'Try Asking' suggestions (public — news-driven, no auth)
// ---------------------------------------------------------------------------

export interface HomeSuggestion {
    text: string;
    tag: string;
}

export async function fetchSuggestions(limit = 6): Promise<HomeSuggestion[]> {
    const res = await api.get<{ suggestions: HomeSuggestion[] }>(`/suggestions?limit=${limit}`);
    return res.data.suggestions;
}

// ---------------------------------------------------------------------------
// Console import types and API calls (P1.2)
// ---------------------------------------------------------------------------

export interface ImportJobStatus {
    job_id: string;
    status: "pending" | "running" | "done" | "failed";
    rows_imported: number;
    errors: string[];
}

export interface TradeItem {
    symbol: string;
    exchange: string;
    side: "buy" | "sell";
    qty: number;
    price: number;
    trade_ts: string;
    source: string;
}

export interface TradeHistoryResponse {
    trades: TradeItem[];
    page: number;
    total: number;
}

export async function importTradeHistory(file: File): Promise<{ job_id: string }> {
    const form = new FormData();
    form.append("file", file);
    const res = await api.post<{ job_id: string }>("/portfolio/history/import", form, {
        headers: { "Content-Type": "multipart/form-data" },
    });
    return res.data;
}

export async function fetchImportJobStatus(jobId: string): Promise<ImportJobStatus> {
    const res = await api.get<ImportJobStatus>(`/portfolio/history/import/${encodeURIComponent(jobId)}`);
    return res.data;
}

export async function fetchTradeHistory(symbol = "", page = 1): Promise<TradeHistoryResponse> {
    const params = new URLSearchParams();
    if (symbol) params.set("symbol", symbol);
    params.set("page", String(page));
    const res = await api.get<TradeHistoryResponse>(`/portfolio/history?${params.toString()}`);
    return res.data;
}

// ---------------------------------------------------------------------------
// (existing functions below)
// ---------------------------------------------------------------------------

export async function fetchCoverageMap(): Promise<CoverageMapResponse> {
    const res = await api.get<CoverageMapResponse>("/targeted/coverage");
    return res.data;
}

export async function fetchTargetedPredictions(symbol: string): Promise<TargetedPredictionsResponse> {
    const res = await api.get<TargetedPredictionsResponse>(`/targeted/${encodeURIComponent(symbol)}`);
    return res.data;
}

export async function fetchScenarios(symbol: string): Promise<ScenariosAllResponse> {
    const res = await api.get<ScenariosAllResponse>(`/scenarios/${encodeURIComponent(symbol)}`);
    return res.data;
}

export async function fetchPortfolioScenario(
    horizon = 21,
): Promise<import("@/lib/types").ScenarioResponse> {
    const res = await api.get("/scenarios/portfolio", { params: { horizon } });
    return res.data;
}

// ---------------------------------------------------------------------------
// P3.2 — Rebalancing Copilot
// ---------------------------------------------------------------------------

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export async function fetchRebalanceAnalysis(req: { target_weights?: Record<string, number> | null; max_drift_pct?: number }): Promise<any> {
    const res = await api.post("/rebalance/analyze", req);
    return res.data;
}

// ---------------------------------------------------------------------------
// P3.3 — MF/SIP Review
// ---------------------------------------------------------------------------

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export async function fetchMfReview(): Promise<any> {
    const res = await api.get("/mf/review");
    return res.data;
}

export async function fetchMirror(userId: string, fy?: string): Promise<MirrorResponse> {
    const params = new URLSearchParams();
    if (fy) params.set("fy", fy);
    const res = await api.get<MirrorResponse>(`/mirror/${encodeURIComponent(userId)}?${params.toString()}`);
    return res.data;
}

export async function refreshMirror(userId: string, fy?: string): Promise<MirrorResponse> {
    const params = new URLSearchParams();
    if (fy) params.set("fy", fy);
    const res = await api.post<MirrorResponse>(`/mirror/${encodeURIComponent(userId)}/refresh?${params.toString()}`);
    return res.data;
}

export async function fetchDashboardData(filters: DashboardFilters): Promise<DashboardPayload> {
    const params = sanitizeFilters(filters);
    const rankingParams = sanitizeRankingFilters(filters);

    const [
        filterOptions,
        overview,
        calibration,
        regime,
        failures,
        diagnosis,
        logs,
        stockRankings,
    ] = await Promise.all([
        api.get<FiltersResponse>("/metrics/filters"),
        api.get<OverviewResponse>(`/metrics/overview?${params.toString()}`),
        api.get<CalibrationResponse>(`/metrics/calibration?${params.toString()}`),
        api.get<RegimeResponse>(`/metrics/regime?${params.toString()}`),
        api.get<FailuresResponse>(`/metrics/failures?${params.toString()}`),
        api.get<DiagnosisResponse>(`/metrics/diagnosis?${params.toString()}`),
        api.get<LogsResponse>(`/metrics/logs?${params.toString()}`),
        api.get<StockRankingsResponse>(`/metrics/stock-rankings?${rankingParams.toString()}`),
    ]);

    return {
        filterOptions: filterOptions.data,
        overview: overview.data,
        calibration: calibration.data,
        regime: regime.data,
        failures: failures.data,
        diagnosis: diagnosis.data,
        logs: logs.data,
        stockRankings: stockRankings.data,
    };
}
// ---------------------------------------------------------------------------
// Chat — P1.8
// ---------------------------------------------------------------------------

export async function sendChat(
    message: string,
    sessionId: string | null,
    tier: string = "free",
): Promise<SendChatResponse> {
    const res = await api.post<SendChatResponse>("/chat", {
        message,
        session_id: sessionId,
        tier,
    }, {
        // A chat turn is an agentic LLM call (tool-calling loop + possible
        // output-guard regeneration), not a fast data fetch — it needs far more
        // than the 15s global default or slow turns abort mid-flight.
        timeout: 60000,
    });
    return res.data;
}

export async function fetchChatSessions(): Promise<ChatSessionSummary[]> {
    const res = await api.get<{ sessions: ChatSessionSummary[] }>("/chat/sessions");
    return res.data.sessions;
}

export async function fetchChatSession(sessionId: string): Promise<ChatSessionDetail> {
    const res = await api.get<ChatSessionDetail>(`/chat/sessions/${sessionId}`);
    return res.data;
}

export async function renameChatSession(
    sessionId: string,
    title: string,
): Promise<{ session_id: string; title: string }> {
    const res = await api.patch<{ session_id: string; title: string }>(
        `/chat/sessions/${sessionId}`,
        { title },
    );
    return res.data;
}

export async function deleteChatSession(sessionId: string): Promise<void> {
    await api.delete(`/chat/sessions/${sessionId}`);
}

// ---------------------------------------------------------------------------
// Coach — P1.10
// ---------------------------------------------------------------------------

export async function startCoachSession(
    decisionType: CoachDecisionType,
    symbol: string,
    quantity?: number | null,
): Promise<StartCoachSessionResponse> {
    const res = await api.post<StartCoachSessionResponse>("/coach/session", {
        decision_type: decisionType,
        symbol,
        quantity: quantity ?? null,
    });
    return res.data;
}

export async function respondToCoach(
    sessionId: string,
    userMessage: string,
    reasonTags?: string[] | null,
): Promise<CoachRespondResponse> {
    const res = await api.post<CoachRespondResponse>(
        `/coach/session/${encodeURIComponent(sessionId)}/respond`,
        {
            user_message: userMessage,
            reason_tags: reasonTags ?? null,
        },
    );
    return res.data;
}

// ---------------------------------------------------------------------------
// Journal — P1.11
// ---------------------------------------------------------------------------

export async function fetchJournalEntries(params?: {
    limit?: number;
    offset?: number;
    symbol?: string;
    decision_type?: string;
}): Promise<JournalListResponse> {
    const res = await api.get<JournalListResponse>("/journal", { params });
    return res.data;
}

export async function fetchJournalScorecard(): Promise<JournalScorecard> {
    const res = await api.get<JournalScorecard>("/journal/scorecard");
    return res.data;
}

export async function fetchJournalEntry(journalId: string): Promise<JournalEntry> {
    const res = await api.get<JournalEntry>(`/journal/${encodeURIComponent(journalId)}`);
    return res.data;
}

export async function startRevisitSession(journalId: string): Promise<StartRevisitResponse> {
    const res = await api.post<StartRevisitResponse>(
        `/journal/${encodeURIComponent(journalId)}/revisit`,
    );
    return res.data;
}

export async function respondToRevisit(
    journalId: string,
    sessionId: string,
    userMessage: string,
): Promise<RevisitRespondResponse> {
    const res = await api.post<RevisitRespondResponse>(
        `/journal/${encodeURIComponent(journalId)}/revisit/respond`,
        { session_id: sessionId, user_message: userMessage },
    );
    return res.data;
}

// ---------------------------------------------------------------------------
// Portfolio Health — P1.12
// ---------------------------------------------------------------------------

export async function fetchPortfolioHealth(): Promise<PortfolioHealthResponse> {
    const res = await api.get<PortfolioHealthResponse>("/portfolio/health");
    return res.data;
}

// ---------------------------------------------------------------------------
// Connected Portfolio Overview — Task 1.3
// ---------------------------------------------------------------------------

export async function fetchPortfolioOverview(): Promise<PortfolioOverviewResponse> {
    const res = await api.get<PortfolioOverviewResponse>("/portfolio/overview");
    return res.data;
}

// ---------------------------------------------------------------------------
// Digest — Position Detail (Task 1.5)
// ---------------------------------------------------------------------------

export async function fetchDigest(symbol: string): Promise<Record<string, unknown>> {
    const res = await api.get<Record<string, unknown>>(`/digest/${encodeURIComponent(symbol)}`);
    return res.data;
}

// ---------------------------------------------------------------------------
// Guardian — P2.1
// ---------------------------------------------------------------------------

export async function fetchGuardianEvents(unreadOnly = false): Promise<{ events: import("@/components/guardian/GuardianAlertCard").GuardianEvent[]; count: number }> {
    const res = await api.get("/guardian/events", { params: { unread_only: unreadOnly } });
    return res.data;
}

export async function ackGuardianEvent(eventId: string): Promise<{ acknowledged: boolean }> {
    const res = await api.post(`/guardian/events/${encodeURIComponent(eventId)}/ack`);
    return res.data;
}

export async function fetchGuardianSettings(): Promise<Record<string, unknown>> {
    const res = await api.get("/guardian/settings");
    return res.data;
}

export async function updateGuardianSettings(settings: {
    revenge_trade_window_minutes?: number;
    oversize_threshold_pct?: number;
    concentration_threshold_pct?: number;
    enabled?: boolean;
}): Promise<{ updated: boolean }> {
    const res = await api.put("/guardian/settings", settings);
    return res.data;
}

// ---------------------------------------------------------------------------
// Tax Engine — P2.2
// ---------------------------------------------------------------------------

export async function fetchTaxSummary(fy = ""): Promise<// eslint-disable-next-line @typescript-eslint/no-explicit-any
any> {
    const res = await api.get("/portfolio/tax/summary", { params: fy ? { fy } : {} });
    return res.data;
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export async function fetchTaxLots(fy = "", rebuild = false): Promise<any> {
    const res = await api.get("/portfolio/tax/lots", { params: { ...(fy ? { fy } : {}), rebuild } });
    return res.data;
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export async function fetchHarvestRecommendations(fy = ""): Promise<any> {
    const res = await api.get("/portfolio/tax/harvest", { params: fy ? { fy } : {} });
    return res.data;
}

// ---------------------------------------------------------------------------
// P2.4 — Holdings-Aware Daily Brief
// ---------------------------------------------------------------------------

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export async function fetchDailyBrief(forceRefresh = false): Promise<any> {
    const res = await api.get("/brief/today", { params: forceRefresh ? { force_refresh: true } : {} });
    return res.data;
}

// ---------------------------------------------------------------------------
// P2.5 — Portfolio Event Calendar
// ---------------------------------------------------------------------------

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export async function fetchPortfolioEvents(days = 21): Promise<any> {
    const res = await api.get("/events/portfolio", { params: { days } });
    return res.data;
}

// ---------------------------------------------------------------------------
// P2.6 — XIRR vs Benchmark
// ---------------------------------------------------------------------------

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export async function fetchXirrVsBenchmark(fy = ""): Promise<any> {
    const res = await api.get("/portfolio/xirr", { params: fy ? { fy } : {} });
    return res.data;
}

// ---------------------------------------------------------------------------
// P3.4 — Thesis-Drift Detector
// ---------------------------------------------------------------------------

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export async function fetchDriftAlerts(forceRefresh = false): Promise<any> {
    const res = await api.get("/drift/alerts", { params: forceRefresh ? { force_refresh: true } : {} });
    return res.data;
}

export async function ackDriftAlert(alertId: number): Promise<{ acknowledged: boolean }> {
    const res = await api.post<{ acknowledged: boolean }>(`/drift/alerts/${alertId}/ack`);
    return res.data;
}

// ---------------------------------------------------------------------------
// P3.5 — Multi-Account / Family View
// ---------------------------------------------------------------------------

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export async function fetchFamilyLinks(): Promise<any> {
    const res = await api.get("/family/links");
    return res.data;
}

export async function inviteFamilyMember(memberUserId: string, displayName: string): Promise<{ consent_token: string; member_user_id: string }> {
    const res = await api.post<{ consent_token: string; member_user_id: string }>("/family/links/invite", {
        member_user_id: memberUserId,
        display_name: displayName,
    });
    return res.data;
}

export async function acceptFamilyInvite(consentToken: string): Promise<{ accepted: boolean; reason?: string }> {
    const res = await api.post<{ accepted: boolean; reason?: string }>("/family/links/accept", {
        consent_token: consentToken,
    });
    return res.data;
}

export async function revokeFamilyLink(linkId: number): Promise<{ revoked: boolean }> {
    const res = await api.post<{ revoked: boolean }>(`/family/links/${linkId}/revoke`);
    return res.data;
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export async function fetchFamilyConsolidated(forceRefresh = false): Promise<any> {
    const res = await api.get("/family/consolidated", { params: forceRefresh ? { force_refresh: true } : {} });
    return res.data;
}

export async function fetchPerformance(timeframe = "month"): Promise<import("@/lib/types").PerformanceResponse> {
    const res = await api.get("/portfolio/performance", { params: { timeframe } });
    return res.data;
}

// ---------------------------------------------------------------------------
// Attention feed — Phase 3
// ---------------------------------------------------------------------------

export async function fetchAttention(): Promise<import("@/lib/types").AttentionResponse> {
    const res = await api.get("/portfolio/attention");
    return res.data;
}

// ---------------------------------------------------------------------------
// Watchlist
// ---------------------------------------------------------------------------

export type WatchlistItem = {
    symbol: string;
    added_at: string | null;
    notes: string | null;
};

export async function fetchWatchlist(): Promise<WatchlistItem[]> {
    const res = await api.get<{ symbols: WatchlistItem[] }>("/watchlist");
    return res.data.symbols ?? [];
}

export async function fetchSymbols(): Promise<string[]> {
    const res = await api.get<{ symbols: string[] }>("/symbols");
    return res.data.symbols ?? [];
}

export async function addToWatchlist(symbol: string, tier: string = "free"): Promise<void> {
    await api.post("/watchlist", { symbol: symbol.trim().toUpperCase(), tier });
}

export async function removeFromWatchlist(symbol: string): Promise<void> {
    await api.delete(`/watchlist/${encodeURIComponent(symbol.toUpperCase())}`);
}
