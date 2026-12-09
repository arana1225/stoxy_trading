"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { PositionSnapshot } from "./PositionSnapshot";
import { StoxyMlView } from "./StoxyMlView";
import { NewsHeadlinesList } from "./NewsHeadlinesList";
import { PriceSparkline } from "./PriceSparkline";
import { BulletChart } from "./BulletChart";
import { BoxAndTick } from "./BoxAndTick";
import { SectorSparkline } from "./SectorSparkline";
import { BetaGauge } from "./BetaGauge";
import { StoxyReadBlock } from "./StoxyReadBlock";
import { WhatsHappening } from "./WhatsHappening";
import { loadDigest, loadPredictions, loadScenarios } from "@/lib/expansionData";
import type {
    OverviewHolding,
    PortfolioHealthResponse,
    TargetedPredictionsResponse,
    ScenariosAllResponse,
} from "@/lib/types";

type WatchingProps = {
    symbol: string;
    addedAt?: string | null;
    notes?: string | null;
};

type Props = {
    symbol: string;
    holding: OverviewHolding | null;
    health?: PortfolioHealthResponse;
    tier: string;
    watching?: WatchingProps | null;
    cacheBust: number;
};

type FactorAnchor = {
    score: number | null;
    value: number | null;
    label: string;
    unit: "pct" | "ratio" | "score";
    range: { p10: number; p25: number; p50: number; p75: number; p90: number } | null;
    narrative: string | null;
    inverted?: boolean;
};

type PricePoint = { date: string; close: number };
type SectorPoint = { date: string; stock: number; sector: number | null };

function fmtRelativeDate(iso: string | null | undefined): string {
    if (!iso) return "";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    const days = Math.floor((Date.now() - d.getTime()) / 86400000);
    if (days === 0) return "today";
    if (days === 1) return "yesterday";
    if (days < 30) return `${days}d ago`;
    if (days < 365) return `${Math.floor(days / 30)}mo ago`;
    return `${Math.floor(days / 365)}y ago`;
}

function fmtEventDate(dateStr: string): string {
    const d = new Date(dateStr);
    if (Number.isNaN(d.getTime())) return dateStr;
    return d.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}


function RiskBlock({
    symbol,
    health,
}: {
    symbol: string;
    health?: PortfolioHealthResponse;
}) {
    const pos = health?.positions_detail?.find((p) => p.symbol === symbol);
    if (!pos) return null;
    // Factor sensitivities (USD/INR, Oil) — only surface the non-neutral ones, and pair
    // direction with an arrow so the sign never depends on colour alone (a11y).
    const sens = ([
        { label: "USD/INR", v: pos.usdinr_sensitivity },
        { label: "Oil", v: pos.oil_sensitivity },
    ] as const).filter((s) => s.v === "positive" || s.v === "negative");
    return (
        <div className="exp-block">
            <h4 className="exp-block__heading">Position risk</h4>
            <div className="risk-block">
                <div className="risk-block__stats">
                    <div className="risk-stat">
                        <span className="risk-stat__label">Portfolio weight</span>
                        <span className="risk-stat__value tabular-nums">
                            {pos.weight_pct != null ? `${pos.weight_pct.toFixed(1)}%` : "—"}
                        </span>
                    </div>
                    <div className="risk-stat">
                        <span
                            className="risk-stat__label"
                            title="Share of total portfolio risk this position drives (weight × volatility)"
                        >
                            Portfolio risk share
                        </span>
                        <span className="risk-stat__value tabular-nums">
                            {pos.risk_contribution_pct != null ? `${pos.risk_contribution_pct.toFixed(1)}%` : "—"}
                        </span>
                    </div>
                    <div className="risk-stat">
                        <span className="risk-stat__label">Daily vol</span>
                        <span className="risk-stat__value tabular-nums">
                            {pos.daily_vol_pct != null ? `${pos.daily_vol_pct.toFixed(2)}%` : "—"}
                        </span>
                    </div>
                    <div className="risk-stat">
                        <span className="risk-stat__label">Market cap</span>
                        <span className="risk-stat__value">{pos.market_cap_tier || "—"}</span>
                    </div>
                </div>
                <BetaGauge beta={pos.beta ?? null} />
            </div>
            {sens.length > 0 && (
                <div className="risk-sens" role="group" aria-label="Factor sensitivities">
                    <span className="risk-sens__label">Factor sensitivity</span>
                    <div className="risk-sens__chips">
                        {sens.map((s) => (
                            <span
                                key={s.label}
                                className={`health-sens-chip health-sens-chip--${s.v === "positive" ? "pos" : "neg"}`}
                                title={`${s.v === "positive" ? "Positive" : "Negative"} ${s.label} sensitivity`}
                            >
                                {s.label} {s.v === "positive" ? "↑" : "↓"}
                            </span>
                        ))}
                    </div>
                </div>
            )}
            <p className="exp-block__note">
                Snapshot observations from your current portfolio. Not investment advice.
            </p>
        </div>
    );
}

