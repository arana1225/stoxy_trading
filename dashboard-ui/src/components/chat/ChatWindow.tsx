"use client";

import { useEffect, useRef, useState } from "react";

import { ChatComposer } from "@/components/chat/ChatComposer";
import { ChatMessage } from "@/components/chat/ChatMessage";
import ThinkingIndicator from "@/components/chat/ThinkingIndicator";
import { sendChat, fetchChatSession } from "@/lib/api";
import type { ChatSessionMessage, ToolCallSummary, StockSnapshot, KeyMetrics, ComparisonPanel, SignalEntry, CoverageLevel } from "@/lib/types";

type InFlightMessage = ChatSessionMessage & {
    toolCalls?: ToolCallSummary[];
    stockSnapshot?: StockSnapshot | null;
    keyMetrics?: KeyMetrics | null;
    comparisonPanel?: ComparisonPanel | null;
    strategySignals?: SignalEntry[] | null;
    coverageLevel?: CoverageLevel | null;
};

type Props = {
    tier?: string;
    initialSessionId?: string | null;
    initialQuery?: string;
    onSessionCreated?: (sessionId: string) => void;
};

const DISCLAIMER = (
    <p
        style={{
            fontSize: "0.72rem",
            color: "var(--muted)",
            textAlign: "center",
            margin: "8px 0 0",
            padding: "0 16px",
            lineHeight: 1.5,
        }}
    >
        Stoxy surfaces data and observations — not investment advice. Consult a SEBI-registered
        investment advisor before making any financial decisions.
    </p>
);

const STARTERS = [
    "How concentrated is my portfolio in any single sector?",
    "Which stocks in my watchlist are in a high-volatility regime right now?",
    "What does my trade history suggest about my holding patterns?",
    "Show me the strategy signals for HDFCBANK.",
];

