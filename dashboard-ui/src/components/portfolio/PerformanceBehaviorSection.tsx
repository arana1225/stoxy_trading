"use client";

import { useEffect, useState } from "react";
import Link from "next/link";

import { BehavioralArchetypeChip } from "@/components/mirror/BehavioralArchetypeChip";
import { BleedSummaryCard } from "@/components/mirror/BleedSummaryCard";
import { MirrorTeaserCard } from "@/components/mirror/MirrorTeaserCard";
import { NarrativeBlock } from "@/components/mirror/NarrativeBlock";
import { ReturnAttributionBar } from "@/components/mirror/ReturnAttributionBar";
import { useAuth } from "@/lib/auth-context";
import { fetchMirror } from "@/lib/api";
import { getSupabaseClient } from "@/lib/supabase";
import type { MirrorResponse, EdgeSegment } from "@/lib/types";

// ---------------------------------------------------------------------------
// PerformanceBehaviorSection
//
// Self-fetching compact inline summary of Mirror (Skill & Bleed Audit).
// Mounted on the portfolio page AFTER AttentionFeed, BEFORE the Mirror
// cross-link panel.
//
// Status routing:
//   ok               → compact inline: NarrativeBlock (first para only),
//                       ReturnAttributionBar, BehavioralArchetypeChip,
//                       BleedSummaryCard. EdgeFinderTable intentionally
//                       omitted (too heavy for inline; full Mirror has it).
//   teaser           → MirrorTeaserCard (pro upgrade hook)
//   insufficient_data → import CTA panel
//   loading          → muted single-line placeholder
//   error            → muted non-alarmist single line
// ---------------------------------------------------------------------------

