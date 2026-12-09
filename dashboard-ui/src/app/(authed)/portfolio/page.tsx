"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";

import { AttentionFeed } from "@/components/portfolio/AttentionFeed";
import { ScenarioOutcomeCard } from "@/components/portfolio/ScenarioOutcomeCard";
import { PerformanceBehaviorSection } from "@/components/portfolio/PerformanceBehaviorSection";
import { ConcentrationDonut } from "@/components/portfolio/ConcentrationDonut";
import { SectorDonut } from "@/components/portfolio/SectorDonut";
import { PortfolioHealthPanel } from "@/components/portfolio/PortfolioHealthPanel";
import { HoldingsExpandableList } from "@/components/portfolio/HoldingsExpandableList";
import { WatchlistExpandableList } from "@/components/portfolio/WatchlistExpandableList";
import { PerformanceChart } from "@/components/portfolio/PerformanceChart";
import { CompositionMix } from "@/components/portfolio/CompositionMix";
import { DiversificationCard } from "@/components/portfolio/DiversificationCard";
import { XirrVsBenchmark, type XirrData } from "@/components/portfolio/XirrVsBenchmark";
import { DnaHero } from "@/components/portfolio/DnaHero";
import { StaleDataBanner } from "@/components/shared/StaleDataBanner";
import { DisclaimerFooter } from "@/components/shared/DisclaimerFooter";
import { useAuth } from "@/lib/auth-context";
import {
    fetchPortfolioOverview,
    fetchXirrVsBenchmark,
    fetchWatchlist,
    removeFromWatchlist,
    type WatchlistItem,
} from "@/lib/api";
import type {
    PortfolioHealthResponse,
    PortfolioOverviewResponse,
    OverviewHolding,
} from "@/lib/types";

// ── Formatters ───────────────────────────────────────────────────────────────

