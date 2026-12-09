"use client";

import Link from "next/link";
import { Trash2 } from "lucide-react";

import { HoldingExpansion } from "./HoldingExpansion";
import {
    scheduleExpansionPrefetch,
    cancelExpansionPrefetch,
    prefetchExpansion,
} from "@/lib/expansionData";
import type { WatchlistItem } from "@/lib/api";

type Props = {
    items: WatchlistItem[];
    openRowKey: string | null;
    onToggle: (key: string | null) => void;
    onRemove: (symbol: string) => void;
    alertFiredAt: Record<string, string | undefined>;
    tier: string;
    cacheBust: number;
};

function fmtRelativeDate(iso: string | null | undefined): string {
    if (!iso) return "";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    const days = Math.floor((Date.now() - d.getTime()) / 86400000);
    if (days === 0) return "today";
    if (days === 1) return "1d ago";
    if (days < 30) return `${days}d ago`;
    if (days < 365) return `${Math.floor(days / 30)}mo ago`;
    return `${Math.floor(days / 365)}y ago`;
}

export function WatchlistExpandableList({
    items,
    openRowKey,
    onToggle,
    onRemove,
    alertFiredAt,
    tier,
    cacheBust,
}: Props) {
    if (items.length === 0) return null;

    return (
        <ul className="wl-list" aria-label="Watchlist">
            {items.map((item) => {
                const key = `w:${item.symbol}`;
                const isOpen = openRowKey === key;
                const alertAt = alertFiredAt[item.symbol];

                return (
                    <li key={item.symbol} className={`wl-row${isOpen ? " wl-row--open" : ""}`}>
                        <div className="wl-row-head">
                            <button
                                type="button"
                                className="wl-row-trigger"
                                onClick={() => onToggle(isOpen ? null : key)}
                                onPointerEnter={() => scheduleExpansionPrefetch(item.symbol, cacheBust)}
                                onPointerLeave={() => cancelExpansionPrefetch(item.symbol)}
                                onFocus={() => prefetchExpansion(item.symbol, cacheBust)}
                                aria-expanded={isOpen}
                                aria-controls={`wl-expansion-${item.symbol}`}
                            >
                                <span className="wl-row-symbol">{item.symbol}</span>
                                <span className="wl-row-meta">
                                    {alertAt && (
                                        <span className="wl-alert-chip" aria-label={`Alert fired ${fmtRelativeDate(alertAt)}`}>
                                            Alert {fmtRelativeDate(alertAt)}
                                        </span>
                                    )}
                                    {item.added_at && (
                                        <span className="wl-added-chip">
                                            Watching {fmtRelativeDate(item.added_at)}
                                        </span>
                                    )}
                                </span>
                                <span className="wl-row-chevron" aria-hidden="true">
                                    {isOpen ? "▲" : "▼"}
                                </span>
                            </button>
                            <Link
                                href={`/chat?q=${encodeURIComponent("Tell me about " + item.symbol)}`}
                                className="wl-row-ask"
                                aria-label={`Ask Stoxy about ${item.symbol}`}
                            >
                                Ask Stoxy
                            </Link>
                            <button
                                type="button"
                                className="wl-row-remove"
                                onClick={() => onRemove(item.symbol)}
                                aria-label={`Remove ${item.symbol} from watchlist`}
                                title="Remove from watchlist"
                            >
                                <Trash2 size={16} aria-hidden="true" />
                            </button>
                        </div>

                        {isOpen && (
                            <div
                                id={`wl-expansion-${item.symbol}`}
                                className="wl-expansion"
                                role="region"
                                aria-label={`${item.symbol} watchlist detail`}
                            >
                                <HoldingExpansion
                                    symbol={item.symbol}
                                    holding={null}
                                    tier={tier}
                                    watching={{
                                        symbol: item.symbol,
                                        addedAt: item.added_at,
                                        notes: item.notes,
                                    }}
                                    cacheBust={cacheBust}
                                />
                            </div>
                        )}
                    </li>
                );
            })}
        </ul>
    );
}
