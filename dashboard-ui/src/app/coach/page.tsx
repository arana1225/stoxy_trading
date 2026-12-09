"use client";

import { useState } from "react";

import { CoachFlow } from "@/components/coach/CoachFlow";
import { DecisionIntentForm } from "@/components/coach/DecisionIntentForm";
import { startCoachSession } from "@/lib/api";
import type { CoachDecisionType, SellContext } from "@/lib/types";

type SessionState = {
    sessionId: string;
    firstResponse: string;
    symbol: string;
    decisionType: CoachDecisionType;
    sellContext?: SellContext | null;
};

export default function CoachPage() {
    const [session, setSession] = useState<SessionState | null>(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const handleStart = async (
        decisionType: CoachDecisionType,
        symbol: string,
        quantity: number | null,
    ) => {
        setError(null);
        setLoading(true);
        try {
            const res = await startCoachSession(decisionType, symbol, quantity);
            setSession({
                sessionId: res.session_id,
                firstResponse: res.first_response,
                symbol,
                decisionType,
                sellContext: res.sell_context ?? null,
            });
        } catch {
            setError("Failed to start a coaching session. Please try again.");
        } finally {
            setLoading(false);
        }
    };

    return (
        <main className="page-shell">
            {/* Hero */}
            <div className="hero">
                <p className="eyebrow">Decision Coach</p>
                <h1>Examine your decision before you act.</h1>
                <p className="hero-copy" style={{ maxWidth: 600, marginTop: 10, lineHeight: 1.6 }}>
                    The coach surfaces entry context, risk-calibrated sizing, and your historical
                    behavioural patterns — then asks one question at a time to draw out your
                    reasoning. It never tells you what to do.
                </p>
            </div>

            {/* Main content */}
            {!session ? (
                <div className="panel" style={{ maxWidth: 640 }}>
                    <div className="panel-header">
                        <div>
                            <h2 style={{ margin: 0 }}>Start a session</h2>
                            <p
                                className="panel-subtitle"
                                style={{ margin: "6px 0 0", fontSize: "0.88rem" }}
                            >
                                Tell the coach what you&apos;re considering — it will gather the
                                context and walk you through it.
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

                    <DecisionIntentForm onStart={handleStart} loading={loading} />
                </div>
            ) : (
                <div className="panel" style={{ maxWidth: 780 }}>
                    <div className="panel-header">
                        <div>
                            <h2 style={{ margin: 0 }}>Coaching session</h2>
                            <p
                                className="panel-subtitle"
                                style={{ margin: "6px 0 0", fontSize: "0.84rem", fontFamily: "monospace" }}
                            >
                                {session.sessionId}
                            </p>
                        </div>

                        {/* Reset button */}
                        <button
                            type="button"
                            onClick={() => {
                                setSession(null);
                                setError(null);
                            }}
                            style={{
                                background: "none",
                                border: "1px solid var(--panel-border)",
                                borderRadius: 10,
                                padding: "6px 14px",
                                cursor: "pointer",
                                fontSize: "0.82rem",
                                color: "var(--muted)",
                                fontFamily: "inherit",
                                minHeight: 44,
                                minWidth: 44,
                            }}
                            aria-label="Start a new coaching session"
                        >
                            New session
                        </button>
                    </div>

                    <CoachFlow
                        sessionId={session.sessionId}
                        firstResponse={session.firstResponse}
                        symbol={session.symbol}
                        sellContext={session.sellContext}
                    />
                </div>
            )}
        </main>
    );
}
