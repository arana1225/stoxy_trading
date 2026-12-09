"use client";

import { useState } from "react";

import { DisclaimerFooter } from "@/components/shared/DisclaimerFooter";
import { fetchRebalanceAnalysis } from "@/lib/api";

type ProposedChange = {
    symbol: string;
    action: "BUY" | "SELL";
    current_pct: number;
    target_pct: number;
    drift_pct: number;
    suggested_qty: number;
    rationale: string;
};

type RebalanceResult = {
    user_id: string;
    portfolio_value_inr: number;
    current_weights: Record<string, number>;
    proposed_changes: ProposedChange[];
    narrative: string | null;
    kite_basket_url: string;
    concentration_warnings: string[];
    questions_to_reflect: string[];
    method_note: string;
    disclaimer: string;
    status?: string;
    message?: string;
};

function WeightInput({
    weights,
    onChange,
}: {
    weights: Record<string, string>;
    onChange: (sym: string, val: string) => void;
}) {
    return (
        <div className="rebalance-weight-input">
            {Object.entries(weights).map(([sym, val]) => (
                <div key={sym} className="rebalance-weight-row">
                    <label className="rebalance-weight-label">{sym}</label>
                    <input
                        type="number"
                        min={0}
                        max={100}
                        step={0.5}
                        value={val}
                        onChange={e => onChange(sym, e.target.value)}
                        className="rebalance-weight-field"
                        placeholder="% target"
                    />
                    <span style={{ fontSize: "0.8rem", color: "var(--muted)" }}>%</span>
                </div>
            ))}
        </div>
    );
}

