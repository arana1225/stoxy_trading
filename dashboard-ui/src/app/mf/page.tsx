"use client";

import { useEffect, useState } from "react";

import { DisclaimerFooter } from "@/components/shared/DisclaimerFooter";
import { fetchMfReview } from "@/lib/api";

type MfHolding = {
    fund_name: string;
    isin: string;
    category: string;
    return_pct: number | null;
    benchmark_return_pct: number;
    status: "outperforming" | "watch" | "underperforming" | "no_data";
    units: number;
    nav: number;
    average_price: number;
    pnl: number;
};

type MfSip = {
    fund_name: string;
    isin: string;
    frequency: string;
    instalment_amount: number;
    next_instalment_date: string;
    status: string;
};

type MfReview = {
    user_id: string;
    holdings_count: number;
    sip_count: number;
    holdings: MfHolding[];
    sips: MfSip[];
    underperformers: string[];
    watch_list: string[];
    nifty_1y_return_pct: number | null;
    broker_error: string | null;
    method_note: string;
    disclaimer: string;
};

const STATUS_LABEL: Record<string, string> = {
    outperforming: "Outperforming",
    watch: "Watch",
    underperforming: "Underperforming",
    no_data: "No data",
};

const STATUS_CLASS: Record<string, string> = {
    outperforming: "mf-badge--out",
    watch: "mf-badge--watch",
    underperforming: "mf-badge--under",
    no_data: "mf-badge--none",
};

function pct(v: number | null): string {
    if (v === null || v === undefined) return "—";
    return `${v >= 0 ? "+" : ""}${v.toFixed(2)}%`;
}

