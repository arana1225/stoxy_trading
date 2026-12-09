export type FiltersResponse = {
    symbols: string[];
    horizons: number[];
    date_bounds: {
        min_prediction_date: string | null;
        max_prediction_date: string | null;
        min_target_date: string | null;
        max_target_date: string | null;
    };
};

export type DashboardFilters = {
    symbol?: string;
    horizon?: number;
    start_date?: string;
    end_date?: string;
};

export type OverviewRow = {
    sample_size: number;
    accuracy: number | null;
    avg_return: number | null;
    avg_error: number | null;
    avg_confidence: number | null;
    signal?: string | null;
    recommended_action?: string | null;
    horizon_days?: number;
};

export type OverviewResponse = {
    filters: DashboardFilters;
    summary: OverviewRow;
    horizons: OverviewRow[];
};

export type CalibrationBucket = {
    bucket_start: number;
    bucket_end: number;
    bucket_label: string;
    min_confidence: number | null;
    max_confidence: number | null;
    accuracy: number | null;
    avg_confidence: number | null;
    sample_size: number;
};

export type CalibrationResponse = {
    filters: DashboardFilters & { bucket_size: number };
    buckets: CalibrationBucket[];
};

export type RegimeRow = {
    regime: string;
    horizon_days: number;
    sample_size: number;
    accuracy: number | null;
    avg_return: number | null;
    avg_error: number | null;
    avg_confidence: number | null;
};

export type RegimeResponse = {
    filters: DashboardFilters;
    regimes: RegimeRow[];
};

export type FailureRow = {
    symbol: string;
    prediction_date: string;
    target_date: string;
    horizon_days: number;
    predicted_direction: string;
    regime: string | null;
    confidence_pct: number | null;
    realized_return_pct: number | null;
    abs_error_pct: number | null;
    expected_price: number | null;
    actual_price: number | null;
    model_name: string | null;
    model_version: string | null;
};

export type FailuresResponse = {
    filters: DashboardFilters & { min_confidence: number; limit: number };
    failures: FailureRow[];
};

export type DiagnosisRow = OverviewRow & {
    signal: string | null;
    issue_type?: string | null;
    severity?: string | null;
    diagnosis_date?: string | null;
};

export type DiagnosisResponse = {
    filters: DashboardFilters;
    diagnosis: DiagnosisRow[];
};

export type LogRow = {
    horizon_days: number;
    signal: string;
    message: string;
    recommended_action?: string | null;
};

export type LogsResponse = {
    filters: DashboardFilters;
    retrain_recommended: boolean;
    logs: LogRow[];
};

export type StockRankingRow = {
    symbol: string;
    sample_size: number;
    accuracy: number | null;
    avg_return: number | null;
    avg_error: number | null;
    avg_confidence: number | null;
    confidence_gap: number | null;
    composite_score: number | null;
    signal: string | null;
};

export type StockRankingsResponse = {
    filters: {
        horizon?: number;
        start_date?: string;
        end_date?: string;
        min_samples: number;
        limit: number;
    };
    top_performers: StockRankingRow[];
    worst_performers: StockRankingRow[];
    stocks: StockRankingRow[];
};

export type DashboardPayload = {
    filterOptions: FiltersResponse;
    overview: OverviewResponse;
    calibration: CalibrationResponse;
    regime: RegimeResponse;
    failures: FailuresResponse;
    diagnosis: DiagnosisResponse;
    logs: LogsResponse;
    stockRankings: StockRankingsResponse;
};

// ── Phase 5 / Phase 6 ───────────────────────────────────────────────────────

export type CoverageStatus = "READY" | "EXPERIMENTAL" | "NO_MODEL";

export type CoverageCell = {
    status: CoverageStatus;
    model_version?: number | null;
    test_rmse?: number | null;
    zero_pred_rmse?: number | null;
    fit_status?: string | null;
    updated_at?: string | null;
};

