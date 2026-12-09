"use client";

import { useCallback, useEffect, useState } from "react";

import { useAuth } from "@/lib/auth-context";
import {
    fetchWatchlist,
    addToWatchlist,
    removeFromWatchlist,
    type WatchlistItem,
} from "@/lib/api";
import { DisclaimerFooter } from "@/components/shared/DisclaimerFooter";
import { SymbolSearchInput } from "@/components/portfolio/SymbolSearchInput";
import { WatchlistExpandableList } from "@/components/portfolio/WatchlistExpandableList";

export default function WatchlistPage() {
    const { effectiveTier } = useAuth();

    const [items, setItems] = useState<WatchlistItem[]>([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);

    const [busy, setBusy] = useState(false);
    const [actionError, setActionError] = useState<string | null>(null);

    // Inline expansion (tap a row → its Stoxy read / DNA) + cache-bust for the digest.
    const [openRowKey, setOpenRowKey] = useState<string | null>(null);
    const [cacheBust, setCacheBust] = useState(0);

    const handleToggle = useCallback((key: string | null) => {
        setOpenRowKey((prev) => (prev === key ? null : key));
    }, []);

    const load = useCallback(async () => {
        setLoading(true);
        setError(null);
        try {
            setItems(await fetchWatchlist());
            setCacheBust((n) => n + 1);
        } catch (err: unknown) {
            const msg = err instanceof Error ? err.message : String(err);
            if (msg.includes("401") || msg.includes("403")) setError("Sign in to view your watchlist.");
            else setError("Couldn't load your watchlist. Please try again.");
        } finally {
            setLoading(false);
        }
    }, []);

    useEffect(() => {
        load();
    }, [load]);

    const onSelect = useCallback(
        async (sym: string) => {
            const s = sym.trim().toUpperCase();
            if (!s) return;
            setBusy(true);
            setActionError(null);
            try {
                await addToWatchlist(s, effectiveTier);
                await load();
            } catch (err: unknown) {
                const msg = err instanceof Error ? err.message : String(err);
                if (msg.includes("409")) setActionError(`${s} is already in your watchlist.`);
                else if (msg.includes("400")) setActionError("Watchlist limit reached — remove a symbol first.");
                else setActionError(`Couldn't add ${s}. Please try again.`);
            } finally {
                setBusy(false);
            }
        },
        [effectiveTier, load],
    );

    const onRemove = useCallback(async (s: string) => {
        setActionError(null);
        let prev: WatchlistItem[] = [];
        setItems((cur) => {
            prev = cur;
            return cur.filter((i) => i.symbol !== s); // optimistic
        });
        setOpenRowKey((k) => (k === `w:${s}` ? null : k)); // close if the removed row was open
        try {
            await removeFromWatchlist(s);
        } catch {
            setActionError(`Couldn't remove ${s}. Please try again.`);
            setItems(prev); // roll back
        }
    }, []);

    return (
        <main className="page-shell">
            <div className="hero">
                <p className="eyebrow">Portfolio</p>
                <h1>Watchlist</h1>
                <p className="hero-copy" style={{ maxWidth: 600, marginTop: 10, lineHeight: 1.6 }}>
                    Symbols you&apos;re tracking. Add a stock, then tap it to open Stoxy&apos;s read —
                    signals, news, and what&apos;s moving it.
                </p>
            </div>

            {/* Add symbol — typeahead over the NSE universe (select to add).
                position/z-index lift the dropdown above the watchlist below it. */}
            <div
                className="panel"
                style={{ maxWidth: 860, overflow: "visible", position: "relative", zIndex: 40 }}
            >
                <SymbolSearchInput onSelect={onSelect} busy={busy} exclude={items.map((i) => i.symbol)} />
                {actionError && (
                    <p role="alert" className="wl-add__error" style={{ marginTop: 8 }}>
                        {actionError}
                    </p>
                )}
            </div>

            {loading && (
                <div className="panel" style={{ maxWidth: 860 }}>
                    <p style={{ color: "var(--muted)", fontSize: "0.85rem" }}>Loading your watchlist…</p>
                </div>
            )}

            {error && !loading && (
                <div className="panel" style={{ maxWidth: 860 }}>
                    <p role="alert" style={{ color: "var(--critical)", fontSize: "0.88rem" }}>
                        {error}{" "}
                        <button onClick={load} className="wl-retry" type="button">
                            Retry
                        </button>
                    </p>
                </div>
            )}

            {!loading && !error && items.length === 0 && (
                <div className="panel" style={{ maxWidth: 860 }}>
                    <p style={{ color: "var(--muted)", fontSize: "0.88rem" }}>
                        Your watchlist is empty. Add a symbol above to start tracking it.
                    </p>
                </div>
            )}

            {!loading && !error && items.length > 0 && (
                <div className="panel" style={{ maxWidth: 860 }}>
                    <WatchlistExpandableList
                        items={items}
                        openRowKey={openRowKey}
                        onToggle={handleToggle}
                        onRemove={onRemove}
                        alertFiredAt={{}}
                        tier={effectiveTier}
                        cacheBust={cacheBust}
                    />
                </div>
            )}

            <DisclaimerFooter suffix="Watchlist tracking is informational only. Not investment advice." />

            <style>{`
                .wl-add__error { margin: 2px 0 0; font-size: 0.82rem; color: var(--critical); }
                .wl-retry { margin-left: 8px; cursor: pointer; text-decoration: underline; background: none; border: none; color: inherit; font: inherit; }
            `}</style>
        </main>
    );
}
