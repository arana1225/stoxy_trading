"use client";

import { use, useEffect, useState } from "react";
import Link from "next/link";
import { useAuth } from "@/lib/auth-context";
import {
    fetchPortfolioOverview,
    fetchDigest,
    fetchTargetedPredictions,
    fetchScenarios,
} from "@/lib/api";
import type {
    PortfolioOverviewResponse,
    TargetedPredictionsResponse,
    ScenariosAllResponse,
    OverviewHolding,
} from "@/lib/types";
import { SignalBars } from "@/components/portfolio/SignalBars";
import type { Factor } from "@/components/portfolio/SignalBars";
import { StoxyMlView } from "@/components/portfolio/StoxyMlView";

// ── helpers ─────────────────────────────────────────────────────────────────

function clamp(val: number, min: number, max: number): number {
    return Math.max(min, Math.min(max, val));
}

function fmtInr(val: number): string {
    if (val >= 10_000_000) return `₹${(val / 10_000_000).toFixed(2)} Cr`;
    if (val >= 100_000) return `₹${(val / 100_000).toFixed(2)} L`;
    return `₹${val.toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;
}

function fmtPct(val: number | null | undefined, plus = false): string {
    if (val == null) return "—";
    const s = `${val.toFixed(2)}%`;
    return plus && val > 0 ? `+${s}` : s;
}

function pnlColor(val: number | null | undefined): string {
    if (val == null) return "var(--text)";
    return val >= 0 ? "var(--good)" : "var(--critical)";
}

// Build factor scores from digest
function buildFactors(digest: Record<string, unknown> | null, asOf: string): Factor[] {
    if (!digest) return [];

    const pa = (digest.price_action ?? {}) as Record<string, unknown>;
    const sentiment = (digest.sentiment ?? {}) as Record<string, unknown>;
    const fundamentals = (digest.fundamentals ?? {}) as Record<string, unknown>;
    const sectorCtx = (digest.sector_context ?? {}) as Record<string, unknown>;

    const note = `Source: Stoxy analysis · ${asOf || (pa.as_of_date as string) || ""}`;

    const factors: Factor[] = [];

    // Sentiment: raw score in [-1, 1] → [0, 10]
    const rawSentiment = sentiment.score;
    if (rawSentiment != null && typeof rawSentiment === "number" && !Number.isNaN(rawSentiment)) {
        factors.push({ label: "Sentiment", score: clamp((rawSentiment + 1) * 5, 0, 10), note });
    } else {
        factors.push({ label: "Sentiment", score: null, note });
    }

    // 3m momentum (sector rank percentile 0-100 → 0-10)
    const sectorRank = sectorCtx.sector_rank_3m_pct;
    if (sectorRank != null && typeof sectorRank === "number" && !Number.isNaN(sectorRank)) {
        factors.push({ label: "3m momentum (sector rank)", score: clamp(sectorRank / 10, 0, 10), note });
    } else {
        factors.push({ label: "3m momentum (sector rank)", score: null, note });
    }

    // Volume vs avg (ratio 0-3 → 0-10)
    const volRatio = pa.volume_vs_avg_ratio;
    if (volRatio != null && typeof volRatio === "number" && !Number.isNaN(volRatio)) {
        factors.push({ label: "Volume vs avg", score: clamp(volRatio, 0, 3) * (10 / 3), note });
    } else {
        factors.push({ label: "Volume vs avg", score: null, note });
    }

    // ROE: clamp(roe * 100, 0, 30) → 0-10
    const roe = fundamentals.roe;
    if (roe != null && typeof roe === "number" && !Number.isNaN(roe)) {
        factors.push({ label: "Return on equity", score: clamp(roe * 100, 0, 30) * (10 / 30), note });
    } else {
        factors.push({ label: "Return on equity", score: null, note });
    }

    // Low leverage: D/E 0→10, D/E 5→0
    const de = fundamentals.debt_equity;
    if (de != null && typeof de === "number" && !Number.isNaN(de)) {
        factors.push({ label: "Low leverage", score: Math.max(0, 10 - clamp(de, 0, 5) * 2), note });
    } else {
        factors.push({ label: "Low leverage", score: null, note });
    }

    return factors;
}

// ── page ────────────────────────────────────────────────────────────────────

export default function PositionDetailPage({ params }: { params: Promise<{ symbol: string }> }) {
    const { symbol: rawSymbol } = use(params);
    const symbol = decodeURIComponent(rawSymbol);
    const { effectiveTier: tier } = useAuth();

    const [loading, setLoading] = useState(true);
    const [overview, setOverview] = useState<PortfolioOverviewResponse | null>(null);
    const [digest, setDigest] = useState<Record<string, unknown> | null>(null);
    const [digestError, setDigestError] = useState(false);
    const [predictions, setPredictions] = useState<TargetedPredictionsResponse | null>(null);
    const [scenarios, setScenarios] = useState<ScenariosAllResponse | null>(null);
    const [scenariosError, setScenariosError] = useState(false);

    useEffect(() => {
        setLoading(true);
        Promise.allSettled([
            fetchPortfolioOverview(),
            fetchDigest(symbol),
            fetchTargetedPredictions(symbol),
            fetchScenarios(symbol),
        ]).then(([overviewRes, digestRes, predsRes, scenariosRes]) => {
            if (overviewRes.status === "fulfilled") setOverview(overviewRes.value);
            if (digestRes.status === "fulfilled") {
                setDigest(digestRes.value);
            } else {
                setDigestError(true);
            }
            if (predsRes.status === "fulfilled") setPredictions(predsRes.value);
            if (scenariosRes.status === "fulfilled") {
                setScenarios(scenariosRes.value);
            } else {
                setScenariosError(true);
            }
            setLoading(false);
        });
    }, [symbol]);

    // Find this symbol in holdings
    const holding: OverviewHolding | undefined = (overview?.holdings_summary ?? []).find(
        (h) => h.symbol === symbol,
    );
    const notInPortfolio = !loading && overview && overview.status !== "no_holdings" && !holding;

    const pa = (digest?.price_action ?? {}) as Record<string, unknown>;
    const sectorCtx = (digest?.sector_context ?? {}) as Record<string, unknown>;
    const corpActions = Array.isArray(digest?.corporate_actions) ? digest!.corporate_actions as Record<string, unknown>[] : [];
    const insiderActivity = Array.isArray(digest?.insider_activity) ? digest!.insider_activity as Record<string, unknown>[] : [];
    const plainSummary = typeof digest?.plain_english_summary === "string" ? digest.plain_english_summary : null;

    const asOf = (pa.as_of_date as string | undefined) ?? "";
    const factors = buildFactors(digest, asOf);

    const currentLtp = holding?.ltp ?? (typeof pa.close === "number" ? pa.close : null);
    const qty = holding?.qty ?? null;
    const avgPrice = holding?.avg_price ?? null;
    const pnl = holding?.pnl ?? null;
    const dayChange = holding?.day_change ?? null;
    const invested = qty != null && avgPrice != null ? qty * avgPrice : null;

    // Scenarios — show up to 4 horizons
    const horizonList = (scenarios?.horizons ?? []).slice(0, 4);

    if (loading) {
        return (
            <main className="page-shell">
                <p style={{ color: "var(--muted)", fontSize: "0.88rem", paddingTop: 32 }}>
                    Analysing {symbol}…
                </p>
            </main>
        );
    }

    return (
        <main className="page-shell">
            {/* 1. Back link */}
            <div style={{ marginBottom: 20 }}>
                <Link href="/portfolio" className="pd-back-link">
                    ← Portfolio
                </Link>
            </div>

            {/* 2. Hero */}
            <div className="hero" style={{ marginBottom: 28 }}>
                <p className="eyebrow">Position Detail</p>
                <h1 style={{ margin: "4px 0 8px" }}>{symbol}</h1>

                {notInPortfolio && (
                    <p style={{ fontSize: "0.82rem", color: "var(--muted)", marginBottom: 8 }}>
                        Not currently in your portfolio — showing available intelligence.
                    </p>
                )}

                {(holding || currentLtp != null) && (
                    <div className="pd-hero-stats">
                        {qty != null && avgPrice != null && (
                            <span>
                                <span className="pd-stat-label">Invested</span>{" "}
                                <strong>{fmtInr(qty * avgPrice)}</strong>{" "}
                                <span className="pd-stat-muted">({qty} @ ₹{avgPrice.toLocaleString("en-IN")})</span>
                            </span>
                        )}
                        {currentLtp != null && (
                            <span>
                                <span className="pd-stat-label">LTP</span>{" "}
                                <strong>₹{currentLtp.toLocaleString("en-IN", { maximumFractionDigits: 2 })}</strong>
                            </span>
                        )}
                        {pnl != null && (
                            <span>
                                <span className="pd-stat-label">P&amp;L</span>{" "}
                                <strong style={{ color: pnlColor(pnl) }}>
                                    {pnl >= 0 ? "+" : ""}{fmtInr(pnl)}
                                    {invested != null && invested > 0 && (
                                        <span className="pd-stat-muted"> ({fmtPct((pnl / invested) * 100, true)})</span>
                                    )}
                                </strong>
                            </span>
                        )}
                        {dayChange != null && (
                            <span>
                                <span className="pd-stat-label">Day</span>{" "}
                                <strong style={{ color: pnlColor(dayChange) }}>{fmtPct(dayChange, true)}</strong>
                            </span>
                        )}
                        {asOf && (
                            <span className="pd-stat-muted">as of {asOf}</span>
                        )}
                    </div>
                )}
            </div>

            {/* 3. Factor scores */}
            <div className="panel pd-panel">
                <div className="panel-header">
                    <div>
                        <h2 style={{ margin: 0 }}>Statistical indicators</h2>
                        <p className="panel-subtitle" style={{ margin: "6px 0 0", fontSize: "0.88rem" }}>
                            Derived from price action, fundamentals, and sector data. Not a recommendation.
                        </p>
                    </div>
                </div>
                {digestError ? (
                    <p style={{ fontSize: "0.88rem", color: "var(--muted)" }}>
                        Limited coverage for this stock — factor analysis unavailable.
                    </p>
                ) : (
                    <SignalBars factors={factors} />
                )}
            </div>

            {/* 4. ML estimates (pro+ only) */}
            {tier === "pro+" && (
                <div className="panel pd-panel">
                    <StoxyMlView data={predictions} tier={tier} />
                </div>
            )}

            {/* 5. Scenarios */}
            <div className="panel pd-panel">
                <div className="panel-header">
                    <div>
                        <h2 style={{ margin: 0 }}>Probabilistic scenarios</h2>
                        <p className="panel-subtitle" style={{ margin: "6px 0 0", fontSize: "0.88rem" }}>
                            Quantile model estimates. 50% band contains realized return ~50% of the time.
                        </p>
                    </div>
                </div>
                {scenariosError ? (
                    <p style={{ fontSize: "0.88rem", color: "var(--muted)" }}>
                        Scenario model not available for this stock.
                    </p>
                ) : horizonList.length === 0 ? (
                    <p style={{ fontSize: "0.88rem", color: "var(--muted)" }}>No scenario data available.</p>
                ) : (
                    <div className="pd-scenarios-grid">
                        {horizonList.map((h) => (
                            <div key={h.horizon} className="pd-scenario-card">
                                <span className="pd-scenario-horizon">t+{h.horizon}d</span>
                                {(h.no_model || h.error) ? (
                                    <p className="pd-scenario-no-model">No scenario model for this horizon</p>
                                ) : (
                                    <>
                                        {h.scenario_label && (
                                            <span className="pd-scenario-label">{h.scenario_label}</span>
                                        )}
                                        <div className="pd-scenario-bands">
                                            {h.band_50_low_pct != null && h.band_50_high_pct != null && (
                                                <span className="pd-scenario-band">
                                                    50% band: <strong>{fmtPct(h.band_50_low_pct, true)}</strong> to <strong>{fmtPct(h.band_50_high_pct, true)}</strong>
                                                </span>
                                            )}
                                            {h.band_80_low_pct != null && h.band_80_high_pct != null && (
                                                <span className="pd-scenario-band pd-scenario-band--wide">
                                                    80% band: {fmtPct(h.band_80_low_pct, true)} to {fmtPct(h.band_80_high_pct, true)}
                                                </span>
                                            )}
                                        </div>
                                        {(h.p_gain_2pct != null || h.p_loss_2pct != null) && (
                                            <div className="pd-scenario-probs">
                                                {h.p_gain_2pct != null && (
                                                    <span>P(&gt;+2%): {fmtPct(h.p_gain_2pct * 100)}</span>
                                                )}
                                                {h.p_loss_2pct != null && (
                                                    <span>P(&lt;−2%): {fmtPct(h.p_loss_2pct * 100)}</span>
                                                )}
                                            </div>
                                        )}
                                    </>
                                )}
                            </div>
                        ))}
                    </div>
                )}
                <p className="pd-disclaimer">Statistical estimates only. Not investment advice.</p>
            </div>

            {/* 6. What's happening */}
            {(corpActions.length > 0 || insiderActivity.length > 0) && (
                <div className="panel pd-panel">
                    <h2 style={{ margin: "0 0 14px" }}>What&apos;s happening</h2>

                    {corpActions.length > 0 && (
                        <>
                            <p className="pd-section-label">Corporate actions</p>
                            <ul className="pd-what-list">
                                {corpActions.slice(0, 3).map((ca, i) => {
                                    const caDate = typeof ca.date === "string" ? ca.date : null;
                                    const caDesc = typeof ca.description === "string" ? ca.description : null;
                                    return (
                                        <li key={i} className="pd-what-item">
                                            <span className="pd-what-type">{String(ca.action_type ?? ca.type ?? "Action")}</span>
                                            {caDate && <span className="pd-what-meta">{caDate}</span>}
                                            {caDesc && <span className="pd-what-desc">{caDesc}</span>}
                                        </li>
                                    );
                                })}
                            </ul>
                        </>
                    )}

                    {insiderActivity.length > 0 && (
                        <>
                            <p className="pd-section-label" style={{ marginTop: corpActions.length > 0 ? 16 : 0 }}>Insider activity</p>
                            <ul className="pd-what-list">
                                {insiderActivity.slice(0, 3).map((ia, i) => {
                                    const netShares = typeof ia.insider_net_shares === "number" ? ia.insider_net_shares : null;
                                    const avgPx = typeof ia.avg_insider_price === "number" ? ia.avg_insider_price : null;
                                    const isBuying = netShares != null && netShares > 0;
                                    return (
                                        <li key={i} className="pd-what-item">
                                            <span className="pd-what-type">{isBuying ? "Buying" : "Selling"}</span>
                                            {netShares != null && (
                                                <span className="pd-what-meta">
                                                    {Math.abs(netShares).toLocaleString("en-IN")} shares
                                                    {avgPx != null && ` @ ₹${avgPx.toLocaleString("en-IN", { maximumFractionDigits: 2 })}`}
                                                </span>
                                            )}
                                        </li>
                                    );
                                })}
                            </ul>
                        </>
                    )}
                </div>
            )}

            {/* 7. Sector context */}
            {!digestError && Object.keys(sectorCtx).length > 0 && (
                <div className="panel pd-panel">
                    <h2 style={{ margin: "0 0 14px" }}>Sector context</h2>
                    <dl className="pd-sector-grid">
                        {typeof sectorCtx.sector === "string" && sectorCtx.sector && (
                            <>
                                <dt>Sector</dt>
                                <dd>{sectorCtx.sector}{typeof sectorCtx.sub_sector === "string" && sectorCtx.sub_sector ? ` · ${sectorCtx.sub_sector}` : ""}</dd>
                            </>
                        )}
                        {typeof sectorCtx.sector_regime === "string" && sectorCtx.sector_regime && (
                            <>
                                <dt>Sector regime</dt>
                                <dd>{sectorCtx.sector_regime}</dd>
                            </>
                        )}
                        {typeof sectorCtx.sector_3m_return_pct === "number" && (
                            <>
                                <dt>3m sector return</dt>
                                <dd>{fmtPct(sectorCtx.sector_3m_return_pct, true)}</dd>
                            </>
                        )}
                        {typeof sectorCtx.sector_rank_3m_pct === "number" && (
                            <>
                                <dt>Sector rank (3m)</dt>
                                <dd>{sectorCtx.sector_rank_3m_pct.toFixed(0)}th percentile</dd>
                            </>
                        )}
                        {typeof sectorCtx.peer_count === "number" && typeof sectorCtx.outperforming_peers === "number" && (
                            <>
                                <dt>Peers</dt>
                                <dd>
                                    Outperforming {sectorCtx.outperforming_peers} of {sectorCtx.peer_count}
                                    {typeof sectorCtx.underperforming_peers === "number" && (
                                        <span className="pd-stat-muted"> ({sectorCtx.underperforming_peers} underperforming)</span>
                                    )}
                                </dd>
                            </>
                        )}
                    </dl>
                </div>
            )}

            {/* 8. Plain-English read */}
            {plainSummary && (
                <div className="panel pd-panel">
                    <h2 style={{ margin: "0 0 10px" }}>Stoxy read</h2>
                    <p style={{ margin: 0, fontSize: "0.9rem", lineHeight: 1.65, color: "var(--text)" }}>
                        {plainSummary}
                    </p>
                    <p style={{ margin: "10px 0 0", fontSize: "0.74rem", color: "var(--muted)" }}>
                        AI-generated summary. Not investment advice.
                    </p>
                </div>
            )}

            {/* 9. Ask Stoxy CTA */}
            <div className="pd-cta-row">
                <Link href={`/chat?q=${encodeURIComponent(`Tell me about ${symbol}`)}`} className="pd-cta-link">
                    Ask Stoxy about {symbol} →
                </Link>
            </div>

            <style>{`
                .pd-back-link {
                    font-size: 0.82rem;
                    font-weight: 600;
                    color: var(--muted);
                    text-decoration: none;
                }
                .pd-back-link:hover { color: var(--text); }
                .pd-back-link:focus-visible { outline: 2px solid var(--good); outline-offset: 2px; border-radius: 3px; }

                .pd-panel { max-width: 860px; }

                .pd-hero-stats {
                    display: flex;
                    flex-wrap: wrap;
                    align-items: baseline;
                    gap: 18px;
                    margin-top: 12px;
                    font-size: 0.9rem;
                }
                .pd-stat-label {
                    font-size: 0.74rem;
                    font-weight: 600;
                    text-transform: uppercase;
                    letter-spacing: 0.05em;
                    color: var(--muted);
                    margin-right: 4px;
                }
                .pd-stat-muted {
                    font-size: 0.78rem;
                    color: var(--muted);
                    font-weight: 400;
                }

                .pd-scenarios-grid {
                    display: grid;
                    grid-template-columns: repeat(auto-fill, minmax(190px, 1fr));
                    gap: 12px;
                    margin-bottom: 10px;
                }
                .pd-scenario-card {
                    padding: 14px;
                    border-radius: 12px;
                    background: var(--bg-strong);
                    border: 1px solid var(--panel-border);
                    display: flex;
                    flex-direction: column;
                    gap: 6px;
                }
                .pd-scenario-horizon {
                    font-size: 0.78rem;
                    font-weight: 700;
                    text-transform: uppercase;
                    letter-spacing: 0.06em;
                    color: var(--muted);
                }
                .pd-scenario-label {
                    font-size: 0.82rem;
                    font-weight: 600;
                    color: var(--text);
                }
                .pd-scenario-no-model {
                    margin: 0;
                    font-size: 0.8rem;
                    color: var(--muted);
                }
                .pd-scenario-bands {
                    display: flex;
                    flex-direction: column;
                    gap: 3px;
                }
                .pd-scenario-band {
                    font-size: 0.82rem;
                    color: var(--text);
                }
                .pd-scenario-band--wide {
                    font-size: 0.76rem;
                    color: var(--muted);
                }
                .pd-scenario-probs {
                    display: flex;
                    gap: 10px;
                    flex-wrap: wrap;
                    font-size: 0.74rem;
                    color: var(--muted);
                    font-variant-numeric: tabular-nums;
                }
                .pd-disclaimer {
                    margin: 6px 0 0;
                    font-size: 0.72rem;
                    color: var(--muted);
                }

                .pd-section-label {
                    margin: 0 0 8px;
                    font-size: 0.72rem;
                    font-weight: 700;
                    text-transform: uppercase;
                    letter-spacing: 0.08em;
                    color: var(--muted);
                }
                .pd-what-list {
                    list-style: none;
                    margin: 0;
                    padding: 0;
                    display: flex;
                    flex-direction: column;
                    gap: 8px;
                }
                .pd-what-item {
                    display: flex;
                    align-items: baseline;
                    gap: 10px;
                    font-size: 0.85rem;
                }
                .pd-what-type {
                    font-weight: 600;
                    color: var(--text);
                    flex-shrink: 0;
                }
                .pd-what-meta {
                    color: var(--muted);
                    font-size: 0.8rem;
                }
                .pd-what-desc {
                    color: var(--text);
                    font-size: 0.82rem;
                }

                .pd-sector-grid {
                    display: grid;
                    grid-template-columns: max-content 1fr;
                    gap: 6px 20px;
                    margin: 0;
                    font-size: 0.87rem;
                }
                .pd-sector-grid dt {
                    color: var(--muted);
                    font-size: 0.8rem;
                    font-weight: 500;
                }
                .pd-sector-grid dd {
                    margin: 0;
                    color: var(--text);
                    font-weight: 500;
                }

                .pd-cta-row {
                    max-width: 860px;
                    margin-top: 4px;
                    padding: 20px 0 32px;
                }
                .pd-cta-link {
                    font-size: 0.9rem;
                    font-weight: 600;
                    color: var(--text);
                    text-decoration: underline;
                    text-underline-offset: 3px;
                    text-decoration-color: var(--panel-border);
                    transition: text-decoration-color 150ms ease;
                }
                .pd-cta-link:hover { text-decoration-color: var(--muted); }
                .pd-cta-link:focus-visible { outline: 2px solid var(--good); outline-offset: 2px; border-radius: 3px; }
            `}</style>
        </main>
    );
}