export type CoverageMapResponse = {
    generated_at: string;
    symbols: string[];
    horizons: number[];
    target_types: string[];
    cells: Record<string, Record<string, Record<string, CoverageCell>>>;
    summary: {
        total_cells: number;
        ready: number;
        experimental: number;
        no_model: number;
        ready_pct: number;
    };
};

export type TargetedHorizonResult = {
    horizon: number;
    target_type: string;
    no_trade: boolean;
    no_trade_reason?: string;
    predicted_value?: number | null;
    predicted_value_pct?: number | null;
    signal?: string | null;
    signal_strength?: string | null;
    model_version?: number | null;
    test_rmse?: number | null;
    zero_pred_rmse?: number | null;
    fit_status?: string | null;
};

// predictions is a nested dict: { excess_return: { t1: {...}, t21: {...} }, vol_adj_return: { ... } }
// TargetedHorizonResult is kept for legacy consumers; new code reads the dict directly.
export type TargetedPredictionsResponse = {
    symbol: string;
    prediction_date?: string;
    base_price?: number;
    regime?: string;
    predictions: Record<string, Record<string, Record<string, unknown>>>;
    coverage_summary?: Record<string, number> | null;
    coverage_map?: CoverageMapResponse | null;
};

export type ScenarioHorizon = {
    horizon: number;
    symbol: string;
    as_of: string;
    no_model?: boolean;
    error?: string | null;
    q10?: number | null;
    q25?: number | null;
    q50?: number | null;
    q75?: number | null;
    q90?: number | null;
    band_50_low_pct?: number | null;
    band_50_high_pct?: number | null;
    band_80_low_pct?: number | null;
    band_80_high_pct?: number | null;
    p_gain_2pct?: number | null;
    p_loss_2pct?: number | null;
    scenario_label?: string | null;
    median_log_ret?: number | null;
    model_version?: number | null;
};

export type ScenariosAllResponse = {
    symbol: string;
    horizons: ScenarioHorizon[];
};

// ---------------------------------------------------------------------------
// Mirror (P1.7)
// ---------------------------------------------------------------------------

export type BleedItemCategory = "charges_drag" | "behavioral" | "edge_leaks" | "timing";
export type BleedSeverity = "high" | "medium" | "low";

export type BleedItem = {
    category: BleedItemCategory;
    label: string;
    estimated_annual_drag_bps: number;
    evidence: string[];
    severity: BleedSeverity;
};

export type BehavioralPattern = {
    name: string;
    score: number;
    confidence: string;
    evidence_count: number;
};

export type EdgeSegment = {
    dimension: string;
    value: string;
    trade_count: number;
    mean_return_pct: number;
    win_rate: number;
    expectancy_pct: number;
    ci_lower_pct: number | null;
    ci_upper_pct: number | null;
    p_value: number | null;
    q_value: number | null;
    significant: boolean;
    direction: "positive" | "negative" | "neutral";
};

export type AttributionComponents = {
    beta_component: number;
    selection: number;
    charges_drag: number;
    timing: number;
};

export type MirrorResponse = {
    status: "ok" | "insufficient_data" | "teaser";
    user_id: string;
    fy?: string;
    generated_at?: string;
    cached?: boolean;
    // Full report (Pro)
    attribution?: {
        portfolio_xirr: number | null;
        benchmark_return: number | null;
        benchmark_available: boolean;
        components: AttributionComponents;
        by_symbol: Array<{
            symbol: string;
            positions: number;
            total_return: number;
            benchmark_return: number;
            alpha: number;
            capital_deployed: number;
            corp_action_flag: boolean;
        }>;
        corp_action_flags: string[];
        data_quality_warnings: string[];
    };
    behavioral?: {
        archetype: string | null;
        patterns: BehavioralPattern[];
        status: string;
    };
    edges?: {
        significant_segments: EdgeSegment[];
        all_segments: EdgeSegment[];
        dimensions_tested: string[];
        status: string;
    };
    bleed?: {
        status: string;
        bleed_items: BleedItem[];
        total_estimated_drag_bps: number;
        positive_edges: EdgeSegment[];
    };
    narrative?: string;
    // Insufficient data
    min_trades_required?: number;
    trade_count?: number;
    message?: string;
    // Teaser (Free)
    total_estimated_drag_bps?: number;
    top_bleed_item?: BleedItem | null;
    sections_available?: string[];
    upgrade_cta?: string;
};
// ---------------------------------------------------------------------------
// Chat — P1.8
// ---------------------------------------------------------------------------

