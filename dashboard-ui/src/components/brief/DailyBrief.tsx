"use client";

import { useState } from "react";

export type BriefEvent = {
    symbol: string;
    event_type: "earnings" | "corp_action" | string;
    detail: string;
    days_away?: number | null;
};

export type BriefDelta = {
    symbol: string;
    horizon: number;
    direction: string;
    confidence: number;
    target_type: string;
};

export type GlobalIndexItem = {
    name: string;
    value?: number | null;
    change_pct?: number | null;
};

export type GiftNifty = {
    value?: number | null;
    change_pct?: number | null;
};

export type NewsItem = {
    title: string;
    excerpt?: string | null;
    source?: string | null;
    published_at?: string | null;
};

export type NewsBuckets = {
    watchlist?: NewsItem[];
    corporate?: NewsItem[];
    economy?: NewsItem[];
    general?: NewsItem[];
};

export type DailyBriefData = {
    brief_date: string;
    generated_at: string;
    teaser: string;
    tier_required: string;
    narrative?: string | null;
    market_context?: Record<string, unknown>;
    holdings_events?: BriefEvent[];
    probability_deltas?: BriefDelta[];
    action_items?: string[];
    news?: NewsBuckets;
    upgrade_note?: string;
    disclaimer: string;
};

type Props = {
    data: DailyBriefData;
    tier: string;
    onRefresh?: () => void;
    refreshing?: boolean;
};

function fmt_date(iso: string): string {
    try {
        return new Date(iso).toLocaleDateString("en-IN", {
            weekday: "short",
            day: "numeric",
            month: "short",
            year: "numeric",
        });
    } catch {
        return iso;
    }
}

function fmt_pub(iso: string): string {
    try {
        return new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
    } catch {
        return iso;
    }
}

function DirectionBadge({ direction }: { direction: string }) {
    const cls =
        direction === "OUTPERFORM"
            ? "brief-delta-badge brief-delta-badge--up"
            : direction === "UNDERPERFORM"
            ? "brief-delta-badge brief-delta-badge--down"
            : "brief-delta-badge brief-delta-badge--neutral";
    return <span className={cls}>{direction}</span>;
}

function ChangePct({ pct }: { pct: number | null | undefined }) {
    if (pct == null) return null;
    const sign = pct >= 0 ? "+" : "";
    return (
        <span className={`brief-index-change${pct >= 0 ? " brief-index-change--up" : " brief-index-change--down"}`}>
            {sign}{pct.toFixed(2)}%
        </span>
    );
}

function GlobalCuesStrip({ ctx }: { ctx: Record<string, unknown> }) {
    const giftNifty = ctx.gift_nifty as GiftNifty | null | undefined;
    const indices = (ctx.global_indices ?? []) as GlobalIndexItem[];

    const hasGift = giftNifty != null;
    const hasIndices = indices.length > 0;
    if (!hasGift && !hasIndices) return null;

    return (
        <div className="brief-global-cues" aria-label="Global market cues">
            <p className="brief-section__title">Global Cues</p>
            <div className="brief-index-strip">
                {hasGift && (
                    <div className="brief-index-item">
                        <span className="brief-index-name">Gift Nifty</span>
                        {giftNifty!.value != null && (
                            <span className="brief-index-value tabular-nums">
                                {giftNifty!.value.toLocaleString("en-IN")}
                            </span>
                        )}
                        <ChangePct pct={giftNifty!.change_pct} />
                    </div>
                )}
                {indices.map((idx, i) => (
                    <div key={i} className="brief-index-item">
                        <span className="brief-index-name">{idx.name}</span>
                        <ChangePct pct={idx.change_pct} />
                    </div>
                ))}
            </div>
        </div>
    );
}

function NewsSection({
    title,
    items,
}: {
    title: string;
    items: NewsItem[] | undefined;
}) {
    if (!items || items.length === 0) return null;
    return (
        <div className="brief-section">
            <p className="brief-section__title">{title}</p>
            <ul className="brief-news-list">
                {items.map((item, i) => (
                    <li key={i} className="brief-news-item">
                        <div className="brief-news-item__headline">
                            {item.source ? (
                                <a
                                    href={item.source}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="brief-news-item__link"
                                >
                                    {item.title}
                                </a>
                            ) : (
                                <span>{item.title}</span>
                            )}
                        </div>
                        {item.published_at && (
                            <span className="brief-news-item__meta">
                                {fmt_pub(item.published_at)}
                            </span>
                        )}
                    </li>
                ))}
            </ul>
        </div>
    );
}

