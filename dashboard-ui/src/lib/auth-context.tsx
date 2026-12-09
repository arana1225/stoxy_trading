"use client";

import {
    createContext,
    useCallback,
    useContext,
    useEffect,
    useState,
} from "react";
import type { Session, User } from "@supabase/supabase-js";
import { getSupabaseClient } from "@/lib/supabase";
import { fetchBrokerAccounts } from "@/lib/api";

export type UserTier = "free" | "pro" | "pro+";

interface AuthContextValue {
    session: Session | null;
    user: User | null;
    loading: boolean;
    /** Raw tier from JWT claim — use for analytics only. */
    tier: UserTier;
    /** Effective tier for UI gating — upgraded to "pro+" when NEXT_PUBLIC_BETA_OPEN=true. */
    effectiveTier: UserTier;
    /** True when the user has at least one active broker connection. */
    brokerConnected: boolean;
    /** True while the initial broker-status check is in flight. */
    brokerStatusLoading: boolean;
    /** Re-check broker connection status (call after connect/disconnect). */
    refreshBrokerStatus: () => Promise<void>;
    signOut: () => Promise<void>;
}

const BETA_OPEN = process.env.NEXT_PUBLIC_BETA_OPEN === "true";

function extractTier(session: Session | null): UserTier {
    if (!session) return "free";
    const meta = (session.user?.app_metadata ?? {}) as Record<string, unknown>;
    const t = meta["tier"];
    if (t === "pro+" || t === "pro") return t as UserTier;
    return "free";
}

function resolveEffectiveTier(rawTier: UserTier): UserTier {
    return BETA_OPEN ? "pro+" : rawTier;
}

const AuthContext = createContext<AuthContextValue>({
    session: null,
    user: null,
    loading: true,
    tier: "free",
    effectiveTier: BETA_OPEN ? "pro+" : "free",
    brokerConnected: false,
    brokerStatusLoading: true,
    refreshBrokerStatus: async () => {},
    signOut: async () => {},
});

export function AuthProvider({ children }: { children: React.ReactNode }) {
    const [session, setSession] = useState<Session | null>(null);
    const [loading, setLoading] = useState(true);
    const [brokerConnected, setBrokerConnected] = useState(false);
    const [brokerStatusLoading, setBrokerStatusLoading] = useState(true);

    const refreshBrokerStatus = useCallback(async () => {
        setBrokerStatusLoading(true);
        try {
            const accounts = await fetchBrokerAccounts();
            setBrokerConnected(accounts.some((a) => a.status === "active"));
        } catch {
            setBrokerConnected(false);
        } finally {
            setBrokerStatusLoading(false);
        }
    }, []);

    useEffect(() => {
        const client = getSupabaseClient();
        client.auth.getSession().then(({ data }) => {
            setSession(data.session);
            setLoading(false);
        });

        const { data: { subscription } } = client.auth.onAuthStateChange(
            (_event, newSession) => setSession(newSession)
        );

        return () => subscription.unsubscribe();
    }, []);

    // Re-check broker connection whenever auth state resolves/changes.
    useEffect(() => {
        if (loading) return;
        if (!session) {
            setBrokerConnected(false);
            setBrokerStatusLoading(false);
            return;
        }
        refreshBrokerStatus();
    }, [loading, session, refreshBrokerStatus]);

    const signOut = useCallback(async () => {
        await getSupabaseClient().auth.signOut();
        setBrokerConnected(false);
    }, []);

    const rawTier = extractTier(session);

    return (
        <AuthContext.Provider
            value={{
                session,
                user: session?.user ?? null,
                loading,
                tier: rawTier,
                effectiveTier: resolveEffectiveTier(rawTier),
                brokerConnected,
                brokerStatusLoading,
                refreshBrokerStatus,
                signOut,
            }}
        >
            {children}
        </AuthContext.Provider>
    );
}

export function useAuth() {
    return useContext(AuthContext);
}
