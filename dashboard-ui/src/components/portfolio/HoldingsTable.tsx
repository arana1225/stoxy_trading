"use client";

import Link from "next/link";

import type { HoldingItem } from "@/lib/api";

interface Props {
    holdings: HoldingItem[];
    asOf: string;
    stale: boolean;
    loading: boolean;
    error: string | null;
    onRefresh: () => void;
    /** When provided, each symbol cell links to this href (e.g. position detail). */
    hrefForSymbol?: (symbol: string) => string;
    /** Symbols with a READY ML model — renders a neutral "ML" coverage chip. */
    mlReadySymbols?: string[];
}

function fmt(n: number, decimals = 2): string {
    return new Intl.NumberFormat("en-IN", {
        minimumFractionDigits: decimals,
        maximumFractionDigits: decimals,
    }).format(n);
}

function fmtInr(n: number): string {
    return new Intl.NumberFormat("en-IN", {
        style: "currency",
        currency: "INR",
        maximumFractionDigits: 0,
    }).format(n);
}

function formatAsOf(iso: string): string {
    if (!iso) return "";
    try {
        return new Intl.DateTimeFormat("en-IN", {
            timeStyle: "short",
            dateStyle: "short",
            timeZone: "Asia/Kolkata",
        }).format(new Date(iso));
    } catch {
        return iso;
    }
}

function PnLCell({ value }: { value: number }) {
    const isPos = value >= 0;
    return (
        <span className={isPos ? "ht-positive" : "ht-negative"}>
            {isPos ? "+" : ""}
            {fmtInr(value)}
        </span>
    );
}

function DayChangeCell({ value }: { value: number }) {
    const isPos = value >= 0;
    return (
        <span className={`ht-badge ${isPos ? "ht-badge--up" : "ht-badge--down"}`}>
            {isPos ? "▲" : "▼"} {fmt(Math.abs(value))}%
        </span>
    );
}