export type ToolCallSummary = {
    name: string;
    input: Record<string, unknown>;
    result_preview: string;
};

export type ChatSessionMessage = {
    role: "user" | "assistant";
    content: string;
};

export type FactorDimension = {
    name: string;
    score: number;    // 0–10
    label: string;
    description: string;
};

export type FactorScores = {
    symbol: string;
    as_of: string;
    note: string;
    factors: FactorDimension[];
};

export type CoverageLevel = {
    tier: string;    // tier_1_full | tier_2_partial | tier_3_minimal | out_of_coverage
    symbol: string;
    reason?: string;
};

export type SnapshotFact = {
    direction: "favor" | "against" | "watch";
    factor: string;
    label: string;
    plain_english: string;
    evidence: Record<string, unknown>;
    source: string;
    freshness: string;
};

export type StockSnapshot = {
    symbol: string;
    as_of: string;
    synced_at: string;
    tailwinds: SnapshotFact[];
    headwinds: SnapshotFact[];
    watch: SnapshotFact[];
    synthesis?: string;
};

export type SignalEntry = {
    strategy_key: string;
    strategy_label: string;
    strategy_desc: string;
    signal: "BUY" | "SELL" | "HOLD" | "WATCH" | string;
    reason: string;
    is_positive: boolean | null;
};

export type KeyMetric = {
    key: string;
    label: string;
    value: number;
    unit: string | null;                       // "₹" | "%" | null
    fmt: "inr" | "pct" | "signed_pct" | "ratio"; // UI formatting hint
    source: string;                            // provenance label, e.g. "EOD close"
    as_of: string | null;                      // the data's own date
    note?: string | null;                      // freshness caveat (e.g. stale fundamentals)
};

export type KeyMetrics = {
    symbol: string;
    as_of: string | null;
    metrics: KeyMetric[];
};

// Multi-symbol comparison (B04) — rendered verbatim from the compare_symbols
// tool result. `best` marks the factual extremum (lowest P/E, highest ROE), not
// a verdict. No aggregate winner, no buy/sell.
export type ComparisonMetricRow = {
    key: string;
    label: string;
    fmt: "inr" | "pct" | "signed_pct" | "ratio";
    better: "low" | "high" | null;
    values: Record<string, number | null>;     // symbol -> value
    best: string | null;                        // symbol holding the extremum
};

export type ComparisonPanel = {
    symbols: string[];
    sector: string | null;
    as_of: string | null;
    metrics: ComparisonMetricRow[];
    note?: string;
};

export type SendChatResponse = {
    reply: string;
    session_id: string | null;
    tool_calls_summary: ToolCallSummary[];
    tier_required: boolean;
    required_tier?: string | null;
    // P1.8.11 extended fields
    citations?: string[];
    factor_scores?: FactorScores | null;
    stock_snapshot?: StockSnapshot | null;
    strategy_signals?: SignalEntry[] | null;
    key_metrics?: KeyMetrics | null;
    comparison_panel?: ComparisonPanel | null;
    reflection_prompts?: string[];
    response_type?: "answer" | "refusal" | "fallback";
    coverage_level?: CoverageLevel | null;
};

export type ChatSessionSummary = {
    session_id: string;
    /** User-set conversation name. null ⇒ fall back to `preview`. */
    title: string | null;
    preview: string;
    created_at: string;
};

export type ChatSessionDetail = {
    session_id: string;
    messages: ChatSessionMessage[];
    tool_calls_summary: ToolCallSummary[];
    created_at: string;
    updated_at: string;
};

// ---------------------------------------------------------------------------
// Coach — P1.10
// ---------------------------------------------------------------------------

export type CoachDecisionType = "buy" | "sell" | "hold";

