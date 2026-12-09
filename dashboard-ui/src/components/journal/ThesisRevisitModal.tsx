"use client";

import { useEffect, useRef, useState } from "react";

import { CoachStepCard } from "@/components/coach/CoachStepCard";
import { respondToRevisit, startRevisitSession } from "@/lib/api";
import type { CoachMessage, JournalEntry } from "@/lib/types";

type Props = {
    entry: JournalEntry;
    onClose: () => void;
};

export function ThesisRevisitModal({ entry, onClose }: Props) {
    const [messages, setMessages] = useState<CoachMessage[]>([]);
    const [sessionId, setSessionId] = useState<string | null>(null);
    const [text, setText] = useState("");
    const [loading, setLoading] = useState(false);
    const [starting, setStarting] = useState(true);
    const [error, setError] = useState<string | null>(null);
    const bottomRef = useRef<HTMLDivElement>(null);
    const textareaRef = useRef<HTMLTextAreaElement>(null);

    // Start the revisit session on mount
    useEffect(() => {
        let cancelled = false;
        (async () => {
            try {
                const res = await startRevisitSession(entry.id);
                if (cancelled) return;
                setSessionId(res.session_id);
                setMessages([{ role: "assistant", content: res.first_response }]);
            } catch {
                if (!cancelled) setError("Failed to start revisit. Please try again.");
            } finally {
                if (!cancelled) setStarting(false);
            }
        })();
        return () => { cancelled = true; };
    }, [entry.id]);

    // Auto-scroll to bottom
    useEffect(() => {
        bottomRef.current?.scrollIntoView({ behavior: "smooth" });
    }, [messages, loading]);

    // Close on Escape
    useEffect(() => {
        const handler = (e: KeyboardEvent) => {
            if (e.key === "Escape") onClose();
        };
        document.addEventListener("keydown", handler);
        return () => document.removeEventListener("keydown", handler);
    }, [onClose]);

    const handleSend = async () => {
        const msg = text.trim();
        if (!msg || loading || !sessionId) return;
        setError(null);

        const userMsg: CoachMessage = { role: "user", content: msg };
        setMessages((prev) => [...prev, userMsg]);
        setText("");
        setLoading(true);

        try {
            const res = await respondToRevisit(entry.id, sessionId, msg);
            setMessages((prev) => [...prev, { role: "assistant", content: res.response }]);
        } catch {
            setError("Something went wrong. Please try again.");
            setMessages((prev) => prev.slice(0, -1));
        } finally {
            setLoading(false);
            textareaRef.current?.focus();
        }
    };

    const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
        if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            handleSend();
        }
    };

    const symbol = entry.symbol;
    const dateStr = entry.created_at.slice(0, 10);

    return (
        <div
            className="revisit-modal-backdrop"
            role="dialog"
            aria-modal="true"
            aria-label={`Thesis revisit for ${symbol}`}
            onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}
        >
            <div className="revisit-modal">
                {/* Header */}
                <div className="revisit-modal__header">
                    <h2 className="revisit-modal__title">
                        Revisit — {symbol} ({entry.decision_type}, {dateStr})
                    </h2>
                    <button
                        type="button"
                        className="revisit-modal__close"
                        onClick={onClose}
                        aria-label="Close revisit"
                    >
                        ×
                    </button>
                </div>

                {/* Body — conversation */}
                <div className="revisit-modal__body" aria-live="polite">
                    {starting ? (
                        <p style={{ color: "var(--muted)", fontSize: "0.85rem" }}>
                            Loading your decision context…
                        </p>
                    ) : (
                        messages.map((msg, i) => <CoachStepCard key={i} message={msg} />)
                    )}

                    {loading && (
                        <div className="coach-typing" aria-label="Thinking">
                            <span className="coach-typing__dot" />
                            <span className="coach-typing__dot" />
                            <span className="coach-typing__dot" />
                        </div>
                    )}

                    {error && (
                        <p role="alert" style={{ color: "var(--critical)", fontSize: "0.85rem" }}>
                            {error}
                        </p>
                    )}

                    <div ref={bottomRef} />
                </div>

                {/* Footer — input */}
                {!starting && (
                    <div className="revisit-modal__footer">
                        <div className="revisit-input-row">
                            <textarea
                                ref={textareaRef}
                                className="revisit-textarea"
                                placeholder="Share your thoughts… (Enter to send, Shift+Enter for newline)"
                                value={text}
                                onChange={(e) => setText(e.target.value)}
                                onKeyDown={handleKeyDown}
                                disabled={loading}
                                rows={2}
                                aria-label="Your response"
                            />
                            <button
                                type="button"
                                className="revisit-send-btn"
                                onClick={handleSend}
                                disabled={!text.trim() || loading || !sessionId}
                                aria-busy={loading}
                            >
                                {loading ? "…" : "Send"}
                            </button>
                        </div>
                    </div>
                )}
            </div>
        </div>
    );
}
