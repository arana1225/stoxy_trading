"use client";

import Link from "next/link";
import type { DnaBlock } from "@/lib/types";
import type { XirrData } from "./XirrVsBenchmark";
import { HealthScoreBadge } from "./HealthScoreBadge";
import { ThreeThingsList } from "./ThreeThingsList";

type Props = {
    dna: DnaBlock;
    hasTradeHistory: boolean;
    dayPnl: number | null;    // Σ(day_change × qty) — portfolio day P&L in ₹
    totalPnl: number | null;  // Σ(pnl) — total unrealised P&L in ₹
    xirr: XirrData | null;    // /portfolio/xirr — Axis-B (trade-history) gated
};

function fmtSignedInr(v: number): string {
    const sign = v >= 0 ? "+" : "−";
    const a = Math.abs(v);
    if (a >= 10_000_000) return `${sign}₹${(a / 10_000_000).toFixed(2)} Cr`;
    if (a >= 100_000) return `${sign}₹${(a / 100_000).toFixed(2)} L`;
    return `${sign}₹${a.toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;
}

function fmtPct(v: number | null): string {
    if (v === null || v === undefined) return "—";
    return `${v >= 0 ? "+" : "−"}${Math.abs(v).toFixed(2)}%`;
}

function pnlColor(v: number): string {
    // App-standard muted semantic tokens (same as HoldingsTable / tax lots) — never pure
    // red/green, and always paired with the signed number as the primary signal.
    return v >= 0 ? "var(--good)" : "var(--critical)";
}

function Stat({ label, value, color }: { label: string; value: string; color?: string }) {
    return (
        <span className="dna-stat">
            <span className="dna-stat__label">{label}</span>
            <span className="dna-stat__val tabular-nums" style={color ? { color } : undefined}>{value}</span>
        </span>
    );
}

export function DnaHero({ dna, hasTradeHistory, dayPnl, totalPnl, xirr }: Props) {
    const xirrPct = xirr?.user_xirr_pct ?? null;
    const showXirr = hasTradeHistory && xirr != null && xirrPct != null;

    return (
        <div className="dna-hero">
            {/* DNA one-liner — the lead sentence, slightly larger, full --text color */}
            <p className="dna-one-line">{dna.one_line}</p>

            {/* One-glance stats: total P&L · day P&L · XIRR vs NIFTY (Layer 0, spec §106) */}
            <div className="dna-stats">
                {totalPnl != null && (
                    <Stat label="Total P&L" value={fmtSignedInr(totalPnl)} color={pnlColor(totalPnl)} />
                )}
                {dayPnl != null && (
                    <Stat label="Day P&L" value={fmtSignedInr(dayPnl)} color={pnlColor(dayPnl)} />
                )}
                {showXirr ? (
                    <span className="dna-stat dna-stat--xirr">
                        <span className="dna-stat__label">XIRR</span>
                        <span className="dna-stat__val tabular-nums" style={{ color: pnlColor(xirrPct!) }}>
                            {fmtPct(xirrPct)}
                        </span>
                        <span className="dna-stat__vs">
                            vs {xirr!.benchmark_name} {fmtPct(xirr!.benchmark_xirr_pct)}
                        </span>
                    </span>
                ) : !hasTradeHistory ? (
                    // Axis-B import CTA — deliberately muted, not a fake ₹0 or urgency nudge.
                    <Link href="/connect" className="dna-import-cta" aria-label="Import trades to see XIRR vs NIFTY 50">
                        Import trades to see XIRR vs NIFTY →
                    </Link>
                ) : null}
            </div>

            {/* Health score + its single highest-impact lever (V6) */}
            <div className="dna-meta-row">
                <HealthScoreBadge health={dna.health} />
            </div>
            {dna.health.biggest_lever?.text && (
                <p className="dna-lever">
                    <span className="dna-lever__tag">Biggest lever</span>
                    {dna.health.biggest_lever.text}
                </p>
            )}

            {/* Three things worth a look */}
            <ThreeThingsList items={dna.three_things} />

            <style>{`
                .dna-hero {
                    margin-top: 14px;
                    padding: 18px 20px 16px;
                    border-radius: 16px;
                    border: 1px solid var(--panel-border);
                    background: var(--panel);
                    backdrop-filter: blur(14px);
                    max-width: 860px;
                }
                .dna-one-line {
                    margin: 0 0 14px;
                    font-size: 1.0rem;
                    font-weight: 500;
                    color: var(--text);
                    line-height: 1.55;
                    max-width: 680px;
                }
                .dna-stats {
                    display: flex;
                    align-items: baseline;
                    gap: 22px;
                    flex-wrap: wrap;
                    margin: 0 0 16px;
                    padding-bottom: 14px;
                    border-bottom: 1px solid var(--panel-border);
                }
                .dna-stat {
                    display: inline-flex;
                    align-items: baseline;
                    gap: 7px;
                }
                .dna-stat__label {
                    font-size: 0.72rem;
                    font-weight: 600;
                    letter-spacing: 0.03em;
                    text-transform: uppercase;
                    color: var(--muted);
                }
                .dna-stat__val {
                    font-size: 0.95rem;
                    font-weight: 600;
                    color: var(--text);
                }
                .dna-stat__vs {
                    font-size: 0.78rem;
                    color: var(--muted);
                }
                .dna-meta-row {
                    display: flex;
                    align-items: center;
                    gap: 16px;
                    flex-wrap: wrap;
                }
                .dna-lever {
                    margin: 12px 0 0;
                    font-size: 0.86rem;
                    line-height: 1.55;
                    color: var(--muted);
                    max-width: 680px;
                }
                .dna-lever__tag {
                    display: inline-block;
                    margin-right: 8px;
                    font-size: 0.68rem;
                    font-weight: 700;
                    letter-spacing: 0.05em;
                    text-transform: uppercase;
                    color: var(--text);
                }
                .dna-import-cta {
                    font-size: 0.8rem;
                    font-weight: 500;
                    color: var(--muted);
                    text-decoration: underline;
                    text-decoration-color: var(--panel-border);
                    text-underline-offset: 2px;
                    transition: color 120ms ease, text-decoration-color 120ms ease;
                    padding: 4px 0;
                }
                .dna-import-cta:hover {
                    color: var(--text);
                    text-decoration-color: var(--muted);
                }
                .dna-import-cta:focus-visible {
                    outline: 2px solid var(--text);
                    outline-offset: 3px;
                    border-radius: 2px;
                }

                @media (prefers-reduced-motion: reduce) {
                    .dna-import-cta,
                    .dna-import-cta:hover {
                        transition: none;
                    }
                }
            `}</style>
        </div>
    );
}