export function HoldingsTable({
    holdings,
    asOf,
    stale,
    loading,
    error,
    onRefresh,
    hrefForSymbol,
    mlReadySymbols,
}: Props) {
    const mlReady = new Set(mlReadySymbols ?? []);
    if (loading) {
        return (
            <div className="ht-loading" aria-busy="true" aria-label="Loading holdings">
                {[...Array(5)].map((_, i) => (
                    <div key={i} className="ht-skeleton-row">
                        <div className="ht-skel ht-skel--symbol" />
                        <div className="ht-skel ht-skel--num" />
                        <div className="ht-skel ht-skel--num" />
                        <div className="ht-skel ht-skel--num" />
                    </div>
                ))}
            </div>
        );
    }

    if (error) {
        return (
            <div className="ht-error" role="alert">
                <p>{error}</p>
                <button className="ht-retry" onClick={onRefresh}>Retry</button>
            </div>
        );
    }

    if (holdings.length === 0) {
        return (
            <div className="ht-empty">
                <p className="ht-empty__title">No holdings found</p>
                <p className="ht-empty__hint">
                    Connect your Zerodha account to sync your portfolio.
                </p>
            </div>
        );
    }

    const totalPnl = holdings.reduce((s, h) => s + h.pnl, 0);
    const totalValue = holdings.reduce((s, h) => s + h.ltp * h.qty, 0);

    return (
        <div className="ht-wrap">
            {/* Header bar */}
            <div className="ht-bar">
                <div className="ht-bar__stats">
                    <span className="ht-stat">
                        <span className="ht-stat__label">Portfolio value</span>
                        <span className="ht-stat__value">{fmtInr(totalValue)}</span>
                    </span>
                    <span className="ht-stat">
                        <span className="ht-stat__label">Total P&amp;L</span>
                        <span className={`ht-stat__value ${totalPnl >= 0 ? "ht-positive" : "ht-negative"}`}>
                            {totalPnl >= 0 ? "+" : ""}{fmtInr(totalPnl)}
                        </span>
                    </span>
                    <span className="ht-stat">
                        <span className="ht-stat__label">Holdings</span>
                        <span className="ht-stat__value">{holdings.length}</span>
                    </span>
                </div>
                <div className="ht-bar__meta">
                    {stale && (
                        <span className="ht-stale" title="Data is older than 35 minutes">
                            Stale data
                        </span>
                    )}
                    {asOf && <span className="ht-as-of">as of {formatAsOf(asOf)}</span>}
                    <button className="ht-refresh" onClick={onRefresh} aria-label="Refresh holdings">
                        <svg width="14" height="14" viewBox="0 0 14 14" fill="none" aria-hidden="true">
                            <path d="M12 7A5 5 0 1 1 7 2a5 5 0 0 1 4.5 2.8" stroke="#64748B" strokeWidth="1.5" strokeLinecap="round" />
                            <path d="M12 2v3h-3" stroke="#64748B" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
                        </svg>
                        Refresh
                    </button>
                </div>
            </div>

            {/* Table */}
            <div className="ht-scroll" role="region" aria-label="Holdings table">
                <table className="ht-table" aria-label={`${holdings.length} holdings`}>
                    <thead>
                        <tr>
                            <th scope="col" className="ht-th ht-th--left">Symbol</th>
                            <th scope="col" className="ht-th ht-th--right">Qty</th>
                            <th scope="col" className="ht-th ht-th--right">Avg Price</th>
                            <th scope="col" className="ht-th ht-th--right">LTP</th>
                            <th scope="col" className="ht-th ht-th--right">P&amp;L</th>
                            <th scope="col" className="ht-th ht-th--right">Day Chg</th>
                        </tr>
                    </thead>
                    <tbody>
                        {holdings.map((h) => {
                            const isMlReady = mlReady.has(h.symbol);
                            const symbolInner = (
                                <>
                                    <span className="ht-symbol">{h.symbol}</span>
                                    <span className="ht-exchange">{h.exchange}</span>
                                </>
                            );
                            return (
                            <tr key={h.symbol} className="ht-row">
                                <td className="ht-td">
                                    <div className="ht-symbol-cell">
                                        {hrefForSymbol ? (
                                            <Link
                                                href={hrefForSymbol(h.symbol)}
                                                className="ht-symbol-link"
                                                aria-label={`View ${h.symbol} details`}
                                            >
                                                {symbolInner}
                                            </Link>
                                        ) : (
                                            symbolInner
                                        )}
                                        {isMlReady && (
                                            <span className="ht-ml-chip" title="A calibrated ML model covers this symbol">
                                                ML
                                            </span>
                                        )}
                                    </div>
                                </td>
                                <td className="ht-td ht-td--right ht-mono">{fmt(h.qty, 0)}</td>
                                <td className="ht-td ht-td--right ht-mono">₹{fmt(h.avg_price)}</td>
                                <td className="ht-td ht-td--right ht-mono">₹{fmt(h.ltp)}</td>
                                <td className="ht-td ht-td--right">
                                    <PnLCell value={h.pnl} />
                                </td>
                                <td className="ht-td ht-td--right">
                                    <DayChangeCell value={h.day_change} />
                                </td>
                            </tr>
                            );
                        })}
                    </tbody>
                </table>
            </div>

            <style>{`
                .ht-wrap {
                    background: var(--panel);
                    border: 1px solid var(--panel-border);
                    border-radius: 12px;
                    overflow: hidden;
                    font-family: var(--font-body), system-ui, sans-serif;
                }
                .ht-bar {
                    display: flex;
                    align-items: center;
                    justify-content: space-between;
                    gap: 16px;
                    flex-wrap: wrap;
                    padding: 14px 16px;
                    border-bottom: 1px solid var(--panel-border);
                }
                .ht-bar__stats { display: flex; gap: 24px; flex-wrap: wrap; }
                .ht-stat { display: flex; flex-direction: column; gap: 2px; }
                .ht-stat__label { font-size: 10px; font-weight: 500; text-transform: uppercase; letter-spacing: 0.7px; color: var(--muted); }
                .ht-stat__value { font-size: 15px; font-weight: 600; color: var(--text); font-variant-numeric: tabular-nums; }
                .ht-bar__meta { display: flex; align-items: center; gap: 10px; }
                .ht-stale {
                    font-size: 11px;
                    color: var(--warning);
                    background: rgba(215,165,17,0.12);
                    padding: 2px 8px;
                    border-radius: 4px;
                    border: 1px solid rgba(215,165,17,0.28);
                }
                .ht-as-of { font-size: 11px; color: var(--muted); white-space: nowrap; }
                .ht-refresh {
                    font-family: inherit;
                    font-size: 12px;
                    font-weight: 500;
                    color: var(--muted);
                    background: transparent;
                    border: 1px solid var(--panel-border);
                    border-radius: 6px;
                    padding: 5px 10px;
                    cursor: pointer;
                    display: inline-flex;
                    align-items: center;
                    gap: 5px;
                    transition: color 150ms ease, border-color 150ms ease;
                    min-height: 28px;
                }
                .ht-refresh:hover { color: var(--text); border-color: var(--muted); }
                .ht-refresh:focus-visible { outline: 2px solid var(--good); outline-offset: 2px; }

                /* Table */
                .ht-scroll { overflow-x: auto; }
                .ht-table {
                    width: 100%;
                    border-collapse: collapse;
                    font-size: 13px;
                    color: var(--text);
                    min-width: 560px;
                }
                .ht-th {
                    padding: 10px 12px;
                    font-size: 11px;
                    font-weight: 600;
                    letter-spacing: 0.5px;
                    text-transform: uppercase;
                    color: var(--muted);
                    border-bottom: 1px solid var(--panel-border);
                    white-space: nowrap;
                }
                .ht-th--left { text-align: left; }
                .ht-th--right { text-align: right; }
                .ht-row { border-bottom: 1px solid var(--panel-border); transition: background 100ms ease; }
                .ht-row:last-child { border-bottom: none; }
                .ht-row:hover { background: var(--bg-strong); }
                .ht-td { padding: 10px 12px; vertical-align: middle; color: var(--text); }
                .ht-td--right { text-align: right; }
                .ht-mono { font-variant-numeric: tabular-nums; }
                .ht-symbol-cell { display: flex; flex-direction: column; gap: 2px; }
                .ht-symbol { font-size: 13px; font-weight: 600; color: var(--text); }
                .ht-exchange { font-size: 10px; color: var(--muted); font-weight: 500; }
                .ht-positive { color: var(--good); font-variant-numeric: tabular-nums; font-weight: 500; }
                .ht-negative { color: var(--critical); font-variant-numeric: tabular-nums; font-weight: 500; }
                .ht-badge {
                    display: inline-block;
                    font-size: 11px;
                    font-weight: 600;
                    padding: 2px 6px;
                    border-radius: 4px;
                    font-variant-numeric: tabular-nums;
                }
                .ht-badge--up { background: rgba(31,143,97,0.12); color: var(--good); }
                .ht-badge--down { background: rgba(186,60,28,0.12); color: var(--critical); }

                /* Loading skeleton */
                .ht-loading { display: flex; flex-direction: column; gap: 1px; padding: 8px; }
                .ht-skeleton-row {
                    display: flex;
                    gap: 12px;
                    padding: 10px 12px;
                    align-items: center;
                }
                .ht-skel {
                    height: 14px;
                    background: var(--bg-strong);
                    border-radius: 3px;
                    animation: ht-shimmer 1.2s ease-in-out infinite;
                }
                .ht-skel--symbol { width: 80px; }
                .ht-skel--num { width: 60px; }
                @keyframes ht-shimmer {
                    0%, 100% { opacity: 1; }
                    50% { opacity: 0.4; }
                }

                /* Error / empty */
                .ht-error {
                    padding: 32px 16px;
                    text-align: center;
                    font-family: var(--font-body), sans-serif;
                    color: var(--critical);
                    font-size: 13px;
                }
                .ht-retry {
                    font-family: inherit;
                    margin-top: 12px;
                    font-size: 12px;
                    padding: 6px 16px;
                    border: 1px solid var(--panel-border);
                    background: transparent;
                    color: var(--text);
                    border-radius: 6px;
                    cursor: pointer;
                    min-height: 32px;
                }
                .ht-retry:hover { background: var(--bg-strong); }
                .ht-empty {
                    padding: 40px 16px;
                    text-align: center;
                    font-family: var(--font-body), sans-serif;
                }
                .ht-empty__title { font-size: 14px; font-weight: 600; color: var(--text); margin: 0 0 6px; }
                .ht-empty__hint { font-size: 12px; color: var(--muted); margin: 0; }
            `}</style>
        </div>
    );
}
