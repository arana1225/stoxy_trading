"use client";

import { useEffect, useState } from "react";

import { DisclaimerFooter } from "@/components/shared/DisclaimerFooter";
import { fetchPortfolioEvents } from "@/lib/api";

type EventDetail = Record<string, unknown>;

type PortfolioEvent = {
    id: string;
    symbol: string;
    event_type: "earnings" | "corp_action" | "insider" | string;
    event_date: string | null;
    days_away: number | null;
    detail: EventDetail;
    push_sent: boolean;
};

type EventsResponse = {
    user_id: string;
    window_days: number;
    holdings_symbols: string[];
    event_count: number;
    events: PortfolioEvent[];
    by_type: {
        earnings: PortfolioEvent[];
        corp_action: PortfolioEvent[];
        insider: PortfolioEvent[];
    };
    disclaimer: string;
};

const EVENT_LABELS: Record<string, string> = {
    earnings: "Earnings",
    corp_action: "Corp Action",
    insider: "Insider",
    dividend: "Dividend",
    result: "Result",
};

const EVENT_BADGE_CLASS: Record<string, string> = {
    earnings: "event-badge--earnings",
    corp_action: "event-badge--corp",
    insider: "event-badge--insider",
};

function EventCard({ ev }: { ev: PortfolioEvent }) {
    const label = EVENT_LABELS[ev.event_type] ?? ev.event_type;
    const badgeCls = `event-badge ${EVENT_BADGE_CLASS[ev.event_type] ?? "event-badge--corp"}`;
    const daysLabel = ev.days_away != null
        ? ev.days_away === 0 ? "Today"
        : ev.days_away < 0 ? `${Math.abs(ev.days_away)}d ago`
        : `in ${ev.days_away}d`
        : "—";

    return (
        <div className={`event-card ${ev.days_away != null && ev.days_away <= 2 ? "event-card--urgent" : ""}`}>
            <div className="event-card__left">
                <span className="event-card__symbol">{ev.symbol}</span>
                <span className={badgeCls}>{label}</span>
            </div>
            <div className="event-card__mid">
                {ev.event_type === "earnings" && (
                    <span className="event-card__detail">
                        Avg move ±{(ev.detail.avg_abs_move_pct as number | undefined)?.toFixed(1) ?? "?"}%
                        {(ev.detail.beat_rate as number | undefined) != null
                            ? ` · beat rate ${((ev.detail.beat_rate as number) * 100).toFixed(0)}%`
                            : ""}
                    </span>
                )}
                {ev.event_type === "corp_action" && (
                    <span className="event-card__detail">
                        {(ev.detail.basis_note as string | undefined) || "Corporate action — verify with exchange"}
                    </span>
                )}
                {ev.event_type === "insider" && (
                    <span className="event-card__detail">
                        Insider {(ev.detail.direction as string | undefined) === "buy" ? "buy" : "sell"} · {Math.abs(ev.detail.insider_net_shares as number | 0).toLocaleString("en-IN")} shares net
                    </span>
                )}
            </div>
            <div className="event-card__right">
                <span className={`event-days ${ev.days_away != null && ev.days_away <= 2 ? "event-days--urgent" : ""}`}>
                    {daysLabel}
                </span>
                {ev.event_date && (
                    <span className="event-card__date">{ev.event_date}</span>
                )}
            </div>
        </div>
    );
}

