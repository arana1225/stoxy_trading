"use client";

import { useCallback, useEffect, useState } from "react";

import { ImpactScorecard } from "@/components/journal/ImpactScorecard";
import { JournalList } from "@/components/journal/JournalList";
import { ThesisRevisitModal } from "@/components/journal/ThesisRevisitModal";
import { DisclaimerFooter } from "@/components/shared/DisclaimerFooter";
import { fetchJournalEntries, fetchJournalScorecard } from "@/lib/api";
import type { JournalEntry, JournalListResponse, JournalScorecard } from "@/lib/types";

const SCORECARD_MIN_DECISIONS = 10;

const PAGE_SIZE = 20;

export default function JournalPage() {
    const [scorecard, setScorecard] = useState<JournalScorecard | null>(null);
    const [list, setList] = useState<JournalListResponse | null>(null);
    const [offset, setOffset] = useState(0);
    const [loadingList, setLoadingList] = useState(false);
    const [loadingScorecard, setLoadingScorecard] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [revisitEntry, setRevisitEntry] = useState<JournalEntry | null>(null);

    // Load scorecard once
    useEffect(() => {
        setLoadingScorecard(true);
        fetchJournalScorecard()
            .then(setScorecard)
            .catch(() => setError("Failed to load scorecard."))
            .finally(() => setLoadingScorecard(false));
    }, []);

    // Load journal list whenever offset changes
    const loadList = useCallback((newOffset: number) => {
        setLoadingList(true);
        setError(null);
        fetchJournalEntries({ limit: PAGE_SIZE, offset: newOffset })
            .then(setList)
            .catch(() => setError("Failed to load journal entries."))
            .finally(() => setLoadingList(false));
    }, []);

    useEffect(() => {
        loadList(offset);
    }, [offset, loadList]);

    const handlePageChange = (newOffset: number) => {
        setOffset(newOffset);
        window.scrollTo({ top: 0, behavior: "smooth" });
    };

    return (
        <main className="page-shell">
            {/* Hero */}
            <div className="hero">
                <p className="eyebrow">Decision Journal</p>
                <h1>Your investment decisions, examined.</h1>
                <p
                    className="hero-copy"
                    style={{ maxWidth: 600, marginTop: 10, lineHeight: 1.6 }}
                >
                    Every trade you make and every decision you examine with the Coach is
                    recorded here. Once trades mature, the scorecard shows how examined
                    decisions compared to impulse trades — in returns and in rupees.
                </p>
            </div>

            {/* Impact Scorecard */}
            <div className="panel" style={{ maxWidth: 780 }}>
                <div className="panel-header">
                    <div>
                        <h2 style={{ margin: 0 }}>Impact Scorecard</h2>
                        <p
                            className="panel-subtitle"
                            style={{ margin: "6px 0 0", fontSize: "0.88rem" }}
                        >
                            Examined decisions vs impulse trades — your personal A/B test.
                        </p>
                    </div>
                </div>

                {loadingScorecard ? (
                    <p style={{ color: "var(--muted)", fontSize: "0.85rem" }}>
                        Loading scorecard…
                    </p>
                ) : scorecard ? (
                    (() => {
                        const totalDecisions = scorecard.examined.count + scorecard.impulse.count;
                        if (totalDecisions < SCORECARD_MIN_DECISIONS) {
                            return (
                                <div className="cold-start">
                                    <p className="cold-start__title">Scorecard unlocks at {SCORECARD_MIN_DECISIONS} decisions</p>
                                    <p className="cold-start__body">
                                        You have {totalDecisions} decision{totalDecisions !== 1 ? "s" : ""} so far.
                                        Use the Decision Coach before a trade — each session adds to your examined group.
                                        Trades captured via Zerodha auto-fill the impulse group.
                                    </p>
                                    <a href="/coach" className="cold-start__cta">
                                        Open Coach →
                                    </a>
                                </div>
                            );
                        }
                        return <ImpactScorecard scorecard={scorecard} />;
                    })()
                ) : null}
            </div>

            {/* Journal list */}
            <div className="panel" style={{ maxWidth: 780, marginTop: 24 }}>
                <div className="panel-header">
                    <div>
                        <h2 style={{ margin: 0 }}>Decisions</h2>
                        <p
                            className="panel-subtitle"
                            style={{ margin: "6px 0 0", fontSize: "0.88rem" }}
                        >
                            Tap any entry to revisit your thesis.
                        </p>
                    </div>
                </div>

                {error && (
                    <p
                        role="alert"
                        style={{
                            color: "var(--critical)",
                            fontSize: "0.88rem",
                            marginBottom: 16,
                        }}
                    >
                        {error}
                    </p>
                )}

                {loadingList ? (
                    <p style={{ color: "var(--muted)", fontSize: "0.85rem" }}>
                        Loading decisions…
                    </p>
                ) : list ? (
                    <JournalList
                        entries={list.entries}
                        count={list.count}
                        limit={PAGE_SIZE}
                        offset={offset}
                        onEntryClick={setRevisitEntry}
                        onPageChange={handlePageChange}
                    />
                ) : null}
            </div>

            {/* Disclaimer */}
            <DisclaimerFooter suffix="The scorecard compares examined decisions to impulse trades — past outcomes do not predict future returns." />

            {/* Thesis Revisit Modal */}
            {revisitEntry && (
                <ThesisRevisitModal
                    entry={revisitEntry}
                    onClose={() => setRevisitEntry(null)}
                />
            )}
        </main>
    );
}
