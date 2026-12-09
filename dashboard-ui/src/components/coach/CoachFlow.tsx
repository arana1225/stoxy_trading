"use client";

import { useEffect, useRef, useState } from "react";

import { CoachStepCard } from "@/components/coach/CoachStepCard";
import { ReasonCapture } from "@/components/coach/ReasonCapture";
import { SellTaxHint } from "@/components/coach/SellTaxHint";
import { respondToCoach } from "@/lib/api";
import type { CoachMessage, SellContext } from "@/lib/types";

type Props = {
    sessionId: string;
    firstResponse: string;
    symbol?: string;
    sellContext?: SellContext | null;
};

export function CoachFlow({ sessionId, firstResponse, symbol, sellContext }: Props) {
    const [messages, setMessages] = useState<CoachMessage[]>([
        { role: "assistant", content: firstResponse },
    ]);
    const [sending, setSending] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [complete, setComplete] = useState(false);
    const [journalId, setJournalId] = useState<string | null>(null);
    const bottomRef = useRef<HTMLDivElement>(null);

    useEffect(() => {
        bottomRef.current?.scrollIntoView({ behavior: "smooth" });
    }, [messages, sending]);

    const handleSend = async (userMessage: string, tags: string[]) => {
        if (sending || complete) return;
        setError(null);

        const userMsg: CoachMessage = { role: "user", content: userMessage };
        setMessages((prev) => [...prev, userMsg]);
        setSending(true);

        try {
            const res = await respondToCoach(sessionId, userMessage, tags.length > 0 ? tags : null);
            const assistantMsg: CoachMessage = { role: "assistant", content: res.response };
            setMessages((prev) => [...prev, assistantMsg]);

            if (res.complete) {
                setComplete(true);
                setJournalId(res.journal_id);
            }
        } catch {
            setError("Something went wrong. Please try again.");
            // Remove the optimistic user message on failure
            setMessages((prev) => prev.filter((_, i) => i !== prev.length - 1));
        } finally {
            setSending(false);
        }
    };

    return (
        <div style={{ display: "flex", flexDirection: "column", gap: 24 }}>
            {/* Sell-side context cards */}
            {sellContext && symbol && (
                <SellTaxHint sellContext={sellContext} symbol={symbol} />
            )}

            {/* Conversation */}
            <div className="coach-flow" aria-live="polite" aria-label="Coaching conversation">
                {messages.map((msg, i) => (
                    <CoachStepCard key={i} message={msg} />
                ))}

                {sending && (
                    <div className="coach-typing" aria-label="Coach is responding">
                        <span className="coach-typing__dot" />
                        <span className="coach-typing__dot" />
                        <span className="coach-typing__dot" />
                    </div>
                )}

                <div ref={bottomRef} />
            </div>

            {/* Error */}
            {error && (
                <p
                    role="alert"
                    style={{ color: "var(--critical)", fontSize: "0.88rem", margin: 0 }}
                >
                    {error}
                </p>
            )}

            {/* Complete state */}
            {complete && (
                <div className="coach-complete-banner" role="status">
                    <p className="coach-complete-banner__title">Decision recorded</p>
                    <p className="coach-complete-banner__subtitle">
                        Your reasoning has been noted. You can review this decision later in your
                        journal once the trade matures.
                    </p>
                    {journalId && (
                        <p className="coach-complete-banner__journal-id">
                            Journal ref: {journalId}
                        </p>
                    )}
                </div>
            )}

            {/* Reason capture (hidden when complete) */}
            {!complete && (
                <ReasonCapture
                    onSend={handleSend}
                    loading={sending}
                    complete={complete}
                />
            )}

            {/* Disclaimer */}
            <p className="coach-disclaimer">
                Stoxy surfaces data and observations — not investment advice. Consult a
                SEBI-registered investment advisor before making any financial decisions.
            </p>
        </div>
    );
}
