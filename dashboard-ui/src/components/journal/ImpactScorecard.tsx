"use client";

import type { JournalScorecard } from "@/lib/types";

type Props = {
    scorecard: JournalScorecard;
};

function fmt(pct: number | null): string {
    if (pct === null) return "—";
    const sign = pct >= 0 ? "+" : "";
    return `${sign}${pct.toFixed(1)}%`;
}

function fmtPnl(pnl: number | null): string {
    if (pnl === null) return "";
    const sign = pnl >= 0 ? "+" : "";
    return `₹${sign}${Math.round(pnl).toLocaleString("en-IN")}`;
}

function pctClass(pct: number | null): string {
    if (pct === null) return "scorecard-group__pct--null";
    return pct >= 0 ? "scorecard-group__pct--positive" : "scorecard-group__pct--negative";
}

export function ImpactScorecard({ scorecard }: Props) {
    const { examined, impulse, delta, note } = scorecard;

    return (
        <div>
            <div className="scorecard" role="region" aria-label="Examined vs impulse scorecard">
                {/* Examined group */}
                <div className="scorecard-group">
                    <p className="scorecard-group__label">Examined</p>
                    <p className={`scorecard-group__pct ${pctClass(examined.avg_pct)}`}>
                        {fmt(examined.avg_pct)}
                    </p>
                    <p className="scorecard-group__meta">
                        {examined.evaluated_count > 0
                            ? `avg return · ${examined.evaluated_count} of ${examined.count} evaluated`
                            : `${examined.count} decision${examined.count !== 1 ? "s" : ""} · pending outcomes`}
                        {examined.total_pnl !== null && (
                            <> · {fmtPnl(examined.total_pnl)}</>
                        )}
                    </p>
                </div>

                {/* Impulse group */}
                <div className="scorecard-group">
                    <p className="scorecard-group__label">Impulse</p>
                    <p className={`scorecard-group__pct ${pctClass(impulse.avg_pct)}`}>
                        {fmt(impulse.avg_pct)}
                    </p>
                    <p className="scorecard-group__meta">
                        {impulse.evaluated_count > 0
                            ? `avg return · ${impulse.evaluated_count} of ${impulse.count} evaluated`
                            : `${impulse.count} trade${impulse.count !== 1 ? "s" : ""} · pending outcomes`}
                        {impulse.total_pnl !== null && (
                            <> · {fmtPnl(impulse.total_pnl)}</>
                        )}
                    </p>
                </div>

                {/* Delta */}
                {(examined.evaluated_count > 0 || impulse.evaluated_count > 0) && (
                    <div className="scorecard-delta" aria-label="Examined vs impulse delta">
                        <p className="scorecard-delta__label">
                            Examined vs impulse — average return difference
                        </p>
                        <span
                            className={`scorecard-delta__value ${pctClass(delta.avg_pct)}`}
                        >
                            {delta.avg_pct !== null
                                ? `${delta.avg_pct >= 0 ? "+" : ""}${delta.avg_pct.toFixed(1)}%`
                                : "—"}
                        </span>
                    </div>
                )}
            </div>

            <p className="scorecard-note">{note}</p>
        </div>
    );
}
