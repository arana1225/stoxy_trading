"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth-context";
import { DailyReauthBanner } from "@/components/connect/DailyReauthBanner";

export default function AuthedLayout({ children }: { children: React.ReactNode }) {
    const { session, loading } = useAuth();
    const router = useRouter();

    useEffect(() => {
        if (!loading && !session) {
            router.replace("/login");
        }
    }, [loading, session, router]);

    if (loading) {
        return (
            <div className="auth-loading">
                <div className="auth-loading__spinner" aria-label="Checking session…" />
            </div>
        );
    }

    if (!session) {
        // redirect in progress — render nothing to avoid flash
        return null;
    }

    return (
        <>
            <DailyReauthBanner />
            {children}
        </>
    );
}