function fmtInr(v: number): string {
    return `₹${v.toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;
}

function HoldingRow({ h }: { h: MfHolding }) {
    const diff = h.return_pct != null ? h.return_pct - h.benchmark_return_pct : null;

    return (
        <div className={`mf-holding-row mf-holding-row--${h.status}`}>
            <div className="mf-holding-row__name">
                <p className="mf-holding-row__fund">{h.fund_name}</p>
                <p className="mf-holding-row__cat">{h.category.replace(/_/g, " ")}</p>
            </div>
            <div className="mf-holding-row__nums">
                <span className={`mf-return ${h.return_pct != null && h.return_pct >= 0 ? "mf-return--pos" : "mf-return--neg"}`}>
                    {pct(h.return_pct)}
                </span>
                <span className="mf-benchmark">vs {pct(h.benchmark_return_pct)} bm</span>
                {diff !== null && (
                    <span className={`mf-alpha ${diff >= 0 ? "mf-alpha--pos" : "mf-alpha--neg"}`}>
                        {diff >= 0 ? "+" : ""}{diff.toFixed(1)}%
                    </span>
                )}
                <span className={`mf-badge ${STATUS_CLASS[h.status]}`}>{STATUS_LABEL[h.status]}</span>
            </div>
        </div>
    );
}

export default function MfPage() {
    const [data, setData] = useState<MfReview | null>(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        setLoading(true);
        fetchMfReview()
            .then(d => setData(d as MfReview))
            .catch(() => setError("Failed to load MF review."))
            .finally(() => setLoading(false));
    }, []);

    return (
        <main className="page-shell">
            <div className="hero">
                <p className="eyebrow">Mutual Funds</p>
                <h1>SIP &amp; Fund Review</h1>
                <p className="hero-copy">
                    Coin holdings and SIPs benchmarked against category returns.
                    Underperformers flagged for your review.
                </p>
            </div>

            {loading ? (
                <div className="panel" style={{ padding: 32, textAlign: "center" }}>
                    <p style={{ color: "var(--muted)" }}>Loading fund data…</p>
                </div>
            ) : error ? (
                <div className="panel error-banner" style={{ padding: 24 }}>{error}</div>
            ) : data && (
                <>
                    {/* Broker error */}
                    {data.broker_error && (
                        <div className="panel" style={{ padding: 16, borderLeft: "3px solid var(--warning)", marginBottom: 0 }}>
                            <p style={{ fontSize: "0.85rem", color: "var(--warning)", margin: 0 }}>
                                {data.broker_error}
                            </p>
                        </div>
                    )}

                    {/* Summary */}
                    {data.nifty_1y_return_pct != null && (
                        <div className="panel" style={{ maxWidth: 480 }}>
                            <div style={{ display: "flex", gap: 24 }}>
                                <div>
                                    <p className="tax-summary-card__label">NIFTY 1Y Return</p>
                                    <p style={{ fontSize: "1.2rem", fontWeight: 700, margin: "4px 0 0" }}>
                                        {pct(data.nifty_1y_return_pct)}
                                    </p>
                                </div>
                                <div>
                                    <p className="tax-summary-card__label">Holdings</p>
                                    <p style={{ fontSize: "1.2rem", fontWeight: 700, margin: "4px 0 0" }}>
                                        {data.holdings_count}
                                    </p>
                                </div>
                                <div>
                                    <p className="tax-summary-card__label">Active SIPs</p>
                                    <p style={{ fontSize: "1.2rem", fontWeight: 700, margin: "4px 0 0" }}>
                                        {data.sip_count}
                                    </p>
                                </div>
                                {data.underperformers.length > 0 && (
                                    <div>
                                        <p className="tax-summary-card__label" style={{ color: "var(--critical)" }}>Underperforming</p>
                                        <p style={{ fontSize: "1.2rem", fontWeight: 700, margin: "4px 0 0", color: "var(--critical)" }}>
                                            {data.underperformers.length}
                                        </p>
                                    </div>
                                )}
                            </div>
                        </div>
                    )}

                    {/* Holdings */}
                    {data.holdings.length > 0 && (
                        <section className="panel">
                            <div className="panel-header">
                                <h2 style={{ margin: 0 }}>Fund Holdings</h2>
                            </div>
                            <div className="mf-holdings-list">
                                {data.holdings.map((h, i) => <HoldingRow key={i} h={h} />)}
                            </div>
                            <p style={{ fontSize: "0.73rem", color: "var(--muted)", marginTop: 16 }}>
                                {data.method_note}
                            </p>
                        </section>
                    )}

                    {/* SIPs */}
                    {data.sips.length > 0 && (
                        <section className="panel">
                            <div className="panel-header">
                                <h2 style={{ margin: 0 }}>Active SIPs</h2>
                            </div>
                            <div className="mf-sip-list">
                                {data.sips.map((s, i) => (
                                    <div key={i} className="mf-sip-row">
                                        <div className="mf-sip-row__name">
                                            <p style={{ fontWeight: 600, margin: 0, fontSize: "0.88rem" }}>{s.fund_name}</p>
                                            <p style={{ color: "var(--muted)", margin: "2px 0 0", fontSize: "0.78rem" }}>{s.frequency} · {s.status}</p>
                                        </div>
                                        <div style={{ textAlign: "right" }}>
                                            <p style={{ fontWeight: 700, margin: 0, fontSize: "0.9rem" }}>{fmtInr(s.instalment_amount)}/instalment</p>
                                            <p style={{ color: "var(--muted)", margin: "2px 0 0", fontSize: "0.78rem" }}>Next: {s.next_instalment_date}</p>
                                        </div>
                                    </div>
                                ))}
                            </div>
                        </section>
                    )}

                    {data.holdings.length === 0 && data.sips.length === 0 && !data.broker_error && (
                        <div className="panel" style={{ padding: 32, textAlign: "center", color: "var(--muted)" }}>
                            No mutual fund holdings or SIPs found in your connected account.
                        </div>
                    )}
                </>
            )}

            <DisclaimerFooter suffix="Mutual fund data is sourced from your broker account. Past performance does not guarantee future returns. Stoxy is not a SEBI-registered adviser. Consult your fund distributor before switching or redeeming." />
        </main>
    );
}
