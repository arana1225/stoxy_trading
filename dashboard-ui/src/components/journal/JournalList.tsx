"use client";

import { JournalEntryCard } from "@/components/journal/JournalEntry";
import type { JournalEntry } from "@/lib/types";

type Props = {
    entries: JournalEntry[];
    count: number;
    limit: number;
    offset: number;
    onEntryClick: (entry: JournalEntry) => void;
    onPageChange: (offset: number) => void;
};

export function JournalList({
    entries,
    count,
    limit,
    offset,
    onEntryClick,
    onPageChange,
}: Props) {
    if (entries.length === 0) {
        return (
            <div className="journal-empty">
                <p className="journal-empty__title">No decisions recorded yet</p>
                <p className="journal-empty__body">
                    Use the Decision Coach before your next trade to start building your
                    decision record. Trades executed via Kite are captured automatically.
                </p>
            </div>
        );
    }

    const page = Math.floor(offset / limit) + 1;
    const totalPages = Math.ceil(count / limit);
    const hasPrev = offset > 0;
    const hasNext = offset + limit < count;

    return (
        <div>
            <div className="journal-list" role="list" aria-label="Decision journal entries">
                {entries.map((entry) => (
                    <div key={entry.id} role="listitem">
                        <JournalEntryCard entry={entry} onClick={() => onEntryClick(entry)} />
                    </div>
                ))}
            </div>

            {totalPages > 1 && (
                <div className="journal-pagination" role="navigation" aria-label="Journal pagination">
                    <button
                        type="button"
                        className="journal-pagination__btn"
                        onClick={() => onPageChange(Math.max(0, offset - limit))}
                        disabled={!hasPrev}
                        aria-label="Previous page"
                    >
                        Prev
                    </button>
                    <span className="journal-pagination__info">
                        {page} / {totalPages}
                    </span>
                    <button
                        type="button"
                        className="journal-pagination__btn"
                        onClick={() => onPageChange(offset + limit)}
                        disabled={!hasNext}
                        aria-label="Next page"
                    >
                        Next
                    </button>
                </div>
            )}
        </div>
    );
}