function WatchingSnapshot({ watching }: { watching: WatchingProps }) {
    return (
        <div className="exp-watching">
            <span className="exp-watching__label">Watching</span>
            <span className="exp-watching__since">
                Added {fmtRelativeDate(watching.addedAt)}
            </span>
            {watching.notes && (
                <span className="exp-watching__notes">{watching.notes}</span>
            )}
        </div>
    );
}

export function HoldingExpansion({
    symbol,
    holding,
    health,
    tier,
    watching,
    cacheBust,
}: Props) {
    const [digest, setDigest] = useState<Record<string, unknown> | null>(null);
    const [predictions, setPredictions] = useState<TargetedPredictionsResponse | null>(null);
    const [scenarios, setScenarios] = useState<ScenariosAllResponse | null>(null);
    const [loading, setLoading] = useState(true);

    useEffect(() => {
        let cancelled = false;
        setLoading(true);
        setDigest(null);
        setPredictions(null);
        setScenarios(null);

        // Primary content: unblock the panel as soon as the digest lands — never wait on
        // the slower ML / scenario calls (they populate their own blocks when ready).
        loadDigest(symbol, cacheBust)
            .then((d) => {
                if (!cancelled) setDigest(d);
            })
            .catch(() => {})
            .finally(() => {
                if (!cancelled) setLoading(false);
            });

        // Secondary, non-blocking: ML estimates + probabilistic scenarios.
        loadPredictions(symbol, cacheBust)
            .then((p) => {
                if (!cancelled) setPredictions(p);
            })
            .catch(() => {});
        loadScenarios(symbol, cacheBust)
            .then((s) => {
                if (!cancelled) setScenarios(s);
            })
            .catch(() => {});

        return () => {
            cancelled = true;
        };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [symbol, cacheBust]);

    const pa = (digest?.price_action ?? {}) as Record<string, unknown>;
    const fund = (digest?.fundamentals ?? {}) as Record<string, unknown>;
    const fundAnchors = (digest?.fundamental_anchors ?? {}) as Record<string, number | null>;
    const sectorCtx = (digest?.sector_context ?? {}) as Record<string, unknown>;
    const indicators = (digest?.technical_indicators ?? {}) as Record<string, unknown>;
    const factorAnchors = (indicators["factor_anchors"] ?? {}) as Record<string, FactorAnchor>;
    const series = (digest?.series ?? {}) as Record<string, unknown>;
    const stoxyRead: string | null = typeof digest?.stoxy_read === "string" ? digest.stoxy_read : null;
    const asOfDate: string | null = typeof pa["as_of_date"] === "string" ? (pa["as_of_date"] as string) : null;

    const price1y = (series["price_1y"] as PricePoint[] | undefined) ?? [];
    const sectorComparison = (series["sector_comparison_63d"] as SectorPoint[] | undefined) ?? [];

    const factorList: Array<{ key: keyof typeof factorAnchors; anchor: FactorAnchor }> = (
        ["momentum", "valuation", "quality", "sentiment", "insider"] as const
    )
        .map((k) => ({ key: k, anchor: factorAnchors[k] }))
        .filter((f) => f.anchor && f.anchor.score !== null);

    const outperformingPeers =
        (sectorCtx["outperforming_peers"] as string[] | null) ?? [];
    const underperformingPeers =
        (sectorCtx["underperforming_peers"] as string[] | null) ?? [];

    const scenarioHorizons = (scenarios?.horizons ?? []).filter((h) => !h.no_model && !h.error);

    const corpActions = (Array.isArray(digest?.corporate_actions) ? digest!.corporate_actions : []) as Array<Record<string, unknown>>;
    const insiderActivity = (Array.isArray(digest?.insider_activity) ? digest!.insider_activity : []) as Array<Record<string, unknown>>;
    const coverageTier: string | null = typeof digest?.coverage_tier === "string" ? (digest.coverage_tier as string) : null;

    return (
        <div className="holding-expansion" aria-label={`${symbol} position detail`}>
            {loading && (
                <div className="exp-loading" aria-busy="true" aria-label={`Loading ${symbol} detail`} />
            )}

            {/* Block 1 — Position snapshot + 1Y price sparkline */}
            {holding && (
                <>
                    <PositionSnapshot
                        holding={holding}
                        fiftyTwoHigh={pa["fifty_two_week_high"] as number | null}
                        fiftyTwoLow={pa["fifty_two_week_low"] as number | null}
                    />
                    {!loading && price1y.length > 0 && (
                        <PriceSparkline
                            data={price1y}
                            avgCost={holding.avg_price}
                            fiftyTwoHigh={pa["fifty_two_week_high"] as number | null}
                            fiftyTwoLow={pa["fifty_two_week_low"] as number | null}
                        />
                    )}
                </>
            )}

            {!holding && watching && <WatchingSnapshot watching={watching} />}

            {/* Block 2 — Stoxy read (LLM synthesis at the top) */}
            {!loading && (
                <StoxyReadBlock text={stoxyRead} asOfDate={asOfDate} />
            )}

            {/* Block 3 — What's happening: 3 plain-English observations with icons */}
            {!loading && (
                <div className="exp-block">
                    <h4 className="exp-block__heading">What&apos;s happening</h4>
                    <WhatsHappening
                        ltp={(pa["close"] as number | null) ?? null}
                        fiftyTwoHigh={pa["fifty_two_week_high"] as number | null}
                        fiftyTwoLow={pa["fifty_two_week_low"] as number | null}
                        stock3m={(sectorCtx["stock_3m_return_pct"] as number | null) ?? null}
                        sector3m={(sectorCtx["sector_3m_return_pct"] as number | null) ?? null}
                        sector={(sectorCtx["sector"] as string | null) ?? null}
                        sectorRegime={(sectorCtx["sector_regime"] as string | null) ?? null}
                        rankPct={(sectorCtx["sector_rank_3m_pct"] as number | null) ?? null}
                        outperformingPeersCount={outperformingPeers.length}
                        underperformingPeersCount={underperformingPeers.length}
                        roe={fund["roe"] as number | null}
                        roeMedian={fundAnchors["roe_median"] ?? null}
                        pe={fund["pe_ratio"] as number | null}
                        peMedian={fundAnchors["pe_median"] ?? null}
                        debtEquity={fund["debt_equity"] as number | null}
                        debtEquityMedian={fundAnchors["debt_equity_median"] ?? null}
                    />
                </div>
            )}

            {/* Block 4 — Statistical indicators with BulletChart per dimension */}
            {!loading && factorList.length > 0 && (
                <div className="exp-block">
                    <h4 className="exp-block__heading">Statistical indicators</h4>
                    <div className="bullet-chart-stack">
                        {factorList.map(({ key, anchor }) => (
                            <BulletChart
                                key={key}
                                label={anchor.label}
                                score={anchor.score}
                                value={anchor.value}
                                unit={anchor.unit}
                                range={anchor.range}
                                narrative={anchor.narrative}
                                inverted={anchor.inverted}
                            />
                        ))}
                    </div>
                    <p className="exp-block__note">
                        Each bar shows where this stock sits versus the NIFTY universe (or its own history).
                        Neutral readings, not buy / sell signals.
                    </p>
                </div>
            )}

            {/* Block 5 — Valuation: BoxAndTick anchored to universe medians */}
            {!loading && (fund["pe_ratio"] != null || fund["roe"] != null) && (
                <div className="exp-block">
                    <h4 className="exp-block__heading">Valuation</h4>
                    <div className="box-tick-stack">
                        {fund["pe_ratio"] != null && (
                            <BoxAndTick
                                label="P/E ratio"
                                value={fund["pe_ratio"] as number}
                                median={fundAnchors["pe_median"] ?? null}
                                rangeMin={factorAnchors["valuation"]?.range?.p10 ?? null}
                                rangeMax={factorAnchors["valuation"]?.range?.p90 ?? null}
                                rangeP25={factorAnchors["valuation"]?.range?.p25 ?? null}
                                rangeP75={factorAnchors["valuation"]?.range?.p75 ?? null}
                                unit="ratio"
                            />
                        )}
                        {fund["roe"] != null && (
                            <BoxAndTick
                                label="ROE"
                                value={fund["roe"] as number}
                                median={fundAnchors["roe_median"] ?? null}
                                unit="pct"
                            />
                        )}
                        {fund["debt_equity"] != null && (
                            <BoxAndTick
                                label="Debt / Equity"
                                value={fund["debt_equity"] as number}
                                median={fundAnchors["debt_equity_median"] ?? null}
                                unit="ratio"
                            />
                        )}
                    </div>
                    <p className="exp-block__note">
                        Box shows the NIFTY 50 inter-quartile range; tick marks the universe median.
                        Refresh date: {(fund["refresh_date"] as string) ?? "—"}.
                    </p>
                </div>
            )}

            {/* Block 6 — Sector context (3-line sparkline replaces the old table) */}
            {!loading && sectorComparison.length >= 10 && (
                <div className="exp-block">
                    <h4 className="exp-block__heading">Sector context</h4>
                    <SectorSparkline
                        data={sectorComparison}
                        sectorName={(sectorCtx["sector"] as string | null) ?? null}
                    />
                    <p className="exp-block__note">
                        3-month relative performance (both normalized to 100 at start).
                        Past performance is not indicative of future results.
                    </p>
                </div>
            )}

            {/* Block 7 — Risk contribution with BetaGauge */}
            {!loading && holding && <RiskBlock symbol={symbol} health={health} />}

            {/* Block 8 — Stoxy ML estimate / out-of-coverage note */}
            {!loading && (
                <div className="exp-block">
                    {coverageTier === "out_of_coverage" ? (
                        <div className="exp-no-coverage">
                            <span className="exp-no-coverage__label">ML estimates &amp; scenarios</span>
                            <span className="exp-no-coverage__note">
                                Outside Stoxy&apos;s ML coverage — statistical models run on NIFTY 50 stocks only.
                                We&apos;re expanding coverage to NIFTY 200 and beyond.
                            </span>
                        </div>
                    ) : (
                        <StoxyMlView data={predictions} tier={tier} />
                    )}
                </div>
            )}

            {/* Block 9 — Probabilistic scenarios (covered stocks only) */}
            {!loading && coverageTier !== "out_of_coverage" && scenarioHorizons.length > 0 && (
                <div className="exp-block">
                    <h4 className="exp-block__heading">Probabilistic scenarios</h4>
                    <p className="exp-block__note">
                        {scenarioHorizons.length} horizon{scenarioHorizons.length !== 1 ? "s" : ""} with scenario models available.
                    </p>
                </div>
            )}

            {/* Block 10 — Corporate actions + insider moves */}
            {!loading && (corpActions.length > 0 || insiderActivity.length > 0) && (
                <div className="exp-block">
                    <h4 className="exp-block__heading">Corporate actions &amp; insider moves</h4>
                    {corpActions.length > 0 && (
                        <div className="corp-events">
                            {corpActions.slice(0, 3).map((ca, i) => (
                                <div key={i} className="corp-event">
                                    <span className="corp-event__type">{String(ca.action_type ?? "Event")}</span>
                                    {ca.description != null ? <span className="corp-event__detail">{String(ca.description)}</span> : null}
                                    {ca.date != null ? <span className="corp-event__date">{fmtEventDate(ca.date as string)}</span> : null}
                                </div>
                            ))}
                        </div>
                    )}
                    {insiderActivity.length > 0 && (
                        <div className={`corp-events${corpActions.length > 0 ? " corp-events--spaced" : ""}`}>
                            {insiderActivity.slice(0, 3).map((ia, i) => {
                                const net = typeof ia.insider_net_shares === "number" ? ia.insider_net_shares : null;
                                const avgPx = typeof ia.avg_insider_price === "number" ? ia.avg_insider_price : null;
                                return (
                                    <div key={i} className="corp-event">
                                        <span className="corp-event__type">{net != null && net > 0 ? "Insider buying" : "Insider selling"}</span>
                                        {net != null && (
                                            <span className="corp-event__detail">
                                                {Math.abs(net).toLocaleString("en-IN")} shares{avgPx ? ` @ ₹${avgPx.toFixed(0)}` : ""}
                                            </span>
                                        )}
                                        {ia.date != null ? <span className="corp-event__date">{fmtEventDate(ia.date as string)}</span> : null}
                                    </div>
                                );
                            })}
                        </div>
                    )}
                    <p className="exp-block__note">Last 30 days. Source: company filings.</p>
                </div>
            )}

            {/* Block 11 — Recent news */}
            {!loading && digest && (
                <div className="exp-block">
                    <h4 className="exp-block__heading">Recent news</h4>
                    <NewsHeadlinesList
                        items={(digest["news_headlines"] as Array<Record<string, unknown>> | undefined) ?? []}
                    />
                </div>
            )}

            {/* Block 12 — CTA: Ask Stoxy */}
            <div className="exp-ctas">
                <Link
                    href={`/chat?q=Tell+me+about+${encodeURIComponent(symbol)}`}
                    className="exp-cta exp-cta--ghost"
                    aria-label={`Ask Stoxy about ${symbol}`}
                >
                    Ask Stoxy
                </Link>
            </div>
        </div>
    );
}
