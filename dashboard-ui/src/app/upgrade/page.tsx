"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useAuth } from "@/lib/auth-context";

const PLAN_DETAILS: Record<string, { name: string; price: string; features: string[] }> = {
    pro: {
        name: "Pro",
        price: "₹299 / month",
        features: [
            "20 watchlist symbols",
            "Strategy library signals",
            "Probabilistic scenarios",
            "Risk decomposition + sizing",
            "Unlimited AI chat",
            "20 alerts / day",
        ],
    },
    "pro-plus": {
        name: "Pro+",
        price: "₹999 / month",
        features: [
            "Unlimited symbols",
            "Calibrated ML predictions",
            "F&O passive info panel",
            "Unlimited AI chat",
            "Unlimited alerts",
            "Priority support",
        ],
    },
};

function UpgradeInner() {
    const { session, loading, effectiveTier: tier } = useAuth();
    const router = useRouter();
    const searchParams = useSearchParams();
    const planId = searchParams.get("plan") ?? "pro";
    const plan = PLAN_DETAILS[planId] ?? PLAN_DETAILS["pro"];

    const [requested, setRequested] = useState(false);

    // Logged-out: bounce to signup with plan context
    useEffect(() => {
        if (!loading && !session) {
            router.replace(`/signup?next=plan:${planId}`);
        }
    }, [loading, session, router, planId]);

    if (loading || !session) {
        return (
            <div style={s.page}>
                <div style={s.card}>
                    <p style={s.muted}>Loading…</p>
                </div>
            </div>
        );
    }

    const email = session.user?.email ?? "";
    const alreadyOnPlan = (planId === "pro" && (tier === "pro" || tier === "pro+")) || (planId === "pro-plus" && tier === "pro+");

    if (alreadyOnPlan) {
        return (
            <div style={s.page}>
                <div style={s.card}>
                    <p style={s.eyebrow}>Already on {plan.name}</p>
                    <h1 style={s.title}>You&apos;re covered.</h1>
                    <p style={s.body}>Your account already includes all {plan.name} features.</p>
                    <Link href="/chat" style={s.btnPrimary}>Open app →</Link>
                </div>
            </div>
        );
    }

    if (requested) {
        return (
            <div style={s.page}>
                <div style={s.card}>
                    <p style={s.eyebrow}>Request received</p>
                    <h1 style={s.title}>We&apos;ll be in touch.</h1>
                    <p style={s.body}>
                        We&apos;ve noted your interest in <strong>{plan.name}</strong> at {plan.price}.
                        We&apos;ll email <strong>{email}</strong> with a payment link within 24 hours.
                    </p>
                    <p style={{ ...s.body, fontSize: "0.78rem", color: "rgba(246,240,232,0.28)", marginTop: 8 }}>
                        Payments via Razorpay are in final integration — this manual step is temporary.
                    </p>
                    <Link href="/chat" style={{ ...s.btnGhost, display: "inline-block", marginTop: 24 }}>
                        ← Back to app
                    </Link>
                </div>
            </div>
        );
    }

    return (
        <div style={s.page}>
            <div style={s.card}>
                <p style={s.eyebrow}>Upgrade</p>
                <h1 style={s.title}>Switch to {plan.name}</h1>
                <p style={s.price}>{plan.price}</p>

                <ul style={s.featureList} aria-label={`${plan.name} features`}>
                    {plan.features.map((f) => (
                        <li key={f} style={s.featureItem}>
                            <svg width="14" height="14" viewBox="0 0 14 14" fill="none" aria-hidden="true" style={{ flexShrink: 0, marginTop: 1 }}>
                                <circle cx="7" cy="7" r="6" fill="rgba(31,143,97,0.15)" />
                                <path d="M4.5 7l1.75 1.75L9.5 5.5" stroke="#1f8f61" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
                            </svg>
                            {f}
                        </li>
                    ))}
                </ul>

                <div style={s.notice}>
                    <p style={{ margin: 0, fontSize: "0.8rem", color: "rgba(246,240,232,0.5)", lineHeight: 1.6 }}>
                        Online payments are being integrated. Click below and we&apos;ll email{" "}
                        <strong style={{ color: "rgba(246,240,232,0.7)" }}>{email}</strong> a payment link within 24 hours.
                    </p>
                </div>

                <button
                    style={s.btnPrimary}
                    onClick={() => setRequested(true)}
                >
                    Request {plan.name} upgrade →
                </button>

                <div style={{ marginTop: 16, display: "flex", gap: 12, justifyContent: "center" }}>
                    <Link href="/pricing" style={s.btnGhost}>Compare all plans</Link>
                    <Link href="/chat" style={s.btnGhost}>← Back to chat</Link>
                </div>

                <p style={{ marginTop: 24, fontSize: "0.72rem", color: "rgba(246,240,232,0.2)", textAlign: "center" as const, lineHeight: 1.5 }}>
                    Stoxy is not a SEBI-registered investment advisor. Signals and scenarios are for informational purposes only.
                </p>
            </div>
        </div>
    );
}

