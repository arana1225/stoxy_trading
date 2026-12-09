"use client";

import { WeightDonut, type DonutSlice } from "./WeightDonut";
import type { PortfolioHealthResponse } from "@/lib/types";

// Single-stock concentration: holdings by portfolio weight (top N + "more"). You SEE
// whether a few names dominate; the "top 5 = X%" flag lives in the caption.

const TOP_N = 6;
const r1 = (n: number) => Math.round(n * 10) / 10;

export function ConcentrationDonut({ health }: { health: PortfolioHealthResponse }) {
    const positions = (health.positions_detail ?? [])
        .filter((p) => p.weight_pct != null && p.weight_pct > 0)
        .sort((a, b) => b.weight_pct - a.weight_pct);
    if (positions.length === 0) return null;

    const top = positions.slice(0, TOP_N);
    const restWeight = positions.slice(TOP_N).reduce((a, p) => a + p.weight_pct, 0);
    const restCount = positions.length - top.length;

    const slices: DonutSlice[] = [
        ...top.map((p) => ({ name: p.symbol, value: r1(p.weight_pct) })),
        ...(restWeight > 0 ? [{ name: `+${restCount} more`, value: r1(restWeight), muted: true }] : []),
    ];

    const top5 = positions.slice(0, 5).reduce((a, p) => a + p.weight_pct, 0);
    const largest = positions[0];

    return (
        <WeightDonut
            title="Single-stock concentration"
            slices={slices}
            ariaLabel={`Holdings by portfolio weight. Top 5 hold ${top5.toFixed(0)} percent; largest is ${largest.symbol} at ${largest.weight_pct.toFixed(1)} percent.`}
            caption={
                <>
                    Top 5 hold <strong>{top5.toFixed(0)}%</strong> of your book · largest is{" "}
                    <strong>{largest.symbol}</strong> at {largest.weight_pct.toFixed(1)}%.
                </>
            }
        />
    );
}
