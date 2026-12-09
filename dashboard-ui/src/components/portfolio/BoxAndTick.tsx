"use client";

type Props = {
    label: string;                 // "P/E", "ROE", etc.
    value: number | null;          // this stock's current value
    median: number | null;         // universe median for anchoring
    rangeMin?: number | null;      // universe p10
    rangeMax?: number | null;      // universe p90
    rangeP25?: number | null;
    rangeP75?: number | null;
    unit?: "ratio" | "pct";
};

function fmt(v: number | null | undefined, unit: Props["unit"]): string {
    if (v == null) return "—";
    if (unit === "pct") return `${v.toFixed(2)}%`;
    return v.toFixed(2);
}

export function BoxAndTick({
    label,
    value,
    median,
    rangeMin,
    rangeMax,
    rangeP25,
    rangeP75,
    unit = "ratio",
}: Props) {
    if (value == null || median == null) {
        return (
            <div className="box-tick box-tick--empty">
                <div className="box-tick__head">
                    <span className="box-tick__label">{label}</span>
                    <span className="box-tick__value">{fmt(value, unit)}</span>
                </div>
                <p className="box-tick__hint">No universe context available.</p>
            </div>
        );
    }

    const lo = rangeMin ?? Math.min(value, median) * 0.7;
    const hi = rangeMax ?? Math.max(value, median) * 1.3;
    const span = Math.max(hi - lo, 0.001);

    const pct = (v: number) => Math.max(0, Math.min(100, ((v - lo) / span) * 100));

    const boxLeft = rangeP25 != null ? pct(rangeP25) : pct(lo);
    const boxRight = rangeP75 != null ? pct(rangeP75) : pct(hi);

    const valuePct = pct(value);
    const medianPct = pct(median);

    const versusMedian =
        median > 0 ? `${(((value - median) / median) * 100).toFixed(0)}%` : "—";
    const versusLabel = value > median ? `${versusMedian} above NIFTY median` : `${versusMedian.replace("-", "")} below NIFTY median`;

    return (
        <div className="box-tick" role="img" aria-label={`${label} ${fmt(value, unit)} versus NIFTY median ${fmt(median, unit)}`}>
            <div className="box-tick__head">
                <span className="box-tick__label">{label}</span>
                <span className="box-tick__value tabular-nums">{fmt(value, unit)}</span>
            </div>
            <div className="box-tick__track">
                <div
                    className="box-tick__box"
                    style={{ left: `${boxLeft}%`, width: `${boxRight - boxLeft}%` }}
                    aria-hidden
                />
                <div
                    className="box-tick__median"
                    style={{ left: `${medianPct}%` }}
                    aria-hidden
                    title={`NIFTY median ${fmt(median, unit)}`}
                />
                <div
                    className="box-tick__marker"
                    style={{ left: `${valuePct}%` }}
                    aria-hidden
                    title={`Current ${fmt(value, unit)}`}
                />
            </div>
            <div className="box-tick__legend">
                <span>{versusLabel}</span>
                <span className="box-tick__median-label">NIFTY median {fmt(median, unit)}</span>
            </div>
        </div>
    );
}
