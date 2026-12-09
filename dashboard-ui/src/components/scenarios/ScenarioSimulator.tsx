"use client";

export type SymbolScenario = {
    symbol: string;
    weight_pct: number;
    market_value_inr: number;
    q10_pct?: number;
    q25_pct?: number;
    q50_pct?: number;
    q75_pct?: number;
    q90_pct?: number;
    p_gain_2pct?: number;
    p_loss_2pct?: number;
    scenario_label?: string;
    status?: string;
};

export type PortfolioScenarioData = {
    user_id: string;
    horizon: number;
    portfolio_value_inr: number;
    model_coverage_pct: number;
    portfolio_q10_pct: number;
    portfolio_q25_pct: number;
    portfolio_q50_pct: number;
    portfolio_q75_pct: number;
    portfolio_q90_pct: number;
    p_portfolio_gain_2pct: number;
    p_portfolio_loss_2pct: number;
    scenario_label: string;
    symbols_with_model: string[];
    symbols_no_model: string[];
    per_symbol: SymbolScenario[];
    method_note: string;
    disclaimer: string;
    status?: string;
    message?: string;
};

function pct(v: number): string {
    return `${v >= 0 ? "+" : ""}${v.toFixed(2)}%`;
}

function ScenarioBar({ q10, q25, q50, q75, q90 }: { q10: number; q25: number; q50: number; q75: number; q90: number }) {
    const lo = -15, hi = 15;
    const scale = (v: number) => `${Math.min(Math.max(((v - lo) / (hi - lo)) * 100, 0), 100)}%`;

    return (
        <div className="scenario-bar-wrap" aria-label={`Scenario range from ${pct(q10)} to ${pct(q90)}`}>
            <div className="scenario-bar-track">
                {/* 80% band */}
                <div
                    className="scenario-band scenario-band--80"
                    style={{ left: scale(q10), width: `calc(${scale(q90)} - ${scale(q10)})` }}
                />
                {/* 50% band */}
                <div
                    className="scenario-band scenario-band--50"
                    style={{ left: scale(q25), width: `calc(${scale(q75)} - ${scale(q25)})` }}
                />
                {/* Median tick */}
                <div className="scenario-median" style={{ left: scale(q50) }} />
                {/* Zero line */}
                <div className="scenario-zero" style={{ left: scale(0) }} />
            </div>
            <div className="scenario-bar-labels">
                <span style={{ color: "var(--critical)" }}>{pct(q10)}</span>
                <span style={{ color: "var(--muted)" }}>{pct(q50)}</span>
                <span style={{ color: "var(--good)" }}>{pct(q90)}</span>
            </div>
        </div>
    );
}

const LABEL_COLORS: Record<string, string> = {
    BULLISH: "var(--good)",
    BEARISH: "var(--critical)",
    NEUTRAL: "var(--neutral)",
    MIXED: "var(--warning)",
};

type Props = {
    data: PortfolioScenarioData;
    onChangeHorizon: (h: number) => void;
    horizon: number;
};

export function ScenarioSimulator({ data, onChangeHorizon, horizon }: Props) {
    if (data.status && data.status !== "ok") {
        return (
            <div className="scenario-empty">
                <p>{data.message || "Portfolio scenario data unavailable."}</p>
            </div>
        );
    }

    const labelColor = LABEL_COLORS[data.scenario_label] ?? "var(--neutral)";

    return (
        <div className="scenario-card">
            <div className="scenario-card__header">
                <div>
                    <p className="scenario-card__label">Portfolio Scenario</p>
                    <p className="scenario-card__title" style={{ color: labelColor }}>
                        {data.scenario_label}
                    </p>
                </div>
                <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                    <label style={{ fontSize: "0.8rem", color: "var(--muted)" }}>Horizon</label>
                    <select
                        value={horizon}
                        onChange={e => onChangeHorizon(Number(e.target.value))}
                        className="scenario-horizon-select"
                    >
                        {[1, 5, 21, 63].map(h => (
                            <option key={h} value={h}>{h}d</option>
                        ))}
                    </select>
                </div>
            </div>

            {/* Portfolio band */}
            <div className="scenario-band-section">
                <ScenarioBar
                    q10={data.portfolio_q10_pct}
                    q25={data.portfolio_q25_pct}
                    q50={data.portfolio_q50_pct}
                    q75={data.portfolio_q75_pct}
                    q90={data.portfolio_q90_pct}
                />
            </div>

            {/* Prob pills */}
            <div className="scenario-prob-row">
                <div className="scenario-prob-pill scenario-prob-pill--gain">
                    <span className="scenario-prob-pill__label">P(gain &gt; 2%)</span>
                    <span className="scenario-prob-pill__value">{(data.p_portfolio_gain_2pct * 100).toFixed(0)}%</span>
                </div>
                <div className="scenario-prob-pill scenario-prob-pill--loss">
                    <span className="scenario-prob-pill__label">P(loss &gt; 2%)</span>
                    <span className="scenario-prob-pill__value">{(data.p_portfolio_loss_2pct * 100).toFixed(0)}%</span>
                </div>
                <div className="scenario-prob-pill">
                    <span className="scenario-prob-pill__label">Model coverage</span>
                    <span className="scenario-prob-pill__value">{data.model_coverage_pct.toFixed(0)}%</span>
                </div>
            </div>

            {/* Per-symbol breakdown */}
            <div className="scenario-symbol-list">
                <p className="scenario-symbol-list__title">Per-Symbol Breakdown</p>
                {data.per_symbol.map((s, i) => (
                    <div key={i} className={`scenario-symbol-row ${s.status === "no_model" ? "scenario-symbol-row--no-model" : ""}`}>
                        <span className="scenario-symbol-row__sym">{s.symbol}</span>
                        <span className="scenario-symbol-row__weight">{s.weight_pct.toFixed(1)}%</span>
                        {s.status === "no_model" ? (
                            <span className="scenario-symbol-row__no-model">No model</span>
                        ) : (
                            <>
                                <span className="scenario-symbol-row__q50">{pct(s.q50_pct ?? 0)} median</span>
                                <span
                                    className="scenario-symbol-row__label"
                                    style={{ color: LABEL_COLORS[s.scenario_label ?? "NEUTRAL"] ?? "var(--neutral)" }}
                                >
                                    {s.scenario_label}
                                </span>
                            </>
                        )}
                    </div>
                ))}
            </div>

            <p className="scenario-method-note">{data.method_note}</p>
            <p className="scenario-disclaimer">{data.disclaimer}</p>
        </div>
    );
}