export default function EventsPage() {
    const [data, setData] = useState<EventsResponse | null>(null);
    const [loading, setLoading] = useState(true);
    const [refreshing, setRefreshing] = useState(false);
    const [days, setDays] = useState(21);
    const [filter, setFilter] = useState<string>("all");
    const [error, setError] = useState<string | null>(null);

    const load = async (d = days) => {
        try {
            const result = await fetchPortfolioEvents(d);
            setData(result as EventsResponse);
            setError(null);
        } catch {
            setError("Failed to load portfolio events.");
        }
    };

    useEffect(() => {
        setLoading(true);
        load().finally(() => setLoading(false));
    }, []);

    const handleRefresh = async () => {
        setRefreshing(true);
        await load(days);
        setRefreshing(false);
    };

    const filteredEvents = data
        ? (filter === "all" ? data.events : data.events.filter(e => e.event_type === filter))
        : [];

    return (
        <main className="page-shell">
            <div className="hero">
                <p className="eyebrow">Event Calendar</p>
                <h1>Portfolio Event Calendar</h1>
                <p className="hero-copy">
                    Earnings, corporate actions, and insider filings scoped to your live holdings.
                    T-2 day alerts available for connected accounts.
                </p>
            </div>

            {/* Controls */}
            <section className="panel" style={{ maxWidth: 720 }}>
                <div style={{ display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap" }}>
                    <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                        <label style={{ fontSize: "0.85rem", color: "var(--muted)" }}>Window</label>
                        <select
                            value={days}
                            onChange={e => { setDays(Number(e.target.value)); load(Number(e.target.value)); }}
                            style={{
                                padding: "6px 10px", borderRadius: 8, border: "1px solid var(--panel-border)",
                                background: "transparent", color: "var(--text)", fontFamily: "inherit", fontSize: "0.85rem",
                            }}
                        >
                            <option value={7}>7 days</option>
                            <option value={14}>14 days</option>
                            <option value={21}>21 days</option>
                            <option value={45}>45 days</option>
                            <option value={90}>90 days</option>
                        </select>
                    </div>

                    <div style={{ display: "flex", gap: 6 }}>
                        {["all", "earnings", "corp_action", "insider"].map(f => (
                            <button
                                key={f}
                                className={`guardian-filter-toggle${filter === f ? " guardian-filter-toggle--active" : ""}`}
                                onClick={() => setFilter(f)}
                            >
                                {f === "all" ? "All" : EVENT_LABELS[f] ?? f}
                            </button>
                        ))}
                    </div>

                    <button
                        className="guardian-card__ack-btn"
                        onClick={handleRefresh}
                        disabled={refreshing}
                        style={{ marginLeft: "auto" }}
                    >
                        {refreshing ? "Refreshing…" : "Refresh"}
                    </button>
                </div>
            </section>

            {loading ? (
                <div className="panel" style={{ padding: 32, textAlign: "center" }}>
                    <p style={{ color: "var(--muted)" }}>Loading events…</p>
                </div>
            ) : error ? (
                <div className="panel error-banner" style={{ padding: 24 }}>{error}</div>
            ) : data && (
                <section className="panel">
                    <div className="panel-header">
                        <h2 style={{ margin: 0 }}>
                            Events on Holdings
                            {data.holdings_symbols.length > 0 && (
                                <span style={{ fontWeight: 400, fontSize: "0.85rem", color: "var(--muted)", marginLeft: 10 }}>
                                    {data.holdings_symbols.length} symbols · next {days}d
                                </span>
                            )}
                        </h2>
                        <span style={{ fontSize: "0.8rem", color: "var(--muted)" }}>{filteredEvents.length} event(s)</span>
                    </div>

                    {filteredEvents.length === 0 ? (
                        <div style={{ padding: "24px 0", textAlign: "center", color: "var(--muted)", fontSize: "0.88rem" }}>
                            No {filter !== "all" ? EVENT_LABELS[filter] + " " : ""}events in the next {days} days for your holdings.
                        </div>
                    ) : (
                        <div className="event-list">
                            {filteredEvents.map(ev => (
                                <EventCard key={ev.id} ev={ev} />
                            ))}
                        </div>
                    )}

                    {data.disclaimer && (
                        <p style={{ fontSize: "0.73rem", color: "var(--muted)", marginTop: 16 }}>{data.disclaimer}</p>
                    )}
                </section>
            )}

            <DisclaimerFooter suffix="Event dates are estimates from third-party sources. Verify upcoming events with official company/exchange filings before acting." />
        </main>
    );
}