export function PerformanceBehaviorSection() {
    const { user } = useAuth();

    // userId may come from useAuth (user.id) or we fall back to the Supabase
    // session — the mirror page uses getSupabaseClient().auth.getSession()
    // directly because useAuth may not be available in the mirror page context.
    // Here useAuth IS available (portfolio page uses it), so we prefer user.id.
    const [userId, setUserId] = useState<string | null>(user?.id ?? null);
    const [data, setData] = useState<MirrorResponse | null>(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);

    // Resolve user id from Supabase session as a fallback (mirrors the mirror
    // page pattern exactly) in case useAuth hasn't resolved yet.
    useEffect(() => {
        if (userId) return;
        getSupabaseClient()
            .auth.getSession()
            .then(({ data: d }) => {
                setUserId(d.session?.user?.id ?? null);
            });
    }, [userId]);

    useEffect(() => {
        if (!userId) return;

        let cancelled = false;
        setLoading(true);
        setError(null);

        fetchMirror(userId)
            .then((res) => {
                if (!cancelled) {
                    setData(res);
                    setLoading(false);
                }
            })
            .catch((err: unknown) => {
                if (!cancelled) {
                    setError(err instanceof Error ? err.message : "Could not load performance data.");
                    setLoading(false);
                }
            });

        return () => {
            cancelled = true;
        };
    }, [userId]);

    // ── Render states ────────────────────────────────────────────────────────

    if (!userId || loading) {
        return (
            <div className="pb-section__placeholder" aria-live="polite">
                <p className="pb-section__placeholder-text">Analysing your trading behaviour…</p>
            </div>
        );
    }

    if (error) {
        return (
            <div className="pb-section__placeholder" role="alert">
                <p className="pb-section__placeholder-text">
                    Performance &amp; behaviour data unavailable right now.
                </p>
            </div>
        );
    }

    if (!data) return null;

    // ── Status: insufficient_data ────────────────────────────────────────────
    if (data.status === "insufficient_data") {
        const need = data.min_trades_required ?? 20;
        const have = data.trade_count ?? 0;
        return (
            <section className="pb-section" aria-labelledby="pb-section-heading">
                <div className="pb-section__header">
                    <h2 id="pb-section-heading" className="pb-section__title">
                        Performance &amp; behaviour
                    </h2>
                </div>
                <div className="pb-section__import-cta">
                    <p className="pb-section__import-body">
                        From your own trades, Mirror spots <strong>how you actually behave</strong> —
                        oversizing, holding losers too long, selling winners early — and <strong>where you
                        have genuine edge</strong>. No other tool can, because it needs your trade history.
                        {" "}Mirror unlocks at {need} trades — you have {have} imported so far.
                    </p>
                    <Link href="/connect" className="pb-section__import-link">
                        Import trade history →
                    </Link>
                </div>
            </section>
        );
    }

    // ── Status: teaser (Free tier) ───────────────────────────────────────────
    if (data.status === "teaser") {
        return (
            <section className="pb-section" aria-labelledby="pb-section-heading">
                <div className="pb-section__header">
                    <h2 id="pb-section-heading" className="pb-section__title">
                        Performance &amp; behaviour
                    </h2>
                </div>
                <MirrorTeaserCard
                    totalDragBps={data.total_estimated_drag_bps ?? 0}
                    topBleedItem={data.top_bleed_item ?? null}
                    sectionsAvailable={data.sections_available ?? []}
                    upgradeCta={data.upgrade_cta ?? ""}
                />
            </section>
        );
    }

    // ── Status: ok (Pro / Pro+) ──────────────────────────────────────────────
    const attribution = data.attribution;
    const behavioral = data.behavioral;
    const bleed = data.bleed;

    return (
        <section className="pb-section" aria-labelledby="pb-section-heading">
            <div className="pb-section__header">
                <div>
                    <p className="eyebrow">Mirror — Skill &amp; Bleed Audit</p>
                    <h2 id="pb-section-heading" className="pb-section__title">
                        Performance &amp; behaviour
                    </h2>
                    <p className="panel-subtitle" style={{ margin: "6px 0 0", fontSize: "0.85rem" }}>
                        Attribution, behavioural fingerprint, and bleed summary.
                        {data.generated_at && (
                            <span style={{ marginLeft: 8, color: "var(--muted)", fontSize: "0.78rem" }}>
                                Generated {new Date(data.generated_at).toLocaleString("en-IN")}
                                {data.cached ? " (cached)" : ""}
                            </span>
                        )}
                    </p>
                </div>
                <Link href="/mirror" className="pb-section__mirror-link" aria-label="Open full Mirror report">
                    Full report →
                </Link>
            </div>

            {/* Narrative — first paragraph only for compactness */}
            {data.narrative && (
                <div style={{ marginBottom: 20 }}>
                    <NarrativeBlock narrative={firstPara(data.narrative)} />
                </div>
            )}

            {/* V4 — where you actually have edge (positive, statistically-significant) */}
            {topEdge(data) && (
                <div className="pb-section__edge">
                    <span className="pb-section__edge-tag">Your edge</span>
                    <span className="pb-section__edge-text">{formatEdge(topEdge(data)!)}</span>
                </div>
            )}

            {/* Attribution */}
            {attribution && (
                <div style={{ marginBottom: 20 }}>
                    <p className="pb-section__subsection-label">Return attribution</p>
                    <ReturnAttributionBar
                        components={attribution.components}
                        portfolioXirr={attribution.portfolio_xirr}
                        benchmarkReturn={attribution.benchmark_return}
                    />
                    {attribution.corp_action_flags.length > 0 && (
                        <p style={{ marginTop: 8, fontSize: "0.78rem", color: "var(--warning)" }}>
                            Corp-action distorted positions excluded: {attribution.corp_action_flags.join(", ")}
                        </p>
                    )}
                </div>
            )}

            {/* Behavioral + Bleed side by side on wider screens */}
            <div className="pb-section__card-row">
                {behavioral && (
                    <div className="pb-section__card-col">
                        <BehavioralArchetypeChip
                            archetype={behavioral.archetype}
                            patterns={behavioral.patterns}
                        />
                    </div>
                )}
                {bleed && (
                    <div className="pb-section__card-col">
                        <BleedSummaryCard
                            totalDragBps={bleed.total_estimated_drag_bps}
                            bleedItems={bleed.bleed_items}
                        />
                    </div>
                )}
            </div>

            {/* Deep-dive link */}
            <p className="pb-section__deepdive">
                Edge segments, ranked bleed line items, and the full Socratic narrative are in{" "}
                <Link href="/mirror" style={{ color: "var(--text)", fontWeight: 600 }}>
                    Mirror →
                </Link>
            </p>

            <style>{`
                .pb-section {
                    display: flex;
                    flex-direction: column;
                    gap: 0;
                }
                .pb-section__header {
                    display: flex;
                    align-items: flex-start;
                    justify-content: space-between;
                    gap: 16px;
                    margin-bottom: 20px;
                    flex-wrap: wrap;
                }
                .pb-section__title {
                    margin: 6px 0 0;
                }
                .pb-section__mirror-link {
                    font-size: 0.82rem;
                    font-weight: 600;
                    color: var(--muted);
                    text-decoration: none;
                    white-space: nowrap;
                    align-self: center;
                    padding: 6px 12px;
                    border-radius: 7px;
                    border: 1px solid var(--panel-border);
                    transition: color 120ms ease, background 120ms ease;
                    min-height: 36px;
                    display: inline-flex;
                    align-items: center;
                }
                .pb-section__mirror-link:hover {
                    color: var(--text);
                    background: var(--bg-strong);
                }
                .pb-section__subsection-label {
                    margin: 0 0 12px;
                    font-size: 0.78rem;
                    font-weight: 600;
                    color: var(--muted);
                    text-transform: uppercase;
                    letter-spacing: 0.08em;
                }
                .pb-section__card-row {
                    display: grid;
                    grid-template-columns: 1fr 1fr;
                    gap: 12px;
                    margin-bottom: 16px;
                }
                @media (max-width: 600px) {
                    .pb-section__card-row {
                        grid-template-columns: 1fr;
                    }
                }
                .pb-section__card-col {
                    min-width: 0;
                }
                .pb-section__deepdive {
                    margin: 8px 0 0;
                    font-size: 0.82rem;
                    color: var(--muted);
                    line-height: 1.6;
                }
                .pb-section__edge {
                    display: flex;
                    align-items: baseline;
                    gap: 10px;
                    flex-wrap: wrap;
                    margin: 0 0 20px;
                    padding: 11px 14px;
                    border-radius: 10px;
                    background: rgba(31, 143, 97, 0.06);
                    border: 1px solid rgba(31, 143, 97, 0.18);
                }
                .pb-section__edge-tag {
                    flex-shrink: 0;
                    font-size: 0.68rem;
                    font-weight: 700;
                    letter-spacing: 0.05em;
                    text-transform: uppercase;
                    color: var(--good);
                }
                .pb-section__edge-text {
                    font-size: 0.86rem;
                    color: var(--text);
                    line-height: 1.5;
                }
                .pb-section__placeholder {
                    padding: 16px 0;
                }
                .pb-section__placeholder-text {
                    font-size: 0.85rem;
                    color: var(--muted);
                    margin: 0;
                }
                .pb-section__import-cta {
                    padding: 20px;
                    border-radius: 14px;
                    background: rgba(102,71,42,0.05);
                    border: 1px solid var(--panel-border);
                    display: flex;
                    flex-direction: column;
                    gap: 12px;
                }
                .pb-section__import-body {
                    margin: 0;
                    font-size: 0.88rem;
                    color: var(--muted);
                    line-height: 1.6;
                }
                .pb-section__import-link {
                    font-size: 0.85rem;
                    font-weight: 600;
                    color: var(--text);
                    text-decoration: none;
                    display: inline-flex;
                    align-items: center;
                    gap: 4px;
                    align-self: flex-start;
                    padding: 8px 16px;
                    min-height: 44px;
                    border-radius: 9px;
                    border: 1px solid var(--panel-border);
                    background: transparent;
                    transition: background 120ms ease;
                }
                .pb-section__import-link:hover {
                    background: var(--bg-strong);
                }
                @media (prefers-reduced-motion: reduce) {
                    .pb-section__mirror-link,
                    .pb-section__import-link {
                        transition: none;
                    }
                }
            `}</style>
        </section>
    );
}

// Extract only the first paragraph of a narrative to keep the inline view compact.
function firstPara(narrative: string): string {
    const parts = narrative.split(/\n{2,}/);
    return parts[0] ?? narrative;
}

// V4 — "your edge": the strongest statistically-significant positive segment. Descriptive
// stats about the user's OWN trades (not advice) — rare positive, motivating, and a moat.
function topEdge(data: MirrorResponse): EdgeSegment | null {
    const edges = data.bleed?.positive_edges ?? data.edges?.significant_segments ?? [];
    if (!edges.length) return null;
    return [...edges].sort((a, b) => b.expectancy_pct - a.expectancy_pct)[0];
}

function formatEdge(e: EdgeSegment): string {
    const win = e.win_rate <= 1 ? e.win_rate * 100 : e.win_rate; // fraction or already-percent
    const ret = `${e.mean_return_pct >= 0 ? "+" : "−"}${Math.abs(e.mean_return_pct).toFixed(1)}%`;
    return `${e.dimension} ${e.value} — ${ret} avg return, ${win.toFixed(0)}% win rate across ${e.trade_count} trades.`;
}
