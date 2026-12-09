"use client";

import { useEffect, useState } from "react";

import { fetchPortfolioScenario } from "@/lib/api";
import type { ScenarioResponse } from "@/lib/types";

// V1 — "Range of outcomes" card. Surfaces the portfolio-level calibrated quantile bands
// (services/scenarios/portfolio_sim.py via GET /scenarios/portfolio). Forward-looking,
// probabilistic, and HONEST: when too few holdings have a calibrated model it says so
// rather than drawing a fake flat band. Neutral visuals — the numbers are the signal.

const HORIZON_LABEL: Record<number, string> = {
    1: "tomorrow",
    5: "next week",
    21: "next month",
    63: "next quarter",
};

function fmtPct(v: number | undefined | null): string {
    if (v === null || v === undefined) return "—";
    return `${v >= 0 ? "+" : "−"}${Math.abs(v).toFixed(1)}%`;
}

function fmtProb(v: number | undefined): string {
    if (v === null || v === undefined) return "—";
    return `${Math.round(v * 100)}%`;
}

export function ScenarioOutcomeCard() {
    const [loading, setLoading] = useState(true);
    const [data, setData] = useState<ScenarioResponse | null>(null);
    const [error, setError] = useState(false);

    useEffect(() => {
        let cancelled = false;
        fetchPortfolioScenario(21)
            .then((res) => { if (!cancelled) setData(res); })
            .catch(() => { if (!cancelled) setError(true); })
            .finally(() => { if (!cancelled) setLoading(false); });
        return () => { cancelled = true; };
    }, []);

    if (loading) {
        return (
            <section className="scen">
                <p className="scen__muted" aria-live="polite">Projecting a range of outcomes…</p>
                <style>{scenCss}</style>
            </section>
        );
    }
    // Forward-looking + non-critical: fail quiet rather than alarm.
    if (error || !data) return null;
    if (data.status === "no_holdings" || data.status === "zero_value") return null;

    const cov = data.model_coverage_pct ?? 0;
    const horizonLabel = HORIZON_LABEL[data.horizon] ?? `${data.horizon}d`;

    // Honest degradation — never fake a band when the modelled coverage is too thin.
    if (cov < 15 || data.portfolio_q90_pct == null) {
        const nNo = data.symbols_no_model?.length ?? 0;
        const total = nNo + (data.symbols_with_model?.length ?? 0);
        return (
            <section className="scen" aria-label="Range of outcomes">
                <h2 className="scen__heading">Range of outcomes · {horizonLabel}</h2>
                <p className="scen__muted">
                    Not enough of your holdings have a calibrated model yet to project a portfolio range
                    {total > 0 ? ` — ${nNo} of ${total} aren't modelled` : ""}. This unlocks as your
                    holdings enter Stoxy&apos;s modelled universe. We never show a made-up range.
                </p>
                <style>{scenCss}</style>
            </section>
        );
    }

    const q10 = data.portfolio_q10_pct!;
    const q50 = data.portfolio_q50_pct!;
    const q90 = data.portfolio_q90_pct!;
    const span = q90 - q10 || 1;
    const q50pos = Math.max(0, Math.min(100, ((q50 - q10) / span) * 100));
    const zeroInBand = q10 < 0 && q90 > 0;
    const zeroPos = zeroInBand ? ((0 - q10) / span) * 100 : null;

    return (
        <section className="scen" aria-label="Range of outcomes">
            <div className="scen__head">
                <h2 className="scen__heading">Range of outcomes · {horizonLabel}</h2>
                <span className="scen__cov">{Math.round(cov)}% of value modelled</span>
            </div>

            <div
                className="scen__band"
                role="img"
                aria-label={`Middle estimate ${fmtPct(q50)}; 8 in 10 scenarios land between ${fmtPct(q10)} and ${fmtPct(q90)} over ${horizonLabel}`}
            >
                <div className="scen__track">
                    {zeroPos != null && (
                        <span className="scen__zero" style={{ left: `${zeroPos}%` }} title="break-even (0%)" />
                    )}
                    <span className="scen__mid" style={{ left: `${q50pos}%` }} />
                </div>
                <div className="scen__ends">
                    <span>{fmtPct(q10)}</span>
                    <span className="scen__mid-lbl">mid {fmtPct(q50)}</span>
                    <span>{fmtPct(q90)}</span>
                </div>
            </div>

            <p className="scen__caption">8 in 10 scenarios land in this range.</p>

            <p className="scen__probs">
                Roughly a <strong>{fmtProb(data.p_portfolio_gain_2pct)}</strong> chance of a gain over 2%,
                and a <strong>{fmtProb(data.p_portfolio_loss_2pct)}</strong> chance of a loss over 2%.
            </p>

            {data.disclaimer && <p className="scen__note">{data.disclaimer}</p>}
            <style>{scenCss}</style>
        </section>
    );
}

const scenCss = `
    .scen { padding: 4px 0 2px; }
    .scen__head { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 14px; }
    .scen__heading { margin: 0; font-size: 1rem; font-weight: 600; color: var(--text); letter-spacing: -0.01em; }
    .scen__cov { font-size: 0.72rem; color: var(--muted); font-variant-numeric: tabular-nums; }
    .scen__muted { margin: 0; font-size: 0.86rem; line-height: 1.55; color: var(--muted); padding: 6px 0; }
    .scen__band { margin: 2px 0 6px; }
    .scen__track {
        position: relative; height: 12px; border-radius: 6px;
        background: linear-gradient(90deg, var(--bg-strong), var(--panel-border), var(--bg-strong));
        border: 1px solid var(--panel-border);
    }
    .scen__mid {
        position: absolute; top: -3px; width: 3px; height: 18px; border-radius: 2px;
        background: var(--text); transform: translateX(-50%);
    }
    .scen__zero {
        position: absolute; top: -1px; width: 1px; height: 14px;
        background: var(--muted); transform: translateX(-50%); opacity: 0.7;
    }
    .scen__ends {
        display: flex; justify-content: space-between; margin-top: 8px;
        font-size: 0.8rem; color: var(--muted); font-variant-numeric: tabular-nums;
    }
    .scen__mid-lbl { color: var(--text); font-weight: 600; }
    .scen__caption { margin: 0 0 10px; font-size: 0.76rem; color: var(--muted); }
    .scen__probs { margin: 0 0 8px; font-size: 0.9rem; line-height: 1.6; color: var(--text); }
    .scen__probs strong { font-variant-numeric: tabular-nums; }
    .scen__note { margin: 0; font-size: 0.72rem; color: var(--muted); line-height: 1.5; }
`;
