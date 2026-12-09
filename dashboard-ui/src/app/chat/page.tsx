"use client";

import { Suspense, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";

import { ChatWindow } from "@/components/chat/ChatWindow";
import { ChatHistorySidebar } from "@/components/chat/ChatHistorySidebar";
import { deleteChatSession, fetchChatSessions, renameChatSession } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { getSupabaseClient } from "@/lib/supabase";
import type { ChatSessionSummary } from "@/lib/types";

function ChatPageInner() {
    const { tier, effectiveTier } = useAuth();
    const router = useRouter();
    const searchParams = useSearchParams();
    const initialQuery = searchParams.get("q") ?? undefined;

    const [userId, setUserId] = useState<string | null>(null);
    const [sessions, setSessions] = useState<ChatSessionSummary[]>([]);
    const [loadingSessions, setLoadingSessions] = useState(false);

    // The active session lives in the URL (?session=…) so a reload keeps you in the same
    // conversation (like Claude/Gemini). `conversationKey` controls remounting: it changes
    // only on an explicit switch / new chat — NOT when a fresh chat first acquires an id
    // mid-conversation (which would otherwise reload from the DB and drop the live panels).
    const [activeSessionId, setActiveSessionId] = useState<string | null>(
        () => searchParams.get("session"),
    );
    const [conversationKey, setConversationKey] = useState<string>(
        () => searchParams.get("session") ?? "new",
    );

    useEffect(() => {
        getSupabaseClient()
            .auth.getSession()
            .then(({ data }) => setUserId(data.session?.user?.id ?? null));
    }, []);

    const refreshSessions = useCallback(() => {
        setLoadingSessions(true);
        fetchChatSessions()
            .then(setSessions)
            .catch(() => {})
            .finally(() => setLoadingSessions(false));
    }, []);

    useEffect(() => {
        if (userId) refreshSessions();
    }, [userId, refreshSessions]);

    const openConversation = useCallback(
        (id: string) => {
            setActiveSessionId(id);
            setConversationKey(id); // changes the key → ChatWindow remounts & loads this session
            router.replace(`/chat?session=${id}`);
        },
        [router],
    );

    const newConversation = useCallback(() => {
        setActiveSessionId(null);
        setConversationKey(`new-${Date.now()}`); // fresh key → blank ChatWindow
        router.replace("/chat");
    }, [router]);

    const onSessionCreated = useCallback(
        (id: string) => {
            // A fresh chat just persisted — sync the URL (so a reload restores it) and
            // refresh the sidebar, but keep conversationKey so the LIVE window is not
            // remounted (no flash, keeps its rich panels).
            setActiveSessionId(id);
            router.replace(`/chat?session=${id}`);
            refreshSessions();
        },
        [router, refreshSessions],
    );

    // Rename: optimistic title update, revert + rethrow on failure so the sidebar
    // can surface the error and stay in edit mode.
    const handleRename = useCallback(
        async (id: string, title: string) => {
            const prev = sessions;
            setSessions((cur) => cur.map((s) => (s.session_id === id ? { ...s, title } : s)));
            try {
                await renameChatSession(id, title);
            } catch (e) {
                setSessions(prev);
                throw e;
            }
        },
        [sessions],
    );

    // Delete: optimistic removal, revert + rethrow on failure. If the deleted
    // conversation is the one on screen, drop back to a fresh chat.
    const handleDelete = useCallback(
        async (id: string) => {
            const prev = sessions;
            setSessions((cur) => cur.filter((s) => s.session_id !== id));
            try {
                await deleteChatSession(id);
                if (activeSessionId === id) newConversation();
            } catch (e) {
                setSessions(prev);
                throw e;
            }
        },
        [sessions, activeSessionId, newConversation],
    );

    if (!userId) {
        return (
            <main className="page-shell">
                <div className="panel empty-state" style={{ padding: "48px", textAlign: "center" }}>
                    Sign in to use Ask Stoxy.
                </div>
            </main>
        );
    }

    return (
        <main className="page-shell">
            {/* Back to home */}
            <nav className="chat-app-bar" aria-label="App navigation">
                <Link href="/" className="chat-app-bar__home" aria-label="Back to Stoxy home">
                    <svg width="14" height="14" viewBox="0 0 14 14" fill="none" aria-hidden="true">
                        <path d="M9 11L5 7l4-4" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" />
                    </svg>
                    STOXY
                </Link>
                {tier && tier !== "free" && (
                    <span className="chat-app-bar__tier" aria-label={`Current plan: ${tier}`}>
                        {tier.toUpperCase()}
                    </span>
                )}
            </nav>

            <div className="hero">
                <p className="eyebrow">Ask Stoxy</p>
                <h1>Your AI decision-support assistant.</h1>
                <p className="hero-copy">
                    Ask about your portfolio, a specific stock, or your own trading patterns.
                    Stoxy uses your holdings, trade history, and market data — and never tells you what to buy or sell.
                </p>
            </div>

            <div className="chat-layout">
                <ChatHistorySidebar
                    sessions={sessions}
                    activeSessionId={activeSessionId}
                    loading={loadingSessions}
                    onNew={newConversation}
                    onOpen={openConversation}
                    onRename={handleRename}
                    onDelete={handleDelete}
                />

                <ChatWindow
                    key={conversationKey}
                    tier={effectiveTier}
                    initialSessionId={activeSessionId}
                    initialQuery={initialQuery}
                    onSessionCreated={onSessionCreated}
                />
            </div>

            <style>{`
                .chat-layout { display: grid; grid-template-columns: 240px 1fr; gap: 20px; align-items: flex-start; }
                @media (max-width: 768px) {
                    .chat-layout { grid-template-columns: 1fr; }
                }
            `}</style>
        </main>
    );
}

export default function ChatPage() {
    return (
        <Suspense fallback={
            <main className="page-shell">
                <div className="panel empty-state" style={{ padding: "48px", textAlign: "center" }}>
                    Loading…
                </div>
            </main>
        }>
            <ChatPageInner />
        </Suspense>
    );
}