export default function RebalancePage() {
    const [result, setResult] = useState<RebalanceResult | null>(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [useTargets, setUseTargets] = useState(false);
    const [targetInputs, setTargetInputs] = useState<Record<string, string>>({});
    const [newSym, setNewSym] = useState("");
    const [maxDrift, setMaxDrift] = useState("5");

    const handleAnalyze = async () => {
        setLoading(true);
        setError(null);
        try {
            let targetWeights: Record<string, number> | null = null;
            if (useTargets && Object.keys(targetInputs).length > 0) {
                targetWeights = {};
                for (const [sym, val] of Object.entries(targetInputs)) {
                    const n = parseFloat(val);
                    if (!isNaN(n) && n >= 0) targetWeights[sym] = n;
                }
            }
            const res = await fetchRebalanceAnalysis({
                target_weights: targetWeights,
                max_drift_pct: parseFloat(maxDrift) || 5.0,
            });
            setResult(res as RebalanceResult);
        } catch {
            setError("Failed to run rebalance analysis.");
        } finally {
            setLoading(false);
        }
    };

    const addSymbol = () => {
        const sym = newSym.trim().toUpperCase();
        if (sym && !(sym in targetInputs)) {
            setTargetInputs(prev => ({ ...prev, [sym]: "" }));
            setNewSym("");
        }
    };

    const removeSymbol = (sym: string) => {
        setTargetInputs(prev => { const n = { ...prev }; delete n[sym]; return n; });
    };

    return (
        <main className="page-shell">
            <div className="hero">
                <p className="eyebrow">Rebalancing Copilot</p>
                <h1>Portfolio Rebalance Analysis</h1>
                <p className="hero-copy">
                    Agentic analysis of your portfolio drift vs. target weights.
                    <strong> Never executes any trade</strong> — all orders require your manual confirmation in Kite.
                </p>
            </div>

            {/* Config panel */}
            <section className="panel" style={{ maxWidth: 640 }}>
                <div className="panel-header">
                    <h2 style={{ margin: 0 }}>Configuration</h2>
                </div>

                <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
                        <label style={{ fontSize: "0.85rem" }}>
                            <input
                                type="checkbox"
                                checked={useTargets}
                                onChange={e => setUseTargets(e.target.checked)}
                                style={{ marginRight: 8 }}
                            />
                            Specify target weights
                        </label>
                    </div>

                    <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
                        <label style={{ fontSize: "0.85rem", color: "var(--muted)", minWidth: 180 }}>
                            Max drift threshold (%)
                        </label>
                        <input
                            type="number"
                            min={1}
                            max={30}
                            step={0.5}
                            value={maxDrift}
                            onChange={e => setMaxDrift(e.target.value)}
                            style={{
                                width: 80, padding: "6px 10px", borderRadius: 8,
                                border: "1px solid var(--panel-border)", background: "transparent",
                                color: "var(--text)", fontFamily: "inherit", fontSize: "0.85rem",
                            }}
                        />
                    </div>

                    {useTargets && (
                        <div>
                            <p style={{ fontSize: "0.8rem", color: "var(--muted)", marginBottom: 10 }}>
                                Enter target allocation percentages. Leave blank to exclude a symbol.
                            </p>
                            <WeightInput
                                weights={targetInputs}
                                onChange={(sym, val) => setTargetInputs(prev => ({ ...prev, [sym]: val }))}
                            />
                            <div style={{ display: "flex", gap: 8, marginTop: 10 }}>
                                <input
                                    value={newSym}
                                    onChange={e => setNewSym(e.target.value.toUpperCase())}
                                    onKeyDown={e => e.key === "Enter" && addSymbol()}
                                    placeholder="Add symbol (e.g. INFY)"
                                    style={{
                                        flex: 1, padding: "6px 12px", borderRadius: 8,
                                        border: "1px solid var(--panel-border)", background: "transparent",
                                        color: "var(--text)", fontFamily: "inherit", fontSize: "0.85rem",
                                    }}
                                />
                                <button className="guardian-card__ack-btn" onClick={addSymbol}>+ Add</button>
                            </div>
                            {Object.keys(targetInputs).length > 0 && (
                                <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginTop: 8 }}>
                                    {Object.keys(targetInputs).map(sym => (
                                        <span key={sym} className="rebalance-sym-chip">
                                            {sym}
                                            <button onClick={() => removeSymbol(sym)} style={{ marginLeft: 6, cursor: "pointer", background: "none", border: "none", color: "inherit" }}>×</button>
                                        </span>
                                    ))}
                                </div>
                            )}
                        </div>
                    )}

                    <button
                        onClick={handleAnalyze}
                        disabled={loading}
                        className="rebalance-analyze-btn"
                    >
                        {loading ? "Analysing portfolio…" : "Analyse my portfolio"}
                    </button>
                </div>
            </section>

            {error && (
                <div className="panel error-banner" style={{ padding: 24 }}>{error}</div>
            )}

            {result && (
                <>
                    {/* Status / no holdings */}
                    {result.status === "no_holdings" ? (
                        <div className="panel" style={{ padding: 24, color: "var(--muted)" }}>
                            {result.message}
                        </div>
                    ) : (
                        <>
                            {/* Narrative */}
                            {result.narrative && (
                                <section className="panel" style={{ maxWidth: 760 }}>
                                    <div className="panel-header">
                                        <h2 style={{ margin: 0 }}>Portfolio Analysis</h2>
                                    </div>
                                    <div style={{ fontSize: "0.88rem", lineHeight: 1.65, color: "var(--text)" }}>
                                        {result.narrative.split("\n").map((line, i) => (
                                            <p key={i} style={{ margin: "4px 0" }}>{line}</p>
                                        ))}
                                    </div>
                                </section>
                            )}

                            {/* Proposed changes */}
                            {result.proposed_changes.length > 0 && (
                                <section className="panel">
                                    <div className="panel-header">
                                        <h2 style={{ margin: 0 }}>Proposed Adjustments</h2>
                                        <a
                                            href={result.kite_basket_url}
                                            target="_blank"
                                            rel="noopener noreferrer"
                                            className="rebalance-kite-btn"
                                        >
                                            Open in Kite Basket →
                                        </a>
                                    </div>
                                    <p style={{ fontSize: "0.78rem", color: "var(--warning)", marginBottom: 12 }}>
                                        These are <strong>analysis outputs only</strong>. Stoxy never executes orders. Review each item and confirm manually in Kite.
                                    </p>
                                    <div className="rebalance-changes-list">
                                        {result.proposed_changes.map((ch, i) => (
                                            <div key={i} className={`rebalance-change-card rebalance-change-card--${ch.action.toLowerCase()}`}>
                                                <div className="rebalance-change-card__header">
                                                    <span className="rebalance-change-card__sym">{ch.symbol}</span>
                                                    <span className={`rebalance-change-card__action rebalance-action--${ch.action.toLowerCase()}`}>
                                                        {ch.action === "BUY" ? "Consider increasing" : "Consider reducing"}
                                                    </span>
                                                    <span className="rebalance-change-card__qty">~{ch.suggested_qty} shares</span>
                                                </div>
                                                <p className="rebalance-change-card__rationale">{ch.rationale}</p>
                                                <div className="rebalance-drift-bar">
                                                    <span style={{ fontSize: "0.75rem", color: "var(--muted)" }}>
                                                        Current {ch.current_pct.toFixed(1)}% → Target {ch.target_pct.toFixed(1)}%
                                                    </span>
                                                    <span className={`rebalance-drift-badge ${ch.drift_pct > 0 ? "rebalance-drift-badge--over" : "rebalance-drift-badge--under"}`}>
                                                        {ch.drift_pct > 0 ? "+" : ""}{ch.drift_pct.toFixed(1)}% drift
                                                    </span>
                                                </div>
                                            </div>
                                        ))}
                                    </div>
                                </section>
                            )}

                            {/* Questions to reflect */}
                            {result.questions_to_reflect.length > 0 && (
                                <section className="panel" style={{ maxWidth: 640 }}>
                                    <div className="panel-header">
                                        <h2 style={{ margin: 0 }}>Questions to Reflect On</h2>
                                    </div>
                                    <ul style={{ margin: 0, paddingLeft: 20 }}>
                                        {result.questions_to_reflect.map((q, i) => (
                                            <li key={i} style={{ fontSize: "0.88rem", lineHeight: 1.6, marginBottom: 8 }}>{q}</li>
                                        ))}
                                    </ul>
                                </section>
                            )}

                            {/* Concentration warnings */}
                            {result.concentration_warnings.length > 0 && (
                                <section className="panel" style={{ maxWidth: 640 }}>
                                    <div className="panel-header">
                                        <h2 style={{ margin: 0 }}>Concentration Observations</h2>
                                    </div>
                                    <ul style={{ margin: 0, paddingLeft: 20 }}>
                                        {result.concentration_warnings.map((w, i) => (
                                            <li key={i} style={{ fontSize: "0.85rem", lineHeight: 1.6, color: "var(--warning)", marginBottom: 6 }}>{w}</li>
                                        ))}
                                    </ul>
                                </section>
                            )}

                            {result.method_note && (
                                <p style={{ fontSize: "0.73rem", color: "var(--muted)", maxWidth: 720 }}>{result.method_note}</p>
                            )}
                        </>
                    )}
                </>
            )}

            <DisclaimerFooter suffix="Rebalance analysis is for informational purposes only. Stoxy is not a SEBI-registered Research Analyst or Investment Adviser. Nothing here constitutes a recommendation to buy or sell. All execution decisions rest solely with the user." />
        </main>
    );
}
