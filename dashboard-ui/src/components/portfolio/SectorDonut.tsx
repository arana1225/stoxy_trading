"use client";

import { WeightDonut, type DonutSlice } from "./WeightDonut";
import type { PortfolioHealthResponse } from "@/lib/types";

// Sector mix: holdings weighted by sector, as a donut. Out-of-NSE-500 holdings arrive as
// sector "Unknown" — surfaced as a muted "Not yet covered" slice (never a data failure),
// matching the rest of the UI.

const r1 = (n: number) => Math.round(n * 10) / 10;

export function SectorDonut({ health }: { health: PortfolioHealthResponse }) {
    const raw = (health.sector_exposure ?? []).filter((s) => s.weight_pct > 0);
    if (raw.length === 0) return null;

    const slices: DonutSlice[] = raw
        .map((s) => ({
            name: s.sector === "Unknown" ? "Not yet covered" : s.sector,
            value: r1(s.weight_pct),
            muted: s.sector === "Unknown",
        }))
        // Covered sectors first (largest → smallest); the "Not yet covered" slice sits last.
        .sort((a, b) => (a.muted ? 1 : 0) - (b.muted ? 1 : 0) || b.value - a.value);

    const topCovered = raw
        .filter((s) => s.sector !== "Unknown")
        .sort((a, b) => b.weight_pct - a.weight_pct)[0];

    return (
        <WeightDonut
            title="Sector mix"
            slices={slices}
            ariaLabel={`Holdings by sector.${topCovered ? ` Largest sector is ${topCovered.sector} at ${topCovered.weight_pct.toFixed(1)} percent.` : ""}`}
            caption={
                topCovered ? (
                    <>
                        Largest sector: <strong>{topCovered.sector}</strong> at{" "}
                        {topCovered.weight_pct.toFixed(1)}% of your book.
                    </>
                ) : undefined
            }
        />
    );
}
