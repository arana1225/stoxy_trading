"use client";

import Link from "next/link";
import { useAuth } from "@/lib/auth-context";

export function PersonalisedHero() {
    const { session, loading, brokerConnected, brokerStatusLoading } = useAuth();

    if (loading) {
        return (
            <div className="mkt-cta-skeleton" aria-hidden="true">
                <div className="mkt-skeleton mkt-skeleton--w160" />
            </div>
        );
    }

    if (session) {
        const email = session.user?.email ?? "";
        const name = session.user?.user_metadata?.full_name ?? email.split("@")[0] ?? null;

        return (
            <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: "16px" }}>
                {name && (
                    <p className="mkt-greeting">
                        Welcome back, <strong>{name}</strong>.
                    </p>
                )}
                <div className="mkt-ctas">
                    {brokerStatusLoading ? (
                        <Link href="/chat" className="mkt-btn-primary">
                            Ask Stoxy →
                        </Link>
                    ) : brokerConnected ? (
                        <>
                            <Link href="/portfolio" className="mkt-btn-primary">
                                View Portfolio Intelligence →
                            </Link>
                            <Link href="/chat" className="mkt-btn-secondary">
                                Ask Stoxy
                            </Link>
                        </>
                    ) : (
                        <>
                            <Link href="/chat" className="mkt-btn-primary">
                                Ask Stoxy →
                            </Link>
                            <Link href="/connect" className="mkt-btn-secondary">
                                Connect Broker
                            </Link>
                        </>
                    )}
                </div>
            </div>
        );
    }

    return (
        <div className="mkt-ctas">
            <Link href="/signup" className="mkt-btn-primary">
                Try free — no card needed
            </Link>
            <Link href="/signup?next=connect" className="mkt-btn-secondary">
                Connect Broker
            </Link>
        </div>
    );
}
