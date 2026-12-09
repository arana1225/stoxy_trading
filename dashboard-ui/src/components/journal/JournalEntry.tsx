"use client";

import type { JournalEntry } from "@/lib/types";

type Props = {
    entry: JournalEntry;
    onClick: () => void;
};

function formatDate(iso: string): string {
    return iso.slice(0, 10);
}

export function JournalEntryCard({ entry, onClick }: Props) {
    const outcomePct = entry.outcome_pct;
    const tags = Array.isArray(entry.reason_tags) ? entry.reason_tags : [];

    const outcomeClass =
        outcomePct === null
            ? "journal-outcome-pct--pending"
            : outcomePct >= 0
              ? "journal-outcome-pct--positive"
              : "journal-outcome-pct--negative";

    const outcomeText =
        outcomePct === null
            ? "Pending"
            : `${outcomePct >= 0 ? "+" : ""}${outcomePct.toFixed(1)}%`;

    return (
        <button
            type="button"
            className="journal-entry-card"
            onClick={onClick}
            aria-label={`${entry.decision_type} ${entry.symbol} on ${formatDate(entry.created_at)}`}
        >
            {/* Left: badge + examined chip */}
            <div className="journal-entry-card__badge">
                <span className={`journal-badge journal-badge--${entry.decision_type}`}>
                    {entry.decision_type}
                </span>
                {entry.examined_with_stoxy
                    ? <span className="journal-examined-chip">Examined</span>
                    : <span className="journal-impulse-chip">Impulse</span>}
            </div>

            {/* Center: symbol, reason, tags */}
            <div className="journal-entry-card__body">
                <p className="journal-entry-card__symbol">
                    {entry.symbol}
                    {entry.quantity !== null && (
                        <span style={{ fontWeight: 400, color: "var(--muted)", marginLeft: 6, fontSize: "0.82rem" }}>
                            × {entry.quantity}
                        </span>
                    )}
                </p>

                {entry.stated_reason && (
                    <p className="journal-entry-card__reason">{entry.stated_reason}</p>
                )}

                {tags.length > 0 && (
                    <div className="journal-entry-card__tags">
                        {tags.slice(0, 3).map((tag) => (
                            <span key={tag} className="journal-tag-chip">{tag}</span>
                        ))}
                        {tags.length > 3 && (
                            <span className="journal-tag-chip">+{tags.length - 3}</span>
                        )}
                    </div>
                )}
            </div>

            {/* Right: outcome + date */}
            <div className="journal-entry-card__outcome">
                <span className={`journal-outcome-pct ${outcomeClass}`}>{outcomeText}</span>
                <p className="journal-entry-card__date">{formatDate(entry.created_at)}</p>
            </div>
        </button>
    );
}
