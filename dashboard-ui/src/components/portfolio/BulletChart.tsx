"use client";

type Range = {
    p10: number;
    p25: number;
    p50: number;
    p75: number;
    p90: number;
};

type Props = {
    label: string;
    score: number | null;       // 0-10 — used to position the marker
    value: number | null;       // raw value e.g. 22.8 (P/E) or 0.038 (return)
    unit: "pct" | "ratio" | "score";
    range: Range | null;        // universe / own-history quartiles in raw units
    narrative: string | null;
    inverted?: boolean;         // valuation: lower raw value = higher score
};

function fmtValue(value: number | null, unit: Props["unit"]): string {
    if (value == null) return "—";
    // "pct" = an already-computed percentage (e.g. ROE 11.7 → "11.70%"), consistent
    // with BoxAndTick. The backend emits all pct anchors (ROE, momentum) in percent
    // units, so do NOT multiply here — doing so rendered ROE as "1170%" (bug B2).
    if (unit === "pct") return `${value.toFixed(2)}%`;
    if (unit === "ratio") return value.toFixed(2);
    return value.toFixed(1);
}

export function BulletChart({ label, score, value, unit, range, narrative, inverted }: Props) {
    if (score == null) {
        return (
            <div className="bullet-chart bullet-chart--empty">
                <div className="bullet-chart__head">
                    <span className="bullet-chart__label">{label}</span>
                    <span className="bullet-chart__value">—</span>
                </div>
                <p className="bullet-chart__narrative">{narrative ?? "Not available for this symbol."}</p>
            </div>
        );
    }

    // Marker x% on a 0-100 track maps from score 0..10
    const markerPct = (score / 10) * 100;
    // p25/p50/p75 markers are converted from raw to "rank pct" within the range.
    // For simplicity (and because the score is already the percentile of the value within
    // the range), we render fixed ticks at 25 / 50 / 75 to indicate the universe quartiles.
    return (
        <div className="bullet-chart">
            <div className="bullet-chart__head">
                <span className="bullet-chart__label">{label}</span>
                <span className="bullet-chart__value tabular-nums">
                    {fmtValue(value, unit)}
                    <span className="bullet-chart__score">{score}/10</span>
                </span>
            </div>
            <div className="bullet-chart__track" role="img" aria-label={`${label} score ${score} out of 10`}>
                <div className="bullet-chart__band bullet-chart__band--low" style={{ left: "0%", width: "25%" }} />
                <div className="bullet-chart__band bullet-chart__band--mid" style={{ left: "25%", width: "50%" }} />
                <div className="bullet-chart__band bullet-chart__band--high" style={{ left: "75%", width: "25%" }} />
                <div className="bullet-chart__tick" style={{ left: "25%" }} aria-hidden />
                <div className="bullet-chart__tick bullet-chart__tick--median" style={{ left: "50%" }} aria-hidden />
                <div className="bullet-chart__tick" style={{ left: "75%" }} aria-hidden />
                <div className="bullet-chart__marker" style={{ left: `${markerPct}%` }} aria-hidden />
            </div>
            <div className="bullet-chart__scale" aria-hidden>
                <span>{inverted ? "expensive" : "low"}</span>
                <span>median</span>
                <span>{inverted ? "cheap" : "high"}</span>
            </div>
            {narrative && <p className="bullet-chart__narrative">{narrative}</p>}
            {range && (
                <p className="bullet-chart__range" aria-label="Universe quartile range">
                    Universe range: {fmtValue(range.p25, unit)} – {fmtValue(range.p75, unit)} · median {fmtValue(range.p50, unit)}
                </p>
            )}
        </div>
    );
}
