"use client";

import { useEffect, useState, useCallback } from "react";

import { BehavioralArchetypeChip } from "@/components/mirror/BehavioralArchetypeChip";
import { BleedItemsTable } from "@/components/mirror/BleedItemsTable";
import { BleedSummaryCard } from "@/components/mirror/BleedSummaryCard";
import { EdgeFinderTable } from "@/components/mirror/EdgeFinderTable";
import { MirrorTeaserCard } from "@/components/mirror/MirrorTeaserCard";
import { NarrativeBlock } from "@/components/mirror/NarrativeBlock";
import { ReturnAttributionBar } from "@/components/mirror/ReturnAttributionBar";
import { DisclaimerFooter } from "@/components/shared/DisclaimerFooter";
import { fetchMirror, refreshMirror } from "@/lib/api";
import { getSupabaseClient } from "@/lib/supabase";
import type { MirrorResponse } from "@/lib/types";

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function Section({ title, subtitle, children }: { title: string; subtitle?: string; children: React.ReactNode }) {
    return (
        <section className="panel">
            <div className="panel-header">
                <div>
                    <p className="eyebrow">Mirror — Skill &amp; Bleed Audit</p>
                    <h2 style={{ margin: "6px 0 0" }}>{title}</h2>
                    {subtitle && <p className="panel-subtitle">{subtitle}</p>}
                </div>
            </div>
            {children}
        </section>
    );
}

// ---------------------------------------------------------------------------
// Page
// ---------------------------------------------------------------------------

