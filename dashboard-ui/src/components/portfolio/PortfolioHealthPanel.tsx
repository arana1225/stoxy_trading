"use client";

import type { PortfolioHealthResponse, PositionDetail } from "@/lib/types";

type Props = {
    data: PortfolioHealthResponse;
    // The per-position detail table is redundant on the Portfolio page (each holding's
    // expansion now carries weight / risk share / vol / beta / sensitivities). Hide it
    // there via showPositions={false}; keep it on /health, which has no holdings list.
    showPositions?: boolean;
    // Sector & market-cap mix also live in the Portfolio page's Composition section, so
    // hide them here (showComposition={false}) to avoid repetition — leaving Risk breakdown
    // as pure risk metrics. /health has no Composition section, so it keeps them (default).
    showComposition?: boolean;
};

function fmtInr(val: number): string {
    if (val >= 10_000_000) return `₹${(val / 10_000_000).toFixed(2)} Cr`;
    if (val >= 100_000) return `₹${(val / 100_000).toFixed(2)} L`;
    return `₹${val.toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;
}

// Out-of-NSE-500 holdings arrive as sector "Unknown" / cap "unknown". They are a
// coverage state ("not yet covered — expanding"), never a data-quality failure.
// Present them with that framing so this panel matches the Composition tab (BUG 1).
const NOT_COVERED = "Not yet covered";
function sectorLabel(sector: string): string {
    return sector === "Unknown" ? NOT_COVERED : sector;
}
function capLabel(tier: string): string {
    return tier === "unknown" ? NOT_COVERED : `${tier.charAt(0).toUpperCase()}${tier.slice(1)}-cap`;
}

function SensChip({ label, type }: { label: string; type: "pos" | "neg" | "neutral" }) {
    return (
        <span className={`health-sens-chip health-sens-chip--${type}`}>{label}</span>
    );
}

function sensPair(
    label: string,
    val: "positive" | "negative" | "neutral",
): React.ReactNode {
    if (val === "neutral") return null;
    return <SensChip label={label} type={val === "positive" ? "pos" : "neg"} />;
}

function PositionRow({ p }: { p: PositionDetail }) {
    return (
        <tr>
            <td><span className="health-pos-symbol">{p.symbol}</span></td>
            <td title={p.sector === "Unknown" ? "Outside Stoxy's current NSE-500 coverage — expanding" : undefined}>
                {sectorLabel(p.sector)}
            </td>
            <td style={{ textAlign: "right" }}>{p.weight_pct.toFixed(1)}%</td>
            <td style={{ textAlign: "right" }}>
                {p.beta !== null
                    ? p.beta.toFixed(2)
                    : <span className="health-muted" title="Beta needs ≥30 days of price history">—</span>}
            </td>
            <td style={{ textAlign: "right" }}>
                {p.daily_vol_pct !== null
                    ? `${p.daily_vol_pct.toFixed(2)}%`
                    : <span className="health-muted" title="Not enough price history yet">—</span>}
            </td>
            <td style={{ textAlign: "right" }}>
                {p.risk_contribution_pct != null
                    ? `${p.risk_contribution_pct.toFixed(1)}%`
                    : <span className="health-muted" title="Risk not yet measurable for this holding">—</span>}
            </td>
            <td>
                <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
                    {sensPair("USD/INR", p.usdinr_sensitivity)}
                    {sensPair("Oil", p.oil_sensitivity)}
                </div>
            </td>
        </tr>
    );
}

export function PortfolioHealthPanel({ data, showPositions = true, showComposition = true }: Props) {
    const m = data.portfolio_metrics;
    const betaClass =
        m.weighted_avg_beta === null ? ""
        : m.weighted_avg_beta > 1.2 ? "health-metric__value--warn"
        : m.weighted_avg_beta < 0.8 ? "health-metric__value--good"
        : "";

    return (
        <div>
            {/* Stale banner */}
            {data.stale && (
                <div className="health-stale-banner" role="alert">
                    Holdings data may be up to 35 min old. Refresh on the Portfolio page.
                </div>
            )}

            {/* Key metrics row */}
            <div className="health-metrics-grid" style={{ marginBottom: 20 }}>
                <div className="health-metric">
                    <p className="health-metric__label">Portfolio value</p>
                    <p className="health-metric__value">{fmtInr(data.total_notional_inr)}</p>
                    <p className="health-metric__sub">{m.n_positions} position{m.n_positions !== 1 ? "s" : ""}</p>
                </div>
                <div className="health-metric">
                    <p className="health-metric__label">Weighted beta</p>
                    <p className={`health-metric__value ${betaClass}`}>
                        {m.weighted_avg_beta !== null ? m.weighted_avg_beta.toFixed(2) : "—"}
                    </p>
                    <p className="health-metric__sub">vs NIFTY50</p>
                </div>
                <div className="health-metric">
                    <p className="health-metric__label">Daily vol</p>
                    <p className="health-metric__value">
                        {m.portfolio_daily_vol_pct !== null
                            ? `${m.portfolio_daily_vol_pct.toFixed(2)}%`
                            : "—"}
                    </p>
                    <p className="health-metric__sub">21-day realized</p>
                </div>
                <div className="health-metric">
                    <p className="health-metric__label">1-day VaR (95%)</p>
                    <p className="health-metric__value health-metric__value--warn">
                        {m.var_95_1day_inr !== null ? fmtInr(m.var_95_1day_inr) : "—"}
                    </p>
                    <p className="health-metric__sub">diagonal covariance</p>
                </div>
            </div>

            {/* Risk coverage caveat (B4) — never let partial coverage read as whole-portfolio risk */}
            {m.risk_coverage?.note && (
                <div className="health-coverage-note" role="note">
                    {m.risk_coverage.note}
                </div>
            )}

            {/* Sector exposure */}
            {showComposition && (
            <div style={{ marginBottom: 20 }}>
                <p className="eyebrow" style={{ marginBottom: 12 }}>Sector exposure</p>
                <ul className="health-sector-list">
                    {data.sector_exposure.map((s) => {
                        const label = sectorLabel(s.sector);
                        const notCovered = s.sector === "Unknown";
                        return (
                            <li key={s.sector} className="health-sector-row" style={notCovered ? { opacity: 0.6 } : undefined}>
                                <span className="health-sector-name" title={notCovered ? "Outside Stoxy's current NSE-500 coverage — expanding" : label}>{label}</span>
                                <div className="health-sector-bar-track">
                                    <div
                                        className="health-sector-bar-fill"
                                        style={{ width: `${Math.min(s.weight_pct, 100)}%` }}
                                        role="presentation"
                                    />
                                </div>
                                <span className="health-sector-pct">{s.weight_pct.toFixed(1)}%</span>
                            </li>
                        );
                    })}
                </ul>
            </div>
            )}

            {/* Market-cap breakdown */}
            {showComposition && data.market_cap_exposure.length > 0 && (
                <div style={{ marginBottom: 20 }}>
                    <p className="eyebrow" style={{ marginBottom: 10 }}>Market-cap mix</p>
                    <div className="health-mktcap-row">
                        {data.market_cap_exposure.map((mc) => (
                            <span
                                key={mc.tier}
                                className={`health-mktcap-pill health-mktcap-pill--${mc.tier}`}
                            >
                                {capLabel(mc.tier)}
                                <strong>{mc.weight_pct.toFixed(1)}%</strong>
                            </span>
                        ))}
                    </div>
                </div>
            )}

            {/* Position-level detail table — hidden on the Portfolio page (redundant with each
                holding's expansion); shown on /health, which has no holdings list. */}
            {showPositions && (
            <div>
                <p className="eyebrow" style={{ marginBottom: 10 }}>Positions</p>
                <div style={{ overflowX: "auto" }}>
                    <table className="health-positions-table">
                        <thead>
                            <tr>
                                <th>Symbol</th>
                                <th>Sector</th>
                                <th style={{ textAlign: "right" }}>Weight</th>
                                <th style={{ textAlign: "right" }}>Beta</th>
                                <th style={{ textAlign: "right" }}>Daily vol</th>
                                <th style={{ textAlign: "right" }} title="Share of portfolio risk this position drives (weight × volatility)">Risk contrib.</th>
                                <th>Sensitivities</th>
                            </tr>
                        </thead>
                        <tbody>
                            {data.positions_detail
                                .slice()
                                .sort((a, b) =>
                                    (b.risk_contribution_pct ?? -1) - (a.risk_contribution_pct ?? -1)
                                    || b.weight_pct - a.weight_pct
                                )
                                .map((p) => <PositionRow key={p.symbol} p={p} />)}
                        </tbody>
                    </table>
                </div>
            </div>
            )}

            <p
                style={{
                    fontSize: "0.70rem",
                    color: "var(--muted)",
                    marginTop: 14,
                    lineHeight: 1.5,
                }}
            >
                {data.var_method_note} Beta source: {data.beta_source}.
            </p>
        </div>
    );
}
