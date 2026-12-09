import {
    fetchDigest,
    fetchTargetedPredictions,
    fetchScenarios,
} from "@/lib/api";
import type {
    TargetedPredictionsResponse,
    ScenariosAllResponse,
} from "@/lib/types";

// ── In-session cache for holding/watchlist expansion data ─────────────────────
// Re-opening a row (or hovering it before clicking) must not refetch. Keyed by
// (kind, symbol, cacheBust): a manual portfolio refresh bumps cacheBust, which
// changes every key and forces a fresh fetch. Rejected promises are evicted so a
// transient failure retries instead of caching the error. Bounded LRU-ish (oldest
// insertion dropped first).

const MAX_ENTRIES = 96;
const cache = new Map<string, Promise<unknown>>();

function get<T>(key: string, loader: () => Promise<T>): Promise<T> {
    const existing = cache.get(key) as Promise<T> | undefined;
    if (existing) return existing;

    const p = loader();
    // Evict on failure so the next attempt re-fetches rather than caching a rejection.
    p.catch(() => {
        if (cache.get(key) === p) cache.delete(key);
    });

    if (cache.size >= MAX_ENTRIES) {
        const oldest = cache.keys().next().value;
        if (oldest !== undefined) cache.delete(oldest);
    }
    cache.set(key, p);
    return p;
}

export function loadDigest(symbol: string, cacheBust: number): Promise<Record<string, unknown>> {
    return get(`d:${symbol}:${cacheBust}`, () => fetchDigest(symbol));
}

export function loadPredictions(
    symbol: string,
    cacheBust: number,
): Promise<TargetedPredictionsResponse> {
    return get(`p:${symbol}:${cacheBust}`, () => fetchTargetedPredictions(symbol));
}

export function loadScenarios(
    symbol: string,
    cacheBust: number,
): Promise<ScenariosAllResponse> {
    return get(`s:${symbol}:${cacheBust}`, () => fetchScenarios(symbol));
}

// Warm the expensive digest ahead of an actual open. The server-side per-day digest
// cache bounds the underlying LLM narrative to once/symbol/day, so a warmed prefetch
// is cheap; this just dedupes it into the in-session cache above.
export function prefetchExpansion(symbol: string, cacheBust: number): void {
    loadDigest(symbol, cacheBust).catch(() => {});
}

// ── Intent-based prefetch scheduling ──────────────────────────────────────────
// Prefetch only on a *deliberate* hover (pointer resting past the intent delay). A
// quick mouse sweep across many rows clears its timer before firing, so it never
// triggers a burst of first-time digest builds. Focus/keyboard activation is treated
// as deliberate and fires immediately (call prefetchExpansion directly).

const PREFETCH_INTENT_MS = 140;
const prefetchTimers = new Map<string, ReturnType<typeof setTimeout>>();

export function scheduleExpansionPrefetch(symbol: string, cacheBust: number): void {
    cancelExpansionPrefetch(symbol);
    const t = setTimeout(() => {
        prefetchTimers.delete(symbol);
        prefetchExpansion(symbol, cacheBust);
    }, PREFETCH_INTENT_MS);
    prefetchTimers.set(symbol, t);
}

export function cancelExpansionPrefetch(symbol: string): void {
    const t = prefetchTimers.get(symbol);
    if (t) {
        clearTimeout(t);
        prefetchTimers.delete(symbol);
    }
}