export function ChatWindow({ tier = "free", initialSessionId = null, initialQuery, onSessionCreated }: Props) {
    const [sessionId, setSessionId] = useState<string | null>(initialSessionId);
    const [messages, setMessages] = useState<InFlightMessage[]>([]);
    const [sending, setSending] = useState(false);
    const [pendingQuery, setPendingQuery] = useState("");
    const [error, setError] = useState<string | null>(null);
    const [tierBlocked, setTierBlocked] = useState(false);
    const [historyLoading, setHistoryLoading] = useState<boolean>(initialSessionId != null);
    const bottomRef = useRef<HTMLDivElement>(null);
    const sentInitial = useRef(false);
    // The session this window mounted with. History loads ONCE at mount; when a fresh
    // chat later acquires an id mid-conversation we must NOT reload (the live messages
    // already reflect it). The page remounts this component when the user switches
    // conversations, so a mount-time load stays correct.
    const mountSessionId = useRef(initialSessionId);

    useEffect(() => {
        bottomRef.current?.scrollIntoView({ behavior: "smooth" });
    }, [messages, sending]);

    // Load the mounted conversation's saved messages from history (mount only).
    useEffect(() => {
        const sid = mountSessionId.current;
        if (!sid) return;
        let cancelled = false;
        setHistoryLoading(true);
        fetchChatSession(sid)
            .then((detail) => {
                if (!cancelled) {
                    setMessages(detail.messages.map((m) => ({ role: m.role, content: m.content })));
                }
            })
            .catch(() => {})
            .finally(() => {
                if (!cancelled) setHistoryLoading(false);
            });
        return () => {
            cancelled = true;
        };
    // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    // Auto-send the ?q= query from the URL once on mount (only for a fresh chat, never
    // when re-opening a saved conversation).
    useEffect(() => {
        if (initialQuery && !sentInitial.current && !mountSessionId.current) {
            sentInitial.current = true;
            handleSend(initialQuery);
        }
    // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [initialQuery]);

    const handleSend = async (text: string) => {
        if (sending) return;
        setError(null);

        const userMsg: InFlightMessage = { role: "user", content: text };
        setMessages((prev) => [...prev, userMsg]);
        setPendingQuery(text);
        setSending(true);

        try {
            const res = await sendChat(text, sessionId, tier);

            if (res.tier_required) {
                setTierBlocked(true);
                setMessages((prev) => prev.slice(0, -1)); // remove optimistic message
                return;
            }

            if (res.session_id && !sessionId) {
                setSessionId(res.session_id);
                onSessionCreated?.(res.session_id);
            }

            const assistantMsg: InFlightMessage = {
                role: "assistant",
                content: res.reply,
                toolCalls: res.tool_calls_summary,
                stockSnapshot: res.stock_snapshot ?? null,
                keyMetrics: res.key_metrics ?? null,
                comparisonPanel: res.comparison_panel ?? null,
                strategySignals: res.strategy_signals ?? null,
                coverageLevel: res.coverage_level ?? null,
            };
            setMessages((prev) => [...prev, assistantMsg]);
        } catch (err) {
            setError(err instanceof Error ? err.message : "Failed to send message.");
            setMessages((prev) => prev.slice(0, -1)); // remove optimistic message
        } finally {
            setSending(false);
        }
    };

    // ------------------------------------------------------------------
    // Tier gate
    // ------------------------------------------------------------------
    if (tierBlocked) {
        return (
            <div
                className="panel"
                style={{ textAlign: "center", padding: "48px 32px", maxWidth: "480px", margin: "0 auto" }}
            >
                <p className="eyebrow">Pro Feature</p>
                <h2 style={{ margin: "8px 0 12px" }}>Free trial used</h2>
                <p style={{ color: "var(--muted)", marginBottom: "24px" }}>
                    You&apos;ve used all 3 free-trial conversations. Upgrade to Pro to chat with Stoxy
                    about your portfolio and trading patterns.
                </p>
                <a
                    href="/pricing"
                    style={{
                        display: "inline-block",
                        padding: "12px 28px",
                        borderRadius: "999px",
                        background: "var(--text)",
                        color: "var(--bg)",
                        fontWeight: 700,
                        fontSize: "0.9rem",
                    }}
                >
                    See pricing →
                </a>
            </div>
        );
    }

    // ------------------------------------------------------------------
    // Empty state — show conversation starters
    // ------------------------------------------------------------------
    const showStarters = messages.length === 0 && !sending && !historyLoading;

    return (
        <div
            style={{
                display: "flex",
                flexDirection: "column",
                height: "100%",
                minHeight: "480px",
                maxHeight: "calc(100vh - 200px)",
                borderRadius: "20px",
                border: "1px solid var(--panel-border)",
                background: "rgba(255, 250, 244, 0.6)",
                overflow: "hidden",
            }}
        >
            {/* Message list */}
            <div
                style={{
                    flex: 1,
                    overflowY: "auto",
                    padding: "24px 20px 8px",
                    display: "flex",
                    flexDirection: "column",
                }}
            >
                {historyLoading && (
                    <p style={{ margin: "auto", color: "var(--muted)", fontSize: "0.85rem" }}>
                        Loading conversation…
                    </p>
                )}
                {showStarters && (
                    <div
                        style={{
                            margin: "auto 0",
                            display: "flex",
                            flexDirection: "column",
                            alignItems: "center",
                            gap: "12px",
                            paddingBottom: "16px",
                        }}
                    >
                        <p className="eyebrow" style={{ textAlign: "center" }}>Ask Stoxy</p>
                        <p
                            style={{
                                color: "var(--muted)",
                                textAlign: "center",
                                fontSize: "0.88rem",
                                maxWidth: "400px",
                                margin: "0 0 8px",
                            }}
                        >
                            Grounded in your holdings, trade history, and market data. Socratic, not prescriptive.
                        </p>
                        <div
                            style={{
                                display: "flex",
                                flexWrap: "wrap",
                                gap: "8px",
                                justifyContent: "center",
                                maxWidth: "560px",
                            }}
                        >
                            {STARTERS.map((s) => (
                                <button
                                    key={s}
                                    onClick={() => handleSend(s)}
                                    style={{
                                        padding: "8px 14px",
                                        borderRadius: "999px",
                                        border: "1px solid var(--panel-border)",
                                        background: "rgba(255,255,255,0.7)",
                                        fontSize: "0.82rem",
                                        color: "var(--text)",
                                        cursor: "pointer",
                                        textAlign: "left",
                                        transition: "background 0.15s",
                                    }}
                                    onMouseEnter={(e) =>
                                        (e.currentTarget.style.background = "rgba(255,255,255,0.95)")
                                    }
                                    onMouseLeave={(e) =>
                                        (e.currentTarget.style.background = "rgba(255,255,255,0.7)")
                                    }
                                >
                                    {s}
                                </button>
                            ))}
                        </div>
                    </div>
                )}

                {messages.map((msg, i) => (
                    <ChatMessage
                        key={i}
                        message={{ role: msg.role, content: msg.content }}
                        toolCalls={msg.toolCalls}
                        stockSnapshot={msg.stockSnapshot}
                        keyMetrics={msg.keyMetrics}
                        comparisonPanel={msg.comparisonPanel}
                        strategySignals={msg.strategySignals}
                        coverageLevel={msg.coverageLevel}
                    />
                ))}

                {sending && (
                    <div
                        style={{
                            alignSelf: "flex-start",
                            padding: "12px 16px",
                            borderRadius: "18px 18px 18px 4px",
                            background: "rgba(255, 250, 244, 0.95)",
                            border: "1px solid var(--panel-border)",
                            fontSize: "0.9rem",
                            color: "var(--muted)",
                        }}
                    >
                        <ThinkingIndicator query={pendingQuery} />
                    </div>
                )}

                {error && (
                    <div
                        className="error-banner"
                        style={{ padding: "10px 14px", borderRadius: "12px", fontSize: "0.85rem" }}
                    >
                        {error}
                    </div>
                )}

                <div ref={bottomRef} />
            </div>

            {/* Composer */}
            <ChatComposer onSend={handleSend} disabled={sending} />

            {/* Disclaimer */}
            {DISCLAIMER}
        </div>
    );
}
