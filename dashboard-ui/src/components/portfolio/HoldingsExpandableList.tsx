"use client";

import { HoldingExpansion } from "./HoldingExpansion";
import {
    scheduleExpansionPrefetch,
    cancelExpansionPrefetch,
    prefetchExpansion,
} from "@/lib/expansionData";
import type { OverviewHolding, PortfolioHealthResponse } from "@/lib/types";

type Props = {
    holdings: OverviewHolding[];
    openRowKey: string | null;
    onToggle: (key: string | null) => void;
    health?: PortfolioHealthResponse;
    tier: string;
    cacheBust: number;
};

function fmtSignedPct(v: number | null): { text: string; cls: string } {
    if (v == null) return { text: "—", cls: "" };
    const sign = v > 0 ? "+" : "";
    return {
        text: `${sign}${v.toFixed(2)}%`,
        cls: v > 0 ? "pct--up" : v < 0 ? "pct--down" : "",
    };
}

function fmtPrice(v: number | null): string {
    return v == null ? "—" : `₹${v.toFixed(2)}`;
}

function fmtInrCompact(v: number | null): string {
    if (v == null) return "—";
    const a = Math.abs(v);
    if (a >= 10_000_000) return `₹${(v / 10_000_000).toFixed(2)}Cr`;
    if (a >= 100_000) return `₹${(v / 100_000).toFixed(2)}L`;
    return `₹${Math.round(v).toLocaleString("en-IN")}`;
}

function fmtQty(v: number | null): string {
    return v == null ? "—" : v.toLocaleString("en-IN");
}

export function HoldingsExpandableList({
    holdings,
    openRowKey,
    onToggle,
    health,
    tier,
    cacheBust,
}: Props) {
    if (holdings.length === 0) return null;

    return (
        <div className="hl-table">
            {/* Column headers — read once by screen readers, then each row's values follow */}
            <div className="hl-head">
                <span className="hl-h hl-h--sym">Stock</span>
                <span className="hl-h hl-h--num">LTP</span>
                <span className="hl-h hl-h--num hl-h--avg">Avg cost</span>
                <span className="hl-h hl-h--num hl-h--qty">Qty</span>
                <span className="hl-h hl-h--num">Value</span>
                <span className="hl-h hl-h--num">P&amp;L</span>
                <span className="hl-h hl-h--chev" aria-hidden="true" />
            </div>

            <ul className="hl-list" aria-label="Holdings">
                {holdings.map((h) => {
                    const key = `h:${h.symbol}`;
                    const isOpen = openRowKey === key;
                    const pnlFmt = fmtSignedPct(h.pnl_pct);
                    const value = h.ltp != null && h.qty != null ? h.ltp * h.qty : null;

                    return (
                        <li key={h.symbol} className={`hl-row${isOpen ? " hl-row--open" : ""}`}>
                            <button
                                type="button"
                                className="hl-row-trigger"
                                onClick={() => onToggle(isOpen ? null : key)}
                                onPointerEnter={() => scheduleExpansionPrefetch(h.symbol, cacheBust)}
                                onPointerLeave={() => cancelExpansionPrefetch(h.symbol)}
                                onFocus={() => prefetchExpansion(h.symbol, cacheBust)}
                                aria-expanded={isOpen}
                                aria-controls={`hl-expansion-${h.symbol}`}
                            >
                                <span className="hl-cell hl-cell--sym">
                                    <span className="hl-row-symbol">{h.symbol}</span>
                                    {h.ml_coverage === "READY" && (
                                        <span className="hl-ml-chip" aria-label="ML coverage available">
                                            ML
                                        </span>
                                    )}
                                </span>
                                <span className="hl-cell hl-cell--num tabular-nums" aria-label={`LTP ${fmtPrice(h.ltp)}`}>
                                    {fmtPrice(h.ltp)}
                                </span>
                                <span
                                    className="hl-cell hl-cell--num hl-cell--avg tabular-nums"
                                    aria-label={`Average cost ${fmtPrice(h.avg_price)}`}
                                >
                                    {fmtPrice(h.avg_price)}
                                </span>
                                <span
                                    className="hl-cell hl-cell--num hl-cell--qty tabular-nums"
                                    aria-label={`Quantity ${fmtQty(h.qty)}`}
                                >
                                    {fmtQty(h.qty)}
                                </span>
                                <span
                                    className="hl-cell hl-cell--num tabular-nums"
                                    aria-label={`Value ${fmtInrCompact(value)}`}
                                >
                                    {fmtInrCompact(value)}
                                </span>
                                <span
                                    className={`hl-cell hl-cell--num tabular-nums ${pnlFmt.cls}`}
                                    aria-label={`Profit and loss ${pnlFmt.text}`}
                                >
                                    {pnlFmt.text}
                                </span>
                                <span className="hl-cell hl-cell--chev" aria-hidden="true">
                                    {isOpen ? "▲" : "▼"}
                                </span>
                            </button>

                            {isOpen && (
                                <div
                                    id={`hl-expansion-${h.symbol}`}
                                    className="hl-expansion"
                                    role="region"
                                    aria-label={`${h.symbol} holding detail`}
                                >
                                    <HoldingExpansion
                                        symbol={h.symbol}
                                        holding={h}
                                        health={health}
                                        tier={tier}
                                        cacheBust={cacheBust}
                                    />
                                </div>
                            )}
                        </li>
                    );
                })}
            </ul>
        </div>
    );
}