export type StartCoachSessionRequest = {
    decision_type: CoachDecisionType;
    symbol: string;
    quantity?: number | null;
};

export type SellContext = {
    original_thesis: string | null;
    original_buy_date: string | null;
    ltcg_days_held: number | null;
    ltcg_days_to_eligibility: number | null;
    ltcg_status: "eligible" | "waiting" | "unknown";
    disposition_nudge: boolean;
    disposition_score: number | null;
};

export type StartCoachSessionResponse = {
    session_id: string;
    first_response: string;
    sell_context?: SellContext | null;
};

export type CoachRespondRequest = {
    user_message: string;
    reason_tags?: string[] | null;
};

export type CoachRespondResponse = {
    response: string;
    complete: boolean;
    journal_id: string | null;
};

export type CoachMessage = {
    role: "user" | "assistant";
    content: string;
};

// ---------------------------------------------------------------------------
// Journal — P1.11
// ---------------------------------------------------------------------------

export type JournalEntry = {
    id: string;
    user_id: string;
    decision_type: "buy" | "sell" | "hold";
    symbol: string;
    quantity: number | null;
    intended_price: number | null;
    stated_reason: string | null;
    reason_tags: string[] | null;
    context_snapshot: Record<string, unknown> | null;
    capture_source: "coach" | "chat" | "postback";
    examined_with_stoxy: number; // SQLite boolean: 1 or 0
    assistant_session_id: string | null;
    created_at: string;
    realized_pnl: number | null;
    outcome_pct: number | null;
    outcome_evaluated_at: string | null;
};

export type JournalListResponse = {
    entries: JournalEntry[];
    count: number;
    limit: number;
    offset: number;
};

export type ScoreGroup = {
    count: number;
    avg_pct: number | null;
    total_pnl: number | null;
    evaluated_count: number;
};

export type JournalScorecard = {
    examined: ScoreGroup;
    impulse: ScoreGroup;
    delta: { avg_pct: number | null; total_pnl: number | null };
    evaluated_count: number;
    note: string;
};

export type StartRevisitResponse = {
    session_id: string;
    first_response: string;
    journal_id: string;
};

export type RevisitRespondResponse = {
    response: string;
    session_id: string;
};

// Portfolio Health — P1.12

export type PositionDetail = {
    symbol: string;
    notional_inr: number;
    weight_pct: number;
    sector: string;
    beta: number | null;
    daily_vol_pct: number | null;
    usdinr_sensitivity: "positive" | "negative" | "neutral";
    oil_sensitivity: "positive" | "negative" | "neutral";
    market_cap_tier: "large" | "mid" | "small" | "unknown";
    risk_contribution_pct?: number | null;
};

// ── Layer 1 Composition ──────────────────────────────────────────────────────
export type Diversification = {
    effective_n: number;
    n_positions: number;
    top5_weight_pct: number;
    read: string;
};

export type MixBucket = { label: string; weight_pct: number };
export type CompositionMix = { buckets: MixBucket[]; coverage_pct: number };
export type FactorTilt = { quality: number; value: number; coverage_pct: number };

export type PortfolioCoverage = {
    in_universe_n: number;
    in_universe_symbols: string[];
    out_of_universe_symbols: string[];
    covered_weight_pct: number;
};

export type SectorExposure = {
    sector: string;
    notional_inr: number;
    weight_pct: number;
    weighted_return_pct?: number | null;
};

export type MarketCapExposure = {
    tier: string;
    notional_inr: number;
    weight_pct: number;
};

export type RiskCoverage = {
    n_total: number;
    n_with_vol: number;
    n_with_beta: number;
    vol_coverage_pct: number;
    beta_coverage_pct: number;
    note: string | null;
};

export type PortfolioMetrics = {
    total_notional_inr: number;
    n_positions: number;
    n_sectors: number;
    weighted_avg_beta: number | null;
    portfolio_daily_vol_pct: number | null;
    var_95_1day_inr: number | null;
    vol_heterogeneity_cv: number | null;
    risk_coverage?: RiskCoverage;
    diversification?: Diversification;
    quality_mix?: CompositionMix;
    valuation_mix?: CompositionMix;
    factor_tilt?: FactorTilt;
};