export function DailyBrief({ data, tier, onRefresh, refreshing }: Props) {
    const isFree = tier === "free";
    const [expanded, setExpanded] = useState(!isFree);
    const ctx = data.market_context ?? {};

    return (
        <div className="daily-brief-card">
            <div className="daily-brief-card__header">
                <div>
                    <p className="daily-brief-card__label">Daily Brief</p>
                    <p className="daily-brief-card__date">{fmt_date(data.brief_date)}</p>
                </div>
                <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                    {isFree && <span className="brief-tier-badge">Pro only</span>}
                    {onRefresh && (
                        <button
                            className="guardian-card__ack-btn"
                            onClick={onRefresh}
                            disabled={refreshing}
                        >
                            {refreshing ? "Refreshing…" : "Refresh"}
                        </button>
                    )}
                </div>
            </div>

            {/* Teaser — always visible */}
            <p className="daily-brief-card__teaser">{data.teaser}</p>

            {/* Global cues strip — always visible when data present and Pro */}
            {!isFree && <GlobalCuesStrip ctx={ctx} />}

            {isFree ? (
                <div className="brief-upgrade-note">
                    <p>{data.upgrade_note || "Upgrade to Pro to read the full brief."}</p>
                </div>
            ) : (
                <>
                    <button
                        className="brief-expand-btn"
                        onClick={() => setExpanded((e) => !e)}
                        aria-expanded={expanded}
                    >
                        {expanded ? "▲ Collapse" : "▼ Read full brief"}
                    </button>

                    {expanded && (
                        <div className="daily-brief-card__body">
                            {/* Market context pills */}
                            {Object.keys(ctx).length > 0 && (
                                <div className="brief-section">
                                    <p className="brief-section__title">Market Context</p>
                                    <div className="brief-market-pills">
                                        {(ctx.regime as string | undefined) && (
                                            <span className="brief-pill">
                                                {String(ctx.regime)}
                                            </span>
                                        )}
                                        {(ctx.nifty_change_pct as number | null) != null && (
                                            <span
                                                className={`brief-pill ${
                                                    (ctx.nifty_change_pct as number) >= 0
                                                        ? "brief-pill--up"
                                                        : "brief-pill--down"
                                                }`}
                                            >
                                                NIFTY{" "}
                                                {(ctx.nifty_change_pct as number) >= 0
                                                    ? "+"
                                                    : ""}
                                                {(ctx.nifty_change_pct as number).toFixed(2)}%
                                            </span>
                                        )}
                                    </div>
                                </div>
                            )}

                            {/* Full narrative */}
                            {data.narrative && (
                                <div className="brief-section">
                                    <p className="brief-section__title">Full Brief</p>
                                    <div className="brief-narrative">
                                        {data.narrative.split("\n").map((line, i) => (
                                            <p key={i} style={{ margin: "4px 0" }}>
                                                {line}
                                            </p>
                                        ))}
                                    </div>
                                </div>
                            )}

                            {/* Events on holdings */}
                            {(data.holdings_events ?? []).length > 0 && (
                                <div className="brief-section">
                                    <p className="brief-section__title">
                                        Upcoming Events on My Holdings
                                    </p>
                                    <div className="brief-events-list">
                                        {(data.holdings_events ?? []).map((ev, i) => (
                                            <div key={i} className="brief-event-row">
                                                <span className="brief-event-row__symbol">
                                                    {ev.symbol}
                                                </span>
                                                <span
                                                    className={`brief-event-badge brief-event-badge--${ev.event_type}`}
                                                >
                                                    {ev.event_type === "earnings"
                                                        ? "Earnings"
                                                        : "Corp Action"}
                                                </span>
                                                {ev.days_away != null && (
                                                    <span className="brief-event-row__days">
                                                        in {ev.days_away}d
                                                    </span>
                                                )}
                                                <span className="brief-event-row__detail">
                                                    {ev.detail}
                                                </span>
                                            </div>
                                        ))}
                                    </div>
                                </div>
                            )}

                            {/* Model signals */}
                            {(data.probability_deltas ?? []).length > 0 && (
                                <div className="brief-section">
                                    <p className="brief-section__title">
                                        Model Signals (Governance-Passing)
                                    </p>
                                    <div className="brief-deltas-list">
                                        {(data.probability_deltas ?? []).map((d, i) => (
                                            <div key={i} className="brief-delta-row">
                                                <span className="brief-delta-row__symbol">
                                                    {d.symbol}
                                                </span>
                                                <DirectionBadge direction={d.direction} />
                                                <span className="brief-delta-row__meta">
                                                    {d.horizon}d ·{" "}
                                                    {(d.confidence * 100).toFixed(0)}% conf
                                                </span>
                                            </div>
                                        ))}
                                    </div>
                                </div>
                            )}

                            {/* Socratic action items */}
                            {(data.action_items ?? []).length > 0 && (
                                <div className="brief-section">
                                    <p className="brief-section__title">Questions to Reflect On</p>
                                    <ul className="brief-action-list">
                                        {(data.action_items ?? []).map((item, i) => (
                                            <li key={i} className="brief-action-item">
                                                {item}
                                            </li>
                                        ))}
                                    </ul>
                                </div>
                            )}

                            {/* News sections — watchlist first, then corporate, economy, general */}
                            <NewsSection
                                title="News on Your Holdings"
                                items={data.news?.watchlist}
                            />
                            <NewsSection
                                title="Corporate Announcements"
                                items={data.news?.corporate}
                            />
                            <NewsSection
                                title="Economy & Macro"
                                items={data.news?.economy}
                            />
                            <NewsSection
                                title="General Market News"
                                items={data.news?.general}
                            />
                        </div>
                    )}
                </>
            )}

            <p className="daily-brief-card__disclaimer">{data.disclaimer}</p>
        </div>
    );
}
