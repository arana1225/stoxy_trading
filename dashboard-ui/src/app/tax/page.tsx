"use client";

import { useEffect, useState } from "react";

import { DisclaimerFooter } from "@/components/shared/DisclaimerFooter";
import { fetchTaxSummary, fetchTaxLots, fetchHarvestRecommendations } from "@/lib/api";

type TaxSummary = {
    user_id: string;
    fy: string;
    net_ltcg_pnl: number;
    ltcg_taxable_amount: number;
    ltcg_tax_free_headroom: number;
    net_stcg_pnl: number;
    stcg_tax_estimate: number;
    total_realized_pnl: number;
    open_lots: number;
    manual_review_flags: string[];
    disclaimer: string;
};

type Lot = {
    id?: string;
    symbol: string;
    lot_open_ts: string;
    lot_close_ts: string | null;
    buy_qty: number;
    remaining_qty: number;
    cost_basis_per_share: number;
    sell_price: number | null;
    realized_pnl: number | null;
    holding_days: number | null;
    ltcg_eligible: number;
    stcg: number;
    corp_action_flag: number;
    basis_note: string | null;
};

function fmt(n: number | null) {
    if (n === null || n === undefined) return "—";
    return `₹${n.toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;
}

export default function TaxPage() {
    const [fy, setFy] = useState("");
    const [summary, setSummary] = useState<TaxSummary | null>(null);
    const [lots, setLots] = useState<Lot[]>([]);
    const [loadingSummary, setLoadingSummary] = useState(true);
    const [loadingLots, setLoadingLots] = useState(false);
    const [showLots, setShowLots] = useState(false);
    const [harvest, setHarvest] = useState<Record<string, unknown> | null>(null);
    const [loadingHarvest, setLoadingHarvest] = useState(false);
    const [showHarvest, setShowHarvest] = useState(false);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        setLoadingSummary(true);
        fetchTaxSummary(fy)
            .then(setSummary)
            .catch(() => setError("Failed to load tax summary."))
            .finally(() => setLoadingSummary(false));
    }, [fy]);

    const handleShowLots = async () => {
        if (showLots) { setShowLots(false); return; }
        setLoadingLots(true);
        try {
            const data = await fetchTaxLots(fy);
            setLots(data.lots ?? []);
            setShowLots(true);
        } finally {
            setLoadingLots(false);
        }
    };

    const handleShowHarvest = async () => {
        if (showHarvest) { setShowHarvest(false); return; }
        setLoadingHarvest(true);
        try {
            const data = await fetchHarvestRecommendations(fy);
            setHarvest(data);
            setShowHarvest(true);
        } finally {
            setLoadingHarvest(false);
        }
    };

    return (
        <main className="page-shell">
            <div className="hero">
                <p className="eyebrow">Tax Centre</p>
                <h1>LTCG &amp; STCG Lot Ledger</h1>
                <p className="hero-copy">
                    FIFO lot matching with grandfathering (pre-2018 basis) and corp-action replay.
                    Estimates only — consult a CA for actual tax filings.
                </p>
            </div>

            {/* FY selector */}
            <section className="panel" style={{ maxWidth: 640 }}>
                <div className="panel-header">
                    <h2 style={{ margin: 0 }}>Financial Year</h2>
                </div>
                <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
                    <input
                        type="text"
                        placeholder="e.g. 2024-25 (leave blank for current FY)"
                        value={fy}
                        onChange={(e) => setFy(e.target.value)}
                        style={{
                            flex: 1, padding: "8px 12px", borderRadius: 8,
                            border: "1px solid var(--panel-border)", background: "transparent",
                            color: "var(--text)", fontFamily: "inherit", fontSize: "0.9rem",
                        }}
                    />
                </div>
            </section>

            {/* Summary */}
            {loadingSummary ? (
                <div className="panel" style={{ padding: 32, textAlign: "center" }}>
                    <p style={{ color: "var(--muted)" }}>Loading tax summary…</p>
                </div>
            ) : error ? (
                <div className="panel error-banner" style={{ padding: 24 }}>{error}</div>
            ) : summary && (
                <>
                    <section className="panel">
                        <div className="panel-header">
                            <h2 style={{ margin: 0 }}>Summary — FY {summary.fy}</h2>
                        </div>
                        <div className="tax-summary-grid">
                            <div className="tax-summary-card tax-summary-card--ltcg">
                                <p className="tax-summary-card__label">Net LTCG P&amp;L</p>
                                <p className="tax-summary-card__value">{fmt(summary.net_ltcg_pnl)}</p>
                                <p className="tax-summary-card__sub">
                                    {summary.ltcg_taxable_amount > 0
                                        ? `₹${summary.ltcg_taxable_amount.toLocaleString("en-IN", { maximumFractionDigits: 0 })} taxable above ₹1.25L`
                                        : `₹${summary.ltcg_tax_free_headroom.toLocaleString("en-IN", { maximumFractionDigits: 0 })} headroom remaining`}
                                </p>
                            </div>
                            <div className="tax-summary-card tax-summary-card--stcg">
                                <p className="tax-summary-card__label">Net STCG P&amp;L</p>
                                <p className="tax-summary-card__value">{fmt(summary.net_stcg_pnl)}</p>
                                <p className="tax-summary-card__sub">~{fmt(summary.stcg_tax_estimate)} estimated tax (20%)</p>
                            </div>
                            <div className="tax-summary-card">
                                <p className="tax-summary-card__label">Total Realized P&amp;L</p>
                                <p className="tax-summary-card__value">{fmt(summary.total_realized_pnl)}</p>
                                <p className="tax-summary-card__sub">{summary.open_lots} open lots</p>
                            </div>
                        </div>

                        {summary.manual_review_flags.length > 0 && (
                            <div className="tax-review-flags">
                                <p className="tax-review-flags__title">⚠ Manual review needed</p>
                                {summary.manual_review_flags.map((f, i) => (
                                    <p key={i} className="tax-review-flags__item">{f}</p>
                                ))}
                            </div>
                        )}
                    </section>

                    {/* Lot detail */}
                    <section className="panel">
                        <div className="panel-header">
                            <h2 style={{ margin: 0 }}>Lot Detail</h2>
                            <button
                                className="guardian-card__ack-btn"
                                onClick={handleShowLots}
                                disabled={loadingLots}
                            >
                                {loadingLots ? "Loading…" : showLots ? "Hide lots" : "Show lots"}
                            </button>
                        </div>

                        {showLots && (
                            <div className="tax-lots-table-wrap">
                                <table className="tax-lots-table">
                                    <thead>
                                        <tr>
                                            <th>Symbol</th><th>Opened</th><th>Closed</th>
                                            <th>Qty</th><th>Cost</th><th>Sell</th>
                                            <th>P&amp;L</th><th>Days</th><th>Type</th>
                                        </tr>
                                    </thead>
                                    <tbody>
                                        {lots.map((lot, i) => (
                                            <tr key={i} className={lot.corp_action_flag ? "tax-lot--adjusted" : ""}>
                                                <td className="tax-lot__symbol">{lot.symbol}</td>
                                                <td>{lot.lot_open_ts.slice(0, 10)}</td>
                                                <td>{lot.lot_close_ts?.slice(0, 10) ?? "Open"}</td>
                                                <td>{lot.buy_qty}</td>
                                                <td>₹{lot.cost_basis_per_share.toFixed(2)}</td>
                                                <td>{lot.sell_price ? `₹${lot.sell_price.toFixed(2)}` : "—"}</td>
                                                <td className={`tax-lot__pnl ${(lot.realized_pnl ?? 0) >= 0 ? "tax-lot__pnl--gain" : "tax-lot__pnl--loss"}`}>
                                                    {fmt(lot.realized_pnl)}
                                                </td>
                                                <td>{lot.holding_days ?? "—"}</td>
                                                <td>
                                                    <span className={`tax-lot__badge ${lot.ltcg_eligible ? "tax-lot__badge--ltcg" : "tax-lot__badge--stcg"}`}>
                                                        {lot.ltcg_eligible ? "LTCG" : lot.lot_close_ts ? "STCG" : "Open"}
                                                    </span>
                                                    {lot.corp_action_flag ? <span className="tax-lot__badge tax-lot__badge--adj" title={lot.basis_note ?? ""}>Adj</span> : null}
                                                </td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            </div>
                        )}
                    </section>
                    {/* Harvest Recommender */}
                    <section className="panel">
                        <div className="panel-header">
                            <div>
                                <h2 style={{ margin: 0 }}>LTCG Harvest Planner</h2>
                                <p className="panel-subtitle">Open lots eligible to maximise the ₹1.25L/FY tax-free window.</p>
                            </div>
                            <button className="guardian-card__ack-btn" onClick={handleShowHarvest} disabled={loadingHarvest}>
                                {loadingHarvest ? "Loading…" : showHarvest ? "Hide" : "Show harvest plan"}
                            </button>
                        </div>

                        {showHarvest && harvest && (
                            <div>
                                {(harvest.narrative as string) && (
                                    <p style={{ fontSize: "0.88rem", lineHeight: 1.6, marginBottom: 16, color: "var(--text)" }}>
                                        {harvest.narrative as string}
                                    </p>
                                )}
                                <p style={{ fontSize: "0.78rem", color: "var(--muted)", marginBottom: 12 }}>
                                    Remaining LTCG headroom: <strong>₹{((harvest.ltcg_headroom_inr as number) || 0).toLocaleString("en-IN", { maximumFractionDigits: 0 })}</strong>
                                </p>
                                {((harvest.harvest_candidates as unknown[]) || []).length > 0 && (
                                    <>
                                        <p className="tax-summary-card__label" style={{ marginBottom: 8 }}>LTCG-eligible lots with unrealised gains</p>
                                        {((harvest.harvest_candidates as Record<string, unknown>[]) || []).map((c, i) => (
                                            <div key={i} className="harvest-candidate-row">
                                                <strong>{c.symbol as string}</strong>
                                                <span>{c.days_held as number}d held · {c.qty_to_consider as number} of {c.qty_available as number} shares · est. LTCG ₹{((c.estimated_ltcg_if_realised as number) || 0).toLocaleString("en-IN", { maximumFractionDigits: 0 })}</span>
                                                <span className="tax-lot__badge tax-lot__badge--ltcg">LTCG</span>
                                            </div>
                                        ))}
                                    </>
                                )}
                                {((harvest.wait_candidates as unknown[]) || []).length > 0 && (
                                    <>
                                        <p className="tax-summary-card__label" style={{ marginTop: 16, marginBottom: 8 }}>Wait candidates (not yet LTCG)</p>
                                        {((harvest.wait_candidates as Record<string, unknown>[]) || []).map((c, i) => (
                                            <div key={i} className="harvest-candidate-row harvest-candidate-row--wait">
                                                <strong>{c.symbol as string}</strong>
                                                <span>{c.note as string}</span>
                                            </div>
                                        ))}
                                    </>
                                )}
                                <p style={{ fontSize: "0.75rem", color: "var(--muted)", marginTop: 12 }}>{harvest.disclaimer as string}</p>
                            </div>
                        )}
                    </section>
                </>
            )}

            <DisclaimerFooter suffix="Tax figures are illustrative estimates using FIFO lot matching. Consult a SEBI-registered CA/tax advisor for actual computation, grandfathering treatment, and corporate-action basis allocation." />
        </main>
    );
}