export type PortfolioHealthResponse = {
    status?: string;
    total_notional_inr: number;
    positions_detail: PositionDetail[];
    sector_exposure: SectorExposure[];
    market_cap_exposure: MarketCapExposure[];
    concentration_warnings: string[];
    portfolio_metrics: PortfolioMetrics;
    coverage?: PortfolioCoverage;
    beta_source: string;
    var_method_note: string;
    as_of: string;
    stale: boolean;
};

// ---------------------------------------------------------------------------
// Connected Portfolio — Task 1.3
// ---------------------------------------------------------------------------

export type OverviewHolding = {
    symbol: string;
    qty: number | null;
    ltp: number | null;
    avg_price: number | null;
    pnl: number | null;
    pnl_pct: number | null;
    day_change: number | null;
    ml_coverage: "READY" | "NO_MODEL" | null;
};

export type GuardianAlertLite = {
    id: string;
    rule_name: string;
    severity: string;
    intervention_message: string;
    created_at: string;
};

// ── Portfolio DNA types (Layer-0 hero) ───────────────────────────────────────

export type DnaThing = {
    type: string;
    severity: "high" | "med" | "low";
    text: string;
    href: string;
};

export type HealthComponent = {
    key: string;
    score: number | null;
    max: number;
    reason: string;
    coverage_pct: number;
};

export type HealthLever = {
    key: string;
    text: string;
};

export type HealthTrend = {
    spark: number[];          // scores oldest → newest
    delta_7d: number | null;  // change since ~last week
    as_of: string;
};

export type DnaHealth = {
    score: number;
    components: HealthComponent[];
    coverage_pct: number;
    biggest_lever?: HealthLever | null;
    trend?: HealthTrend | null;
};

export type DnaBlock = {
    health: DnaHealth;
    one_line: string;
    three_things: DnaThing[];
};

// ── Portfolio scenario (GET /scenarios/portfolio) — forward-looking range of outcomes ──
export type ScenarioResponse = {
    horizon: number;
    status?: string;              // "no_holdings" | "zero_value" | undefined
    message?: string;
    portfolio_value_inr?: number;
    model_coverage_pct?: number;
    portfolio_q10_pct?: number;
    portfolio_q25_pct?: number;
    portfolio_q50_pct?: number;
    portfolio_q75_pct?: number;
    portfolio_q90_pct?: number;
    p_portfolio_gain_2pct?: number;
    p_portfolio_loss_2pct?: number;
    scenario_label?: "BULLISH" | "BEARISH" | "NEUTRAL" | "MIXED";
    symbols_with_model?: string[];
    symbols_no_model?: string[];
    method_note?: string;
    disclaimer?: string;
};

// ── Portfolio overview ────────────────────────────────────────────────────────

export type PortfolioOverviewResponse = {
    status?: "no_holdings";
    as_of?: string;
    stale?: boolean;
    health?: Record<string, unknown>;
    events?: { events: Array<Record<string, unknown>> };
    guardian_alerts?: GuardianAlertLite[];
    brief_teaser?: string | null;
    holdings_summary?: OverviewHolding[];
    user_tier?: string;
    dna?: DnaBlock;
    has_trade_history?: boolean;
};

// ---------------------------------------------------------------------------
// Attention feed — GET /portfolio/attention
// ---------------------------------------------------------------------------

export type AttentionItem = {
    type: string;
    severity: "high" | "med" | "low";
    title: string;
    detail: string;
    href: string;
    as_of: string;
};

export type AttentionResponse = {
    items: AttentionItem[];
    as_of: string;
};

export type PerformancePoint = { date: string; portfolio: number; nifty: number };
export type PerformanceResponse = {
    timeframe: string;
    series: PerformancePoint[];
    portfolio_return_pct?: number;
    nifty_return_pct?: number;
    alpha_pct?: number;
    start_date?: string;
    end_date?: string;
    insufficient_history: boolean;
    disclaimer: string;
};