function fmtInr(val: number): string {
    if (val >= 10_000_000) return `₹${(val / 10_000_000).toFixed(2)} Cr`;
    if (val >= 100_000) return `₹${(val / 100_000).toFixed(2)} L`;
    return `₹${val.toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;
}

function fmtAsOf(iso: string | undefined): string {
    if (!iso) return "";
    const d = new Date(iso.endsWith("Z") || iso.includes("+") ? iso : iso + "Z");
    if (Number.isNaN(d.getTime())) return "";
    return d.toLocaleString("en-IN", {
        day: "numeric",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
    });
}

function fmtSignedPct(v: number | null): { text: string; cls: string } {
    if (v == null) return { text: "—", cls: "" };
    const sign = v > 0 ? "+" : "";
    return {
        text: `${sign}${v.toFixed(2)}%`,
        cls: v > 0 ? "pct--up" : v < 0 ? "pct--down" : "",
    };
}

// ── At a glance helpers ───────────────────────────────────────────────────────

function topN<T>(arr: T[], scoreFn: (x: T) => number | null, n = 3, dir: "asc" | "desc" = "desc"): T[] {
    return [...arr]
        .filter((x) => scoreFn(x) != null)
        .sort((a, b) => {
            const sa = scoreFn(a)!;
            const sb = scoreFn(b)!;
            return dir === "desc" ? sb - sa : sa - sb;
        })
        .slice(0, n);
}

// ── Sections ─────────────────────────────────────────────────────────────────

type AagTab = "holdings" | "watchlist" | "risk";

function AtAGlance({
    holdings,
    xirr,
    openRowKey,
    onToggle,
    onRemoveWatchlist,
    tier,
    cacheBust,
    watchlistItems,
    alertFiredAt,
    health,
}: {
    holdings: OverviewHolding[];
    xirr: XirrData | null;
    openRowKey: string | null;
    onToggle: (k: string | null) => void;
    onRemoveWatchlist: (symbol: string) => void;
    tier: string;
    cacheBust: number;
    watchlistItems: WatchlistItem[];
    alertFiredAt: Record<string, string | undefined>;
    health?: PortfolioHealthResponse;
}) {
    const [tab, setTab] = useState<AagTab>("holdings");

    const winners = topN(holdings, (h) => h.pnl_pct, 3);
    const losers = topN(holdings, (h) => h.pnl_pct, 3, "asc");
    const todayMovers = topN(
        holdings,
        (h) =>
            h.day_change != null && h.ltp != null && h.ltp > 0
                ? Math.abs((h.day_change / h.ltp) * 100)
                : null,
        3,
    );
    const hasMovers = todayMovers.length > 0 && todayMovers.some((h) => {
        if (h.day_change == null || h.ltp == null || h.ltp <= 0) return false;
        return Math.abs((h.day_change / h.ltp) * 100) > 0.01;
    });

    return (
        <div className="aag-section panel" style={{ maxWidth: 860, padding: "20px 24px" }}>
            <div className="aag-tabs" role="tablist" aria-label="At a glance">
                {(["holdings", "watchlist", "risk"] as AagTab[]).map((t) => (
                    <button
                        key={t}
                        role="tab"
                        aria-selected={tab === t}
                        onClick={() => setTab(t)}
                        className={`aag-tab${tab === t ? " active" : ""}`}
                    >
                        {t === "holdings"
                            ? `Holdings (${holdings.length})`
                            : t === "watchlist"
                            ? `Watchlist (${watchlistItems.length})`
                            : "Composition"}
                    </button>
                ))}
            </div>

            {tab === "holdings" && (
                <>
                    {holdings.length === 0 ? (
                        <p className="aag-empty">No holdings to show.</p>
                    ) : (
                        <>
                            {/* Winners / Losers row */}
                            <div className="aag-grid" style={{ marginBottom: 16 }}>
                                {winners.length > 0 && (
                                    <div className="aag-card">
                                        <p className="aag-card__label">Top gainers</p>
                                        <ul className="aag-movers-list">
                                            {winners.map((h) => {
                                                const f = fmtSignedPct(h.pnl_pct);
                                                return (
                                                    <li key={h.symbol} className="aag-mover-row">
                                                        <span className="aag-mover-sym">{h.symbol}</span>
                                                        <span className={`aag-mover-pct ${f.cls}`}>{f.text}</span>
                                                    </li>
                                                );
                                            })}
                                        </ul>
                                    </div>
                                )}
                                {losers.length > 0 && (
                                    <div className="aag-card">
                                        <p className="aag-card__label">Top laggards</p>
                                        <ul className="aag-movers-list">
                                            {losers.map((h) => {
                                                const f = fmtSignedPct(h.pnl_pct);
                                                return (
                                                    <li key={h.symbol} className="aag-mover-row">
                                                        <span className="aag-mover-sym">{h.symbol}</span>
                                                        <span className={`aag-mover-pct ${f.cls}`}>{f.text}</span>
                                                    </li>
                                                );
                                            })}
                                        </ul>
                                    </div>
                                )}
                                {hasMovers && (
                                    <div className="aag-card">
                                        <p className="aag-card__label">Today&apos;s movers</p>
                                        <ul className="aag-movers-list">
                                            {todayMovers.map((h) => {
                                                const dayPct =
                                                    h.day_change != null && h.ltp != null && h.ltp > 0
                                                        ? (h.day_change / h.ltp) * 100
                                                        : null;
                                                const f = fmtSignedPct(dayPct);
                                                return (
                                                    <li key={h.symbol} className="aag-mover-row">
                                                        <span className="aag-mover-sym">{h.symbol}</span>
                                                        <span className={`aag-mover-pct ${f.cls}`}>{f.text}</span>
                                                    </li>
                                                );
                                            })}
                                        </ul>
                                    </div>
                                )}
                            </div>

                            {/* Inline expandable holdings */}
                            <HoldingsExpandableList
                                holdings={holdings}
                                openRowKey={openRowKey}
                                onToggle={onToggle}
                                health={health}
                                tier={tier}
                                cacheBust={cacheBust}
                            />
                        </>
                    )}
                </>
            )}

            {tab === "watchlist" && (
                watchlistItems.length === 0 ? (
                    <p className="aag-empty">
                        No symbols in your watchlist.{" "}
                        <Link href="/watchlist" style={{ color: "var(--text)" }}>
                            Add some →
                        </Link>
                    </p>
                ) : (
                    <WatchlistExpandableList
                        items={watchlistItems}
                        openRowKey={openRowKey}
                        onToggle={onToggle}
                        onRemove={onRemoveWatchlist}
                        alertFiredAt={alertFiredAt}
                        tier={tier}
                        cacheBust={cacheBust}
                    />
                )
            )}

            {tab === "risk" && (
                <div>
                    {/* Diversification score */}
                    {health?.portfolio_metrics?.diversification && (
                        <div style={{ marginBottom: 16 }}>
                            <DiversificationCard data={health.portfolio_metrics.diversification} />
                        </div>
                    )}

                    {/* Sector mix (donut) — sectors as a pie, up here with the composition */}
                    {health && (
                        <div style={{ marginBottom: 20 }}>
                            <SectorDonut health={health} />
                        </div>
                    )}

                    {/* Single-stock concentration (donut) — replaces the old text warnings panel */}
                    {health && (
                        <div style={{ marginBottom: 20 }}>
                            <ConcentrationDonut health={health} />
                        </div>
                    )}

                    {/* Composition fingerprint: cap / quality / valuation (sector is the donut above) */}
                    {health && (
                        <div style={{ marginBottom: 20 }}>
                            <CompositionMix health={health} showSector={false} />
                        </div>
                    )}

                    {/* XIRR */}
                    {xirr && (
                        <div className="aag-xirr-block">
                            <XirrVsBenchmark data={xirr} />
                        </div>
                    )}

                    {/* Performance chart */}
                    <div style={{ marginTop: 16 }}>
                        <PerformanceChart />
                    </div>
                </div>
            )}
        </div>
    );
}

// ── Main page ─────────────────────────────────────────────────────────────────

export default function PortfolioPage() {
    const { effectiveTier } = useAuth();

    const [overview, setOverview] = useState<PortfolioOverviewResponse | null>(null);
    const [healthLoading, setHealthLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);
    const [brokerDown, setBrokerDown] = useState(false);
    const [notConnected, setNotConnected] = useState(false);
    const [xirr, setXirr] = useState<XirrData | null>(null);
    const [watchlistItems, setWatchlistItems] = useState<WatchlistItem[]>([]);
    const [cacheBust, setCacheBust] = useState(0);

    // Shared expansion state across holdings + watchlist — only one row open at a time
    const [openRowKey, setOpenRowKey] = useState<string | null>(null);

    const handleToggle = useCallback((key: string | null) => {
        setOpenRowKey((prev) => (prev === key ? null : key));
    }, []);

    const handleRemoveWatchlist = useCallback(async (symbol: string) => {
        let prev: WatchlistItem[] = [];
        setWatchlistItems((cur) => {
            prev = cur;
            return cur.filter((i) => i.symbol !== symbol); // optimistic
        });
        setOpenRowKey((k) => (k === `w:${symbol}` ? null : k)); // close if the removed row was open
        try {
            await removeFromWatchlist(symbol);
        } catch {
            setWatchlistItems(prev); // roll back on failure
        }
    }, []);

    const loadOverview = useCallback(async () => {
        setHealthLoading(true);
        setError(null);
        setBrokerDown(false);
        setNotConnected(false);
        try {
            const data = await fetchPortfolioOverview();
            setOverview(data);
        } catch (err: unknown) {
            const msg = err instanceof Error ? err.message : String(err);
            if (msg.includes("401") || msg.includes("403")) {
                setNotConnected(true);
            } else if (msg.includes("token_expired") || msg.includes("503")) {
                setBrokerDown(true);
            } else {
                setError("Failed to analyse your portfolio. Please try again.");
            }
        } finally {
            setHealthLoading(false);
        }
    }, []);

    const loadAll = useCallback(() => {
        loadOverview();
        fetchXirrVsBenchmark()
            .then((d) => setXirr(d as XirrData))
            .catch(() => {});
        fetchWatchlist()
            .then(setWatchlistItems)
            .catch(() => {});
        setCacheBust((n) => n + 1);
    }, [loadOverview]);

    useEffect(() => {
        loadAll();
    }, [loadAll]);

    const h = (overview?.health as PortfolioHealthResponse | undefined) ?? undefined;
    const m = h?.portfolio_metrics;
    const hasNoHoldings = overview?.status === "no_holdings";
    const showIntelligence = !!overview && !hasNoHoldings && !healthLoading && !notConnected && !brokerDown && !!h;
    // Holdings synced, but the risk decompose failed or missed the fan-collect deadline
    // (cold cache) → backend returns health=null. Show an honest 'still computing' state
    // rather than a blank page or a half-rendered intelligence block that would crash.
    const healthDegraded =
        !!overview && !hasNoHoldings && !healthLoading && !notConnected && !brokerDown && !error && !h;
    const holdings = overview?.holdings_summary ?? [];

    // Hero P&L strip (GAP 5): total P&L = Σ(pnl); day P&L = Σ(day_change × qty),
    // since day_change is the per-share daily move (see the day-% math below).
    const heroTotalPnl = holdings.length
        ? holdings.reduce((a, x) => a + (x.pnl ?? 0), 0)
        : null;
    const heroDayPnl = holdings.some((x) => x.day_change != null)
        ? holdings.reduce((a, x) => a + (x.day_change ?? 0) * (x.qty ?? 0), 0)
        : null;

    // V12 — "what's moved today": the largest daily movers, honestly framed as today's
    // change (no persistence, so no fake "since Monday"). day% = day_change / ltp × 100.
    const todayMovers = holdings
        .filter((x) => x.day_change != null && x.ltp != null && x.ltp > 0 && Math.abs((x.day_change! / x.ltp!) * 100) >= 1)
        .map((x) => ({ sym: x.symbol, pct: (x.day_change! / x.ltp!) * 100 }))
        .sort((a, b) => Math.abs(b.pct) - Math.abs(a.pct))
        .slice(0, 2);

    // Alert fired map (placeholder — could be populated from guardian alerts)
    const alertFiredAt: Record<string, string | undefined> = {};
    for (const ga of overview?.guardian_alerts ?? []) {
        if (ga.rule_name && typeof ga.rule_name === "string") {
            // Guardian alerts don't have per-symbol timestamps in this shape;
            // mark symbol if the intervention message mentions it
            for (const h of holdings) {
                if (
                    typeof ga.intervention_message === "string" &&
                    ga.intervention_message.includes(h.symbol)
                ) {
                    alertFiredAt[h.symbol] = ga.created_at;
                }
            }
        }
    }

    return (
        <main className="page-shell">
            {/* Hero */}
            <div className="hero">
                <p className="eyebrow">Portfolio</p>
                <h1>Portfolio Intelligence</h1>
                <p className="hero-copy" style={{ maxWidth: 620, marginTop: 10, lineHeight: 1.6 }}>
                    Not a copy of your broker screen — an analysis of it. Holdings, watchlist,
                    sector mix, and risk in one place. Expand any row for the full story.
                </p>

                {showIntelligence && m && (
                    <div className="pf-hero-summary">
                        <span>
                            <strong>{fmtInr(h!.total_notional_inr)}</strong> across{" "}
                            {m.n_positions} position{m.n_positions !== 1 ? "s" : ""}
                        </span>
                        {overview!.as_of && (
                            <span className="pf-hero-asof">as of {fmtAsOf(overview!.as_of)}</span>
                        )}
                        <button
                            type="button"
                            className="pf-hero-refresh"
                            onClick={loadAll}
                            aria-label="Refresh portfolio analysis"
                        >
                            ↻ Refresh
                        </button>
                        <Link href="/connect" className="pf-hero-manage">
                            Manage connection
                        </Link>
                    </div>
                )}

                {showIntelligence && overview?.dna && (
                    <DnaHero
                        dna={overview.dna}
                        hasTradeHistory={overview.has_trade_history ?? false}
                        dayPnl={heroDayPnl}
                        totalPnl={heroTotalPnl}
                        xirr={xirr}
                    />
                )}

                {showIntelligence && todayMovers.length > 0 && (
                    <p
                        role="note"
                        style={{
                            margin: "10px 0 0", maxWidth: 860, fontSize: "0.82rem",
                            color: "var(--muted)", lineHeight: 1.5,
                        }}
                    >
                        <span
                            style={{
                                display: "inline-block", marginRight: 8, fontSize: "0.68rem",
                                fontWeight: 700, letterSpacing: "0.05em", textTransform: "uppercase",
                                color: "var(--text)",
                            }}
                        >
                            Today
                        </span>
                        {todayMovers.map((mv, i) => (
                            <span key={mv.sym}>
                                {i > 0 && ", "}
                                {mv.sym}{" "}
                                <span style={{ color: mv.pct >= 0 ? "var(--good)" : "var(--critical)", fontVariantNumeric: "tabular-nums" }}>
                                    {mv.pct >= 0 ? "+" : "−"}{Math.abs(mv.pct).toFixed(1)}%
                                </span>
                            </span>
                        ))}
                        {" moved most in your book."}
                    </p>
                )}
            </div>

            {/* Broker token expired */}
            {brokerDown && (
                <div style={{ maxWidth: 860 }}>
                    <StaleDataBanner visible reason="broker" reconnectHref="/connect" />
                </div>
            )}

            {/* Not connected */}
            {notConnected && !healthLoading && (
                <div className="panel" style={{ maxWidth: 860 }}>
                    <div className="cold-start" style={{ textAlign: "center", padding: "8px 0" }}>
                        <div className="cold-start__icon" aria-hidden="true">🔌</div>
                        <p className="cold-start__title">No broker connected</p>
                        <p className="cold-start__body">
                            Connect your Zerodha account to unlock portfolio intelligence.
                        </p>
                        <Link href="/connect" className="cold-start__cta">
                            Connect your broker →
                        </Link>
                    </div>
                </div>
            )}

            {/* Loading */}
            {healthLoading && (
                <div className="panel" style={{ maxWidth: 860 }}>
                    <p style={{ color: "var(--muted)", fontSize: "0.85rem" }}>
                        Analysing your holdings — beta, sector mix, and concentration…
                    </p>
                </div>
            )}

            {/* Generic error */}
            {error && !healthLoading && (
                <div className="panel" style={{ maxWidth: 860 }}>
                    <p role="alert" style={{ color: "var(--critical)", fontSize: "0.88rem" }}>
                        {error}{" "}
                        <button
                            onClick={loadAll}
                            style={{ marginLeft: 8, cursor: "pointer", textDecoration: "underline" }}
                        >
                            Retry
                        </button>
                    </p>
                </div>
            )}

            {/* No holdings */}
            {hasNoHoldings && !healthLoading && (
                <div className="panel" style={{ maxWidth: 860 }}>
                    <div className="cold-start" style={{ textAlign: "center", padding: "8px 0" }}>
                        <div className="cold-start__icon" aria-hidden="true">📭</div>
                        <p className="cold-start__title">No holdings to analyse yet</p>
                        <p className="cold-start__body">
                            Your Zerodha account is connected but we didn&apos;t find any equity holdings.
                        </p>
                        <Link href="/connect" className="cold-start__cta">
                            Manage connection →
                        </Link>
                    </div>
                </div>
            )}

            {/* Health degraded — holdings synced but risk analysis failed/timed out.
                Honest 'still computing' panel instead of a blank or half-rendered page. */}
            {healthDegraded && (
                <div className="panel" style={{ maxWidth: 860 }}>
                    <div className="cold-start" style={{ textAlign: "center", padding: "8px 0" }}>
                        <div className="cold-start__icon" aria-hidden="true">⏳</div>
                        <p className="cold-start__title">Finishing your analysis…</p>
                        <p className="cold-start__body">
                            Your holdings are synced. The full risk breakdown — beta, concentration,
                            and sector mix — is taking a moment to compute. Refresh to try again.
                        </p>
                        <button
                            type="button"
                            onClick={loadAll}
                            className="cold-start__cta"
                            style={{ fontFamily: "inherit", cursor: "pointer", minHeight: 44, display: "inline-flex", alignItems: "center" }}
                        >
                            ↻ Refresh analysis
                        </button>
                    </div>
                </div>
            )}

            {showIntelligence && h && (
                <>
                    {/* ── At a glance (tabs: Holdings · Watchlist · Risk) ── */}
                    <AtAGlance
                        holdings={holdings}
                        xirr={xirr}
                        openRowKey={openRowKey}
                        onToggle={handleToggle}
                        onRemoveWatchlist={handleRemoveWatchlist}
                        tier={effectiveTier}
                        cacheBust={cacheBust}
                        watchlistItems={watchlistItems}
                        alertFiredAt={alertFiredAt}
                        health={h}
                    />

                    {/* ── Needs attention (self-fetching, non-blocking) ── */}
                    <div className="panel" style={{ maxWidth: 860 }}>
                        <AttentionFeed />
                    </div>

                    {/* ── Performance & behaviour (Mirror inline, self-fetching) ── */}
                    <div className="panel" style={{ maxWidth: 860 }}>
                        <PerformanceBehaviorSection />
                    </div>

                    {/* ── Full risk decomposition ── */}
                    <div className="panel" style={{ maxWidth: 860 }}>
                        <div className="panel-header">
                            <div>
                                <h2 style={{ margin: 0 }}>Risk breakdown</h2>
                                <p className="panel-subtitle" style={{ margin: "6px 0 0", fontSize: "0.88rem" }}>
                                    Portfolio-level beta, volatility, and Value-at-Risk. Sector &amp;
                                    market-cap mix are in Composition above; per-holding risk is inside each holding.
                                </p>
                            </div>
                        </div>
                        <PortfolioHealthPanel data={h} showPositions={false} showComposition={false} />
                    </div>

                    {/* ── Range of outcomes — intentionally last: a forward-looking, lowest-
                        priority glance that shouldn't push down the holdings/risk content ── */}
                    <div className="panel" style={{ maxWidth: 860 }}>
                        <ScenarioOutcomeCard />
                    </div>

                    {/* Mirror lives inline in PerformanceBehaviorSection above (which already
                        links to the full report + shows the import CTA); no separate cross-link
                        panel needed here. */}
                </>
            )}

            <DisclaimerFooter suffix="Beta, volatility, and VaR are computed from historical prices and a diagonal covariance approximation — actual risk may be higher in correlated drawdowns. Not investment advice." />

            <style>{`
                .pf-hero-summary {
                    display: flex;
                    align-items: center;
                    gap: 16px;
                    flex-wrap: wrap;
                    margin-top: 16px;
                    font-size: 0.9rem;
                    color: var(--text);
                }
                .pf-hero-summary strong { font-variant-numeric: tabular-nums; }
                .pf-hero-asof { font-size: 0.8rem; color: var(--muted); }
                .pf-hero-refresh, .pf-hero-manage {
                    font-family: var(--font-body), sans-serif;
                    font-size: 0.8rem;
                    font-weight: 600;
                    padding: 6px 14px;
                    border-radius: 7px;
                    border: 1px solid var(--panel-border);
                    background: transparent;
                    color: var(--muted);
                    cursor: pointer;
                    text-decoration: none;
                    display: inline-flex;
                    align-items: center;
                    transition: color 120ms ease, background 120ms ease;
                    min-height: 36px;
                }
                .pf-hero-refresh:hover, .pf-hero-manage:hover { color: var(--text); background: var(--bg-strong); }
            `}</style>
        </main>
    );
}
