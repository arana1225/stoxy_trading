"use client";

import type { ReactNode } from "react";
import { PieChart, Pie, Cell, ResponsiveContainer, Tooltip } from "recharts";

// Restrained donut primitive for portfolio composition (sector mix, single-stock
// concentration, …). Muted tones only — no green/red verdicts. Every slice is labelled
// in the legend (text, not colour-only) and the chart carries a text aria-label.

export type DonutSlice = { name: string; value: number; muted?: boolean };

const TONE = ["#3f4a58", "#5b6875", "#7c8896", "#9aa6b3", "#b9c2cc", "#cdd4da"];
const MUTED_TONE = "#e2e6ea";

export function WeightDonut({
    title,
    slices,
    caption,
    ariaLabel,
}: {
    title: string;
    slices: DonutSlice[];
    caption?: ReactNode;
    ariaLabel: string;
}) {
    if (slices.length === 0) return null;
    const fill = (i: number, muted?: boolean) => (muted ? MUTED_TONE : TONE[i % TONE.length]);

    return (
        <div className="wdonut">
            <p className="wdonut__title">{title}</p>
            <div className="wdonut__body">
                <div className="wdonut__chart" role="img" aria-label={ariaLabel}>
                    <ResponsiveContainer width="100%" height={168}>
                        <PieChart>
                            <Pie
                                data={slices}
                                dataKey="value"
                                nameKey="name"
                                innerRadius={44}
                                outerRadius={76}
                                paddingAngle={1}
                                stroke="var(--panel-bg, #fff)"
                                strokeWidth={1}
                                isAnimationActive={false}
                            >
                                {slices.map((s, i) => (
                                    <Cell key={s.name} fill={fill(i, s.muted)} />
                                ))}
                            </Pie>
                            <Tooltip
                                formatter={(v: number | string) => [`${v}%`, ""]}
                                separator=""
                                contentStyle={{
                                    background: "var(--panel-bg)",
                                    border: "1px solid var(--panel-border)",
                                    borderRadius: 8,
                                    fontSize: "0.78rem",
                                }}
                            />
                        </PieChart>
                    </ResponsiveContainer>
                </div>
                <ul className="wdonut__legend">
                    {slices.map((s, i) => (
                        <li key={s.name}>
                            <span className="wdonut__dot" style={{ background: fill(i, s.muted) }} aria-hidden />
                            <span className="wdonut__legend-name">{s.name}</span>
                            <span className="wdonut__legend-pct tabular-nums">{s.value.toFixed(1)}%</span>
                        </li>
                    ))}
                </ul>
            </div>
            {caption && <p className="wdonut__caption">{caption}</p>}

            <style>{`
                .wdonut { display: flex; flex-direction: column; gap: 6px; }
                .wdonut__title { font-size: 0.8rem; font-weight: 600; color: var(--text); margin: 0 0 4px; }
                .wdonut__body { display: flex; align-items: center; gap: 16px; flex-wrap: wrap; }
                .wdonut__chart { flex: 1 1 200px; min-width: 180px; }
                .wdonut__legend {
                    flex: 1 1 180px; min-width: 160px; list-style: none; margin: 0; padding: 0;
                    display: flex; flex-direction: column; gap: 5px; font-size: 0.76rem; color: var(--muted);
                }
                .wdonut__legend li { display: flex; align-items: center; gap: 7px; }
                .wdonut__dot { width: 9px; height: 9px; border-radius: 2px; flex-shrink: 0; }
                .wdonut__legend-name { color: var(--text); }
                .wdonut__legend-pct { margin-left: auto; color: var(--muted); }
                .wdonut__caption { margin: 6px 0 0; font-size: 0.78rem; color: var(--muted); line-height: 1.5; }
                .wdonut__caption strong { color: var(--text); font-variant-numeric: tabular-nums; }
            `}</style>
        </div>
    );
}
