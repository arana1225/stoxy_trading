"use client";

import { useState, useEffect, useCallback } from "react";
import {
    LineChart,
    Line,
    XAxis,
    YAxis,
    Tooltip,
    ResponsiveContainer,
    Legend,
} from "recharts";
import { fetchPerformance } from "@/lib/api";
import type { PerformanceResponse } from "@/lib/types";

const TIMEFRAMES = [
    { key: "week", label: "1W" },
    { key: "month", label: "1M" },
    { key: "quarter", label: "3M" },
    { key: "year", label: "1Y" },
] as const;

type Timeframe = (typeof TIMEFRAMES)[number]["key"];

function fmt(v: number) {
    return `${v.toFixed(1)}`;
}

function AlphaChip({ pct }: { pct: number }) {
    const sign = pct >= 0 ? "+" : "";
    return (
        <span
            className="text-xs font-mono px-1.5 py-0.5 rounded bg-muted text-foreground tabular-nums"
            aria-label={`Alpha ${sign}${pct.toFixed(2)}%`}
        >
            {sign}{pct.toFixed(2)}% vs NIFTY
        </span>
    );
}

export function PerformanceChart() {
    const [timeframe, setTimeframe] = useState<Timeframe>("month");
    const [data, setData] = useState<PerformanceResponse | null>(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);

    const load = useCallback(async (tf: Timeframe) => {
        setLoading(true);
        setError(null);
        try {
            const res = await fetchPerformance(tf);
            setData(res);
        } catch {
            setError("Could not load performance data.");
        } finally {
            setLoading(false);
        }
    }, []);

    useEffect(() => {
        load(timeframe);
    }, [timeframe, load]);

    const hasData = data && !data.insufficient_history && data.series.length > 0;

    return (
        <section aria-labelledby="perf-chart-heading" className="perf-chart-section">
            <div className="perf-chart-header">
                <h2 id="perf-chart-heading" className="perf-chart-title">
                    Performance vs NIFTY
                </h2>
                <div className="perf-timeframe-toggle" role="group" aria-label="Timeframe">
                    {TIMEFRAMES.map(({ key, label }) => (
                        <button
                            key={key}
                            onClick={() => setTimeframe(key)}
                            aria-pressed={timeframe === key}
                            className={`perf-timeframe-btn${timeframe === key ? " active" : ""}`}
                        >
                            {label}
                        </button>
                    ))}
                </div>
            </div>

            {loading && (
                <div className="perf-skeleton" aria-busy="true" aria-label="Loading performance chart" />
            )}

            {!loading && error && (
                <p className="perf-error" role="alert">{error}</p>
            )}

            {!loading && !error && !hasData && (
                <div className="perf-empty">
                    <p>Import more tradebook history to see performance over this window.</p>
                </div>
            )}

            {!loading && !error && hasData && (
                <>
                    <div className="perf-summary" aria-label="Performance summary">
                        <span className="perf-stat" title="Your portfolio return (rebased)">
                            Portfolio <strong className="tabular-nums">{fmt(data.portfolio_return_pct ?? 0)}%</strong>
                        </span>
                        <span className="perf-stat-sep" aria-hidden="true">·</span>
                        <span className="perf-stat" title="NIFTY return over the same period">
                            NIFTY <strong className="tabular-nums">{fmt(data.nifty_return_pct ?? 0)}%</strong>
                        </span>
                        <span className="perf-stat-sep" aria-hidden="true">·</span>
                        <AlphaChip pct={data.alpha_pct ?? 0} />
                    </div>

                    <ResponsiveContainer width="100%" height={200}>
                        <LineChart data={data.series} margin={{ top: 4, right: 4, bottom: 0, left: -16 }}>
                            <XAxis
                                dataKey="date"
                                tick={{ fontSize: 11 }}
                                tickFormatter={(v: string) => v.slice(5)}
                                minTickGap={40}
                            />
                            <YAxis
                                tick={{ fontSize: 11 }}
                                tickFormatter={(v: number) => `${v.toFixed(0)}`}
                                domain={["auto", "auto"]}
                            />
                            <Tooltip
                                formatter={(v: number, name: string) => [
                                    `${v.toFixed(2)} (rebased 100)`,
                                    name === "portfolio" ? "Portfolio" : "NIFTY 50",
                                ]}
                                labelFormatter={(l: string) => `Date: ${l}`}
                            />
                            <Legend
                                formatter={(v) => (v === "portfolio" ? "Portfolio" : "NIFTY 50")}
                            />
                            <Line
                                type="monotone"
                                dataKey="portfolio"
                                stroke="var(--foreground)"
                                dot={false}
                                strokeWidth={1.5}
                            />
                            <Line
                                type="monotone"
                                dataKey="nifty"
                                stroke="var(--muted-foreground)"
                                dot={false}
                                strokeWidth={1.5}
                                strokeDasharray="4 2"
                            />
                        </LineChart>
                    </ResponsiveContainer>

                    <p className="perf-disclaimer">{data.disclaimer}</p>
                </>
            )}
        </section>
    );
}