const s: Record<string, React.CSSProperties> = {
    page: {
        minHeight: "100dvh",
        background: "linear-gradient(160deg, #0d0a06 0%, #080706 60%)",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: "24px 16px",
    } as React.CSSProperties,
    card: {
        width: "100%",
        maxWidth: "420px",
        background: "rgba(246,240,232,0.03)",
        border: "1px solid rgba(246,240,232,0.07)",
        borderRadius: "20px",
        padding: "40px 36px",
        display: "flex",
        flexDirection: "column",
        gap: "0",
    },
    eyebrow: {
        fontSize: "11px",
        fontWeight: 700,
        letterSpacing: "2px",
        textTransform: "uppercase" as const,
        color: "#1f8f61",
        margin: "0 0 16px",
        fontFamily: "var(--font-body), sans-serif",
    },
    title: {
        fontSize: "1.75rem",
        fontWeight: 700,
        color: "#f6f0e8",
        margin: "0 0 4px",
        lineHeight: 1.15,
        fontFamily: "var(--font-display), sans-serif",
    },
    price: {
        fontSize: "1.1rem",
        fontWeight: 600,
        color: "rgba(246,240,232,0.55)",
        margin: "0 0 24px",
        fontFamily: "var(--font-body), sans-serif",
    },
    body: {
        fontSize: "0.9rem",
        color: "rgba(246,240,232,0.55)",
        lineHeight: 1.65,
        margin: "0 0 24px",
        fontFamily: "var(--font-body), sans-serif",
    },
    muted: {
        fontSize: "0.85rem",
        color: "rgba(246,240,232,0.3)",
        margin: 0,
        fontFamily: "var(--font-body), sans-serif",
    },
    featureList: {
        listStyle: "none",
        padding: 0,
        margin: "0 0 24px",
        display: "flex",
        flexDirection: "column",
        gap: "10px",
    },
    featureItem: {
        display: "flex",
        alignItems: "flex-start",
        gap: "10px",
        fontSize: "0.85rem",
        color: "rgba(246,240,232,0.7)",
        fontFamily: "var(--font-body), sans-serif",
    },
    notice: {
        background: "rgba(246,240,232,0.03)",
        border: "1px solid rgba(246,240,232,0.07)",
        borderRadius: "10px",
        padding: "12px 14px",
        marginBottom: "20px",
    },
    btnPrimary: {
        display: "block",
        width: "100%",
        padding: "13px 20px",
        background: "#1f8f61",
        color: "#fff",
        border: "none",
        borderRadius: "11px",
        fontSize: "0.9rem",
        fontWeight: 600,
        fontFamily: "var(--font-body), sans-serif",
        cursor: "pointer",
        textAlign: "center" as const,
        textDecoration: "none",
        transition: "opacity 150ms ease",
    },
    btnGhost: {
        fontSize: "0.8rem",
        color: "rgba(246,240,232,0.35)",
        textDecoration: "none",
        fontFamily: "var(--font-body), sans-serif",
        padding: "6px 0",
    },
};

export default function UpgradePage() {
    return (
        <Suspense fallback={
            <div style={{ minHeight: "100dvh", background: "#080706", display: "flex", alignItems: "center", justifyContent: "center" }}>
                <p style={{ color: "rgba(246,240,232,0.3)", fontFamily: "system-ui", fontSize: "14px" }}>Loading…</p>
            </div>
        }>
            <UpgradeInner />
        </Suspense>
    );
}
