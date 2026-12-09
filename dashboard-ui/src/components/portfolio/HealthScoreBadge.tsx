"use client";

import { useState } from "react";
import type { DnaHealth } from "@/lib/types";

type Props = { health: DnaHealth };

// V5 — tiny inline sparkline of recent health scores (no chart lib).
function SparkLine({ points }: { points: number[] }) {
    if (points.length < 2) return null;
    const w = 46, h = 16, pad = 2;
    const min = Math.min(...points);
    const max = Math.max(...points);
    const range = max - min || 1;
    const step = (w - pad * 2) / (points.length - 1);
    const d = points
        .map((p, i) => `${(pad + i * step).toFixed(1)},${(pad + (h - pad * 2) * (1 - (p - min) / range)).toFixed(1)}`)
        .join(" ");
    return (
        <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} aria-hidden="true" style={{ display: "block" }}>
            <polyline points={d} fill="none" stroke="var(--muted)" strokeWidth="1.5" strokeLinejoin="round" strokeLinecap="round" />
        </svg>
    );
}

export function HealthScoreBadge({ health }: Props) {
    const [open, setOpen] = useState(false);

    return (
        <div className="hsb-wrap">
            <button
                type="button"
                className="hsb-trigger"
                aria-expanded={open}
                aria-controls="hsb-breakdown"
                onClick={() => setOpen((v) => !v)}
            >
                <span className="hsb-score" aria-label={`Portfolio Health score: ${health.score} out of 100`}>
                    {health.score}
                </span>
                <span className="hsb-label">Portfolio Health</span>
                {health.trend && health.trend.spark.length >= 2 && (
                    <span className="hsb-trend">
                        <SparkLine points={health.trend.spark} />
                        {health.trend.delta_7d != null && (
                            <span
                                className="hsb-delta"
                                style={{ color: health.trend.delta_7d >= 0 ? "var(--good)" : "var(--critical)" }}
                                aria-label={`${health.trend.delta_7d >= 0 ? "up" : "down"} ${Math.abs(health.trend.delta_7d)} since last week`}
                            >
                                {health.trend.delta_7d > 0 ? "▲" : health.trend.delta_7d < 0 ? "▼" : "–"}
                                {Math.abs(health.trend.delta_7d)}
                            </span>
                        )}
                    </span>
                )}
                <span className="hsb-chevron" aria-hidden="true">
                    {open ? "▲" : "▼"}
                </span>
            </button>

            {open && (
                <div id="hsb-breakdown" role="region" aria-label="Health score breakdown" className="hsb-panel">
                    <ul className="hsb-list" role="list">
                        {health.components.map((c) => (
                            <li key={c.key} className="hsb-row">
                                <span className="hsb-row__key">{c.key}</span>
                                <span className="hsb-row__reason">{c.reason}</span>
                                <span className="hsb-row__score" aria-label={`${c.score !== null ? c.score : "not scored"} out of ${c.max}`}>
                                    {c.score !== null ? `${c.score}/${c.max}` : "—"}
                                </span>
                            </li>
                        ))}
                    </ul>
                    <p className="hsb-footer">
                        Based on{" "}
                        <strong style={{ fontVariantNumeric: "tabular-nums" }}>
                            {health.coverage_pct}%
                        </strong>{" "}
                        coverage
                    </p>
                </div>
            )}

            <style>{`
                .hsb-wrap {
                    position: relative;
                    display: inline-block;
                }
                .hsb-trigger {
                    display: inline-flex;
                    align-items: center;
                    gap: 10px;
                    padding: 8px 14px 8px 10px;
                    border-radius: 12px;
                    border: 1px solid var(--panel-border);
                    background: var(--bg-strong);
                    cursor: pointer;
                    font-family: var(--font-body), sans-serif;
                    color: var(--text);
                    min-height: 44px;
                    transition: background 120ms ease;
                }
                .hsb-trigger:hover { background: rgba(102, 71, 42, 0.12); }
                .hsb-trigger:focus-visible {
                    outline: 2px solid var(--text);
                    outline-offset: 2px;
                }
                .hsb-score {
                    font-size: 1.6rem;
                    font-weight: 700;
                    font-variant-numeric: tabular-nums;
                    line-height: 1;
                    color: var(--text);
                    /* Deliberately neutral — not green/red; health is an indicator, not a verdict */
                }
                .hsb-label {
                    font-size: 0.75rem;
                    font-weight: 600;
                    color: var(--muted);
                    text-transform: uppercase;
                    letter-spacing: 0.06em;
                    line-height: 1.2;
                    max-width: 72px;
                }
                .hsb-trend {
                    display: inline-flex;
                    align-items: center;
                    gap: 5px;
                    margin-left: 2px;
                }
                .hsb-delta {
                    font-size: 0.72rem;
                    font-weight: 700;
                    font-variant-numeric: tabular-nums;
                    line-height: 1;
                }
                .hsb-chevron {
                    font-size: 0.6rem;
                    color: var(--muted);
                    margin-left: 2px;
                }
                .hsb-panel {
                    position: absolute;
                    top: calc(100% + 8px);
                    left: 0;
                    z-index: 40;
                    min-width: 280px;
                    background: var(--panel);
                    border: 1px solid var(--panel-border);
                    border-radius: 14px;
                    padding: 14px 16px;
                    box-shadow: 0 12px 32px rgba(83, 52, 28, 0.14);
                    backdrop-filter: blur(14px);
                }
                .hsb-list {
                    margin: 0 0 10px;
                    padding: 0;
                    list-style: none;
                    display: flex;
                    flex-direction: column;
                    gap: 8px;
                }
                .hsb-row {
                    display: grid;
                    grid-template-columns: 1fr auto;
                    grid-template-rows: auto auto;
                    row-gap: 1px;
                    column-gap: 12px;
                }
                .hsb-row__key {
                    font-size: 0.78rem;
                    font-weight: 600;
                    color: var(--text);
                    text-transform: capitalize;
                    grid-column: 1;
                    grid-row: 1;
                }
                .hsb-row__reason {
                    font-size: 0.74rem;
                    color: var(--muted);
                    grid-column: 1;
                    grid-row: 2;
                    line-height: 1.4;
                }
                .hsb-row__score {
                    font-size: 0.82rem;
                    font-weight: 700;
                    font-variant-numeric: tabular-nums;
                    color: var(--text);
                    grid-column: 2;
                    grid-row: 1 / 3;
                    align-self: center;
                    white-space: nowrap;
                }
                .hsb-footer {
                    margin: 0;
                    font-size: 0.73rem;
                    color: var(--muted);
                    border-top: 1px solid var(--panel-border);
                    padding-top: 8px;
                }
            `}</style>
        </div>
    );
}
