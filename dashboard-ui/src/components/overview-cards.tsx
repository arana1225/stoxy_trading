import { formatMetric, formatPercent, formatSignedPercent } from "@/lib/format";
import type { OverviewResponse } from "@/lib/types";

import { StatusBadge } from "@/components/status-badge";

type OverviewCardsProps = {
    overview: OverviewResponse;
};

export function OverviewCards({ overview }: OverviewCardsProps) {
    const { summary } = overview;

    const cards = [
        { label: "Accuracy", value: formatPercent(summary.accuracy) },
        { label: "Avg return", value: formatSignedPercent(summary.avg_return) },
        { label: "Avg error", value: formatSignedPercent(summary.avg_error) },
        { label: "Avg confidence", value: formatPercent((summary.avg_confidence ?? 0) / 100) },
    ];

    return (
        <div className="overview-layout">
            <div className="card-grid">
                {cards.map((card) => (
                    <article key={card.label} className="metric-card">
                        <p>{card.label}</p>
                        <strong>{card.value}</strong>
                        <span>{summary.sample_size || 0} evaluated predictions</span>
                    </article>
                ))}
            </div>

            <article className="signal-card">
                <div>
                    <p className="eyebrow">System signal</p>
                    <h3>Can users trust current outputs?</h3>
                </div>
                <StatusBadge signal={summary.signal} />
                <p>{summary.recommended_action || "WAIT_FOR_DATA"}</p>
            </article>
        </div>
    );
}