export default function MirrorPage() {
    const [mirror, setMirror] = useState<MirrorResponse | null>(null);
    const [userId, setUserId] = useState<string | null>(null);
    const [loading, setLoading] = useState(true);
    const [refreshing, setRefreshing] = useState(false);
    const [error, setError] = useState<string | null>(null);

    // Resolve the Supabase user ID from the current session
    useEffect(() => {
        getSupabaseClient()
            .auth.getSession()
            .then(({ data }) => {
                const uid = data.session?.user?.id ?? null;
                setUserId(uid);
            });
    }, []);

    const load = useCallback(
        async (force = false) => {
            if (!userId) return;
            try {
                const data = force ? await refreshMirror(userId) : await fetchMirror(userId);
                setMirror(data);
                setError(null);
            } catch (err) {
                setError(err instanceof Error ? err.message : "Failed to load Mirror report.");
            } finally {
                setLoading(false);
                setRefreshing(false);
            }
        },
        [userId],
    );

    useEffect(() => {
        if (userId) {
            setLoading(true);
            load();
        }
    }, [userId, load]);

    const handleRefresh = async () => {
        setRefreshing(true);
        await load(true);
    };

    // ---------------------------------------------------------------------------
    // Render states
    // ---------------------------------------------------------------------------

    if (!userId) {
        return (
            <main className="page-shell">
                <div className="panel empty-state" style={{ padding: "48px", textAlign: "center" }}>
                    Sign in to view your Skill &amp; Bleed Audit.
                </div>
            </main>
        );
    }

    if (loading) {
        return (
            <main className="page-shell">
                <div className="panel" style={{ padding: "48px", textAlign: "center" }}>
                    <p className="eyebrow">Mirror</p>
                    <p style={{ color: "var(--muted)" }}>Generating your Skill &amp; Bleed Audit…</p>
                    <p style={{ color: "var(--muted)", fontSize: "0.82rem" }}>
                        This runs attribution, behavioral analysis, and edge-finder — usually takes 5–15 seconds.
                    </p>
                </div>
            </main>
        );
    }

    if (error) {
        return (
            <main className="page-shell">
                <div className="panel error-banner" style={{ padding: "32px" }}>
                    <strong>Error loading Mirror:</strong> {error}
                    <button
                        onClick={() => { setLoading(true); load(); }}
                        style={{ marginLeft: "16px", cursor: "pointer" }}
                    >
                        Retry
                    </button>
                </div>
            </main>
        );
    }

    if (!mirror) return null;

    // Insufficient data gate
    if (mirror.status === "insufficient_data") {
        const have = mirror.trade_count ?? 0;
        const need = mirror.min_trades_required ?? 20;
        return (
            <main className="page-shell">
                <div className="hero">
                    <p className="eyebrow">Mirror</p>
                    <h1>Skill &amp; Bleed Audit</h1>
                    <p className="hero-copy">
                        Understand what your trade history actually shows about returns, costs, and behavioural patterns.
                    </p>
                </div>
                <div className="panel" style={{ maxWidth: 600 }}>
                    <div className="cold-start">
                        <div className="cold-start__icon" aria-hidden="true">📊</div>
                        <p className="cold-start__title">Mirror unlocks at {need} trades</p>
                        <p className="cold-start__body">
                            You have {have} trade{have !== 1 ? "s" : ""} imported so far —
                            {need - have > 0 ? ` ${need - have} more to go.` : " almost there!"}
                            {" "}Import your Zerodha Console tradebook to unlock attribution, behavioural
                            analysis, and edge detection.
                        </p>
                        <a href="/connect" className="cold-start__cta">
                            Import trade history →
                        </a>
                    </div>
                </div>
                <DisclaimerFooter />
            </main>
        );
    }

    // Teaser (Free tier)
    if (mirror.status === "teaser") {
        return (
            <main className="page-shell">
                <div className="hero">
                    <p className="eyebrow">Mirror</p>
                    <h1>Skill &amp; Bleed Audit</h1>
                    <p className="hero-copy">
                        Understand what your trade history actually shows about returns, costs, and behavioural patterns.
                    </p>
                </div>
                <MirrorTeaserCard
                    totalDragBps={mirror.total_estimated_drag_bps ?? 0}
                    topBleedItem={mirror.top_bleed_item ?? null}
                    sectionsAvailable={mirror.sections_available ?? []}
                    upgradeCta={mirror.upgrade_cta ?? ""}
                />
            </main>
        );
    }

    // Full report (Pro)
    const bleed = mirror.bleed!;
    const attribution = mirror.attribution!;
    const behavioral = mirror.behavioral!;
    const edges = mirror.edges!;

    const negativeEdges = edges.significant_segments.filter((s) => s.direction === "negative");
    const positiveEdges = edges.significant_segments.filter((s) => s.direction === "positive");

    return (
        <main className="page-shell">
            {/* Hero */}
            <div className="hero">
                <p className="eyebrow">Mirror — Skill &amp; Bleed Audit</p>
                <h1>Your trading record, held up to the light.</h1>
                <p className="hero-copy">
                    Brinson attribution · Behavioral fingerprint · Hidden edges · Socratic narrative.
                    <span style={{ marginLeft: "16px", color: "var(--muted)", fontSize: "0.82rem" }}>
                        Period: {mirror.fy ?? "Lifetime"} ·{" "}
                        {mirror.cached ? "Cached" : "Fresh"} ·{" "}
                        {mirror.generated_at ? new Date(mirror.generated_at).toLocaleString("en-IN") : ""}
                    </span>
                </p>
                <button
                    onClick={handleRefresh}
                    disabled={refreshing}
                    style={{
                        marginTop: "12px",
                        padding: "8px 20px",
                        borderRadius: "999px",
                        border: "1px solid var(--panel-border)",
                        background: "rgba(255,255,255,0.6)",
                        cursor: "pointer",
                        fontSize: "0.85rem",
                        fontWeight: 600,
                    }}
                >
                    {refreshing ? "Refreshing…" : "↻ Refresh"}
                </button>
            </div>

            {/* Section 1: Bleed Summary + Behavioral Archetype */}
            <Section title="Bleed Summary" subtitle="Estimated return drag — ranked by annual impact">
                <div className="card-grid">
                    <BleedSummaryCard
                        totalDragBps={bleed.total_estimated_drag_bps}
                        bleedItems={bleed.bleed_items}
                    />
                    <BehavioralArchetypeChip
                        archetype={behavioral.archetype}
                        patterns={behavioral.patterns}
                    />
                </div>
            </Section>

            {/* Section 2: Ranked Bleed Items */}
            <Section
                title="Bleed Line Items"
                subtitle="Each identified source of return drag with supporting evidence"
            >
                <BleedItemsTable items={bleed.bleed_items} />
            </Section>

            {/* Section 3: Return Attribution */}
            <Section
                title="Return Attribution"
                subtitle="Brinson-style decomposition: where your XIRR came from"
            >
                <ReturnAttributionBar
                    components={attribution.components}
                    portfolioXirr={attribution.portfolio_xirr}
                    benchmarkReturn={attribution.benchmark_return}
                />
                {attribution.corp_action_flags.length > 0 && (
                    <p style={{ margin: "16px 0 0", fontSize: "0.8rem", color: "var(--warning)" }}>
                        Corp-action distorted positions excluded from components:{" "}
                        {attribution.corp_action_flags.join(", ")}
                    </p>
                )}
                {attribution.data_quality_warnings.length > 0 && (
                    <details style={{ marginTop: "12px" }}>
                        <summary
                            style={{ cursor: "pointer", fontSize: "0.8rem", color: "var(--muted)" }}
                        >
                            {attribution.data_quality_warnings.length} data quality warning
                            {attribution.data_quality_warnings.length !== 1 ? "s" : ""}
                        </summary>
                        <ul style={{ margin: "8px 0 0", paddingLeft: "20px" }}>
                            {attribution.data_quality_warnings.map((w, i) => (
                                <li key={i} style={{ fontSize: "0.78rem", color: "var(--muted)" }}>
                                    {w}
                                </li>
                            ))}
                        </ul>
                    </details>
                )}
            </Section>

            {/* Section 4: Edge Finder */}
            <Section
                title="Hidden Edge Analysis"
                subtitle="Statistically significant segments in your trade history (BH FDR corrected)"
            >
                {negativeEdges.length > 0 && (
                    <div style={{ marginBottom: "28px" }}>
                        <EdgeFinderTable segments={negativeEdges} title="Leaks — negative edges" />
                    </div>
                )}
                {positiveEdges.length > 0 && (
                    <EdgeFinderTable segments={positiveEdges} title="Strengths — positive edges" />
                )}
                {edges.significant_segments.length === 0 && (
                    <div className="empty-state" style={{ padding: "24px", textAlign: "center" }}>
                        No statistically significant segments found. More trade history increases detection power.
                    </div>
                )}
            </Section>

            {/* Section 5: Narrative */}
            {mirror.narrative && (
                <Section
                    title="Socratic Narrative"
                    subtitle="An AI-generated reflection on your trade data — observations, not instructions"
                >
                    <NarrativeBlock narrative={mirror.narrative} />
                </Section>
            )}

            {/* Disclaimer footer */}
            <DisclaimerFooter suffix="Mirror computations use FIFO lot matching and NIFTY50 as the benchmark. Estimated drag numbers are illustrative heuristics — not precise money-loss figures. Past patterns do not predict future behaviour or returns." />
        </main>
    );
}
