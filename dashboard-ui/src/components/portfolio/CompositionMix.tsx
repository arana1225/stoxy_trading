"use client";

import type { PortfolioHealthResponse, MixBucket } from "@/lib/types";

// Neutral, restrained composition bars — the "what is my portfolio made of" fingerprint.
// No green/red verdicts; every group states its data coverage. Out-of-NSE-500 holdings are
// surfaced as "not yet covered — expanding", never lumped into an "Unknown" data slice.

type Group = {
    title: string;
    buckets: MixBucket[];
    coveragePct: number | null; // null = full coverage (no caveat)
    isCap?: boolean;            // only the Market-cap group suffixes "-cap"
};

const SEG_TONE = ["#3f4a58", "#5b6875", "#7c8896", "#9aa6b3", "#b9c2cc", "#d6dce2"];

function fmtLabel(label: string, isCap: boolean): string {
    // Cap tiers → "Large-cap" / "Mid-cap"; everything else (quality mid/high/low,
    // valuation, sectors) just title-cases — so Quality "mid" is "Mid", not "Mid-cap" (BUG 3).
    if (isCap && (label === "large" || label === "mid" || label === "small")) {
        return `${label[0].toUpperCase()}${label.slice(1)}-cap`;
    }
    return label.charAt(0).toUpperCase() + label.slice(1);
}

// GAP 4: every bar is "% of the covered subset" (each sums to ~100), so all four use one
// denominator; the "N% classified" caveat states how much of the book that subset is.
function toCoveredShare(buckets: MixBucket[]): MixBucket[] {
    const sum = buckets.reduce((a, b) => a + b.weight_pct, 0);
    if (sum <= 0) return buckets;
    return buckets.map((b) => ({ ...b, weight_pct: (b.weight_pct / sum) * 100 }));
}

function MixRow({ group }: { group: Group }) {
    const isCap = group.isCap ?? false;
    const segs = group.buckets.filter((b) => b.weight_pct > 0);
    return (
        <div className="cmix-row">
            <div className="cmix-head">
                <span className="cmix-title">{group.title}</span>
                {group.coveragePct != null && group.coveragePct < 100 && (
                    <span className="cmix-coverage">{group.coveragePct.toFixed(0)}% classified</span>
                )}
            </div>
            <div className="cmix-bar" role="img" aria-label={`${group.title}: ${segs.map((s) => `${fmtLabel(s.label, isCap)} ${s.weight_pct.toFixed(0)}%`).join(", ")}`}>
                {segs.map((s, i) => (
                    <span
                        key={s.label}
                        className="cmix-seg"
                        style={{ width: `${s.weight_pct}%`, background: SEG_TONE[i % SEG_TONE.length] }}
                        title={`${fmtLabel(s.label, isCap)} ${s.weight_pct.toFixed(1)}%`}
                    />
                ))}
            </div>
            <ul className="cmix-legend">
                {segs.map((s, i) => (
                    <li key={s.label}>
                        <span className="cmix-dot" style={{ background: SEG_TONE[i % SEG_TONE.length] }} aria-hidden />
                        {fmtLabel(s.label, isCap)} <span className="tabular-nums">{s.weight_pct.toFixed(0)}%</span>
                    </li>
                ))}
            </ul>
        </div>
    );
}

export function CompositionMix({
    health,
    showSector = true,
}: {
    health: PortfolioHealthResponse;
    showSector?: boolean;
}) {
    const m = health.portfolio_metrics;
    const cov = health.coverage;

    // Sector / Market-cap arrive as % of total (with an Unknown slice). Drop the uncovered
    // slice and renormalize to % of covered so all four bars share one denominator (GAP 4).
    const sectorCovered = health.sector_exposure.filter((s) => s.sector !== "Unknown");
    const capCovered = health.market_cap_exposure.filter((mc) => mc.tier !== "unknown");
    const capCoveredPct = capCovered.reduce((a, mc) => a + mc.weight_pct, 0); // % of total that's cap-classified

    const groups: Group[] = [
        // Sector is shown as a donut (SectorDonut) on the Portfolio page, so it's gated
        // out of the bars there to avoid duplication; kept by default elsewhere.
        ...(showSector
            ? [{
                title: "Sector",
                buckets: toCoveredShare(sectorCovered.map((s) => ({ label: s.sector, weight_pct: s.weight_pct }))),
                coveragePct: cov?.covered_weight_pct ?? null,
            }]
            : []),
        {
            title: "Market cap",
            buckets: toCoveredShare(capCovered.map((mc) => ({ label: mc.tier, weight_pct: mc.weight_pct }))),
            coveragePct: capCoveredPct > 0 ? capCoveredPct : null, // GAP 4: cap had no caveat despite 68% unknown
            isCap: true,
        },
    ];
    if (m.quality_mix) groups.push({ title: "Quality (ROE)", buckets: m.quality_mix.buckets, coveragePct: m.quality_mix.coverage_pct });
    if (m.valuation_mix) groups.push({ title: "Valuation (P/E)", buckets: m.valuation_mix.buckets, coveragePct: m.valuation_mix.coverage_pct });

    const outCount = cov?.out_of_universe_symbols.length ?? 0;
    const total = m.n_positions;

    return (
        <div className="cmix">
            {outCount > 0 && cov && (
                <p className="cmix-scope" role="note">
                    Analysing <strong>{cov.in_universe_n} of {total}</strong> holdings
                    ({cov.covered_weight_pct.toFixed(0)}% of value). The other {outCount} sit outside
                    Stoxy&apos;s current NSE-500 coverage — they gain full signals, scenarios and
                    quality/valuation as they enter it. Their price and P&amp;L are still tracked below.
                </p>
            )}
            {groups.map((g) => (g.buckets.length > 0 ? <MixRow key={g.title} group={g} /> : null))}

            <style>{`
                .cmix { display: flex; flex-direction: column; gap: 16px; }
                .cmix-scope {
                    margin: 0 0 2px; padding: 9px 13px; border-radius: 9px;
                    background: var(--bg-strong); border: 1px solid var(--panel-border);
                    font-size: 0.78rem; line-height: 1.5; color: var(--muted);
                }
                .cmix-scope strong { color: var(--text); font-variant-numeric: tabular-nums; }
                .cmix-head { display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 6px; }
                .cmix-title { font-size: 0.8rem; font-weight: 600; color: var(--text); }
                .cmix-coverage { font-size: 0.7rem; color: var(--muted); }
                .cmix-bar { display: flex; height: 12px; border-radius: 6px; overflow: hidden; background: var(--bg-strong); }
                .cmix-seg { height: 100%; }
                .cmix-seg + .cmix-seg { border-left: 1px solid var(--panel-bg, #fff); }
                .cmix-legend {
                    display: flex; flex-wrap: wrap; gap: 4px 14px; margin: 7px 0 0; padding: 0;
                    list-style: none; font-size: 0.74rem; color: var(--muted);
                }
                .cmix-legend li { display: inline-flex; align-items: center; gap: 5px; }
                .cmix-legend .tabular-nums { color: var(--text); }
                .cmix-dot { width: 8px; height: 8px; border-radius: 2px; display: inline-block; }
            `}</style>
        </div>
    );
}
