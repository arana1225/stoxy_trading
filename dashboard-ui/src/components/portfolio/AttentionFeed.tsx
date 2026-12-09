"use client";

import { useEffect, useState } from "react";
import Link from "next/link";

import { fetchAttention } from "@/lib/api";
import type { AttentionItem, AttentionResponse } from "@/lib/types";

// ── Severity palette ─────────────────────────────────────────────────────────
// Never pure red/green. Muted earth tones only. Color always paired with text.
const SEVERITY_CONFIG: Record<
    AttentionItem["severity"],
    { label: string; dotColor: string; dotBg: string }
> = {
    high: {
        label: "High",
        dotColor: "#7C4A18",  // muted amber-brown
        dotBg: "rgba(124, 74, 24, 0.12)",
    },
    med: {
        label: "Med",
        dotColor: "#7A6018",  // ochre / deep yellow-brown
        dotBg: "rgba(122, 96, 24, 0.12)",
    },
    low: {
        label: "Low",
        dotColor: "#3A6645",  // muted sage / forest green
        dotBg: "rgba(58, 102, 69, 0.12)",
    },
};

// ── Row component ─────────────────────────────────────────────────────────────

function AttentionRow({ item }: { item: AttentionItem }) {
    const cfg = SEVERITY_CONFIG[item.severity] ?? SEVERITY_CONFIG.low;

    // Determine if href is an external route or an in-page anchor
    const isAnchor = item.href.startsWith("#");

    const rowContent = (
        <span className="attn-row__inner">
            <span
                className="attn-row__severity"
                aria-label={`Severity: ${cfg.label}`}
                style={{ "--dot-color": cfg.dotColor, "--dot-bg": cfg.dotBg } as React.CSSProperties}
            >
                <span className="attn-row__dot" aria-hidden="true" />
                <span className="attn-row__severity-label">{cfg.label}</span>
            </span>
            <span className="attn-row__text">
                <span className="attn-row__title">{item.title}</span>
                <span className="attn-row__detail">{item.detail}</span>
            </span>
        </span>
    );

    if (isAnchor) {
        return (
            <li className="attn-row">
                <a href={item.href} className="attn-row__link">
                    {rowContent}
                </a>
            </li>
        );
    }

    return (
        <li className="attn-row">
            <Link href={item.href} className="attn-row__link">
                {rowContent}
            </Link>
        </li>
    );
}

// ── Main component ────────────────────────────────────────────────────────────

export function AttentionFeed() {
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState(false);
    const [data, setData] = useState<AttentionResponse | null>(null);

    useEffect(() => {
        let cancelled = false;
        setLoading(true);
        setError(false);
        fetchAttention()
            .then((res) => {
                if (!cancelled) setData(res);
            })
            .catch(() => {
                if (!cancelled) setError(true);
            })
            .finally(() => {
                if (!cancelled) setLoading(false);
            });
        return () => {
            cancelled = true;
        };
    }, []);

    return (
        <section aria-label="Needs attention" className="attn-feed">
            <h2 className="attn-feed__heading">Needs attention</h2>

            {loading && (
                <p className="attn-feed__state attn-feed__state--muted" aria-live="polite">
                    Checking your holdings…
                </p>
            )}

            {!loading && error && (
                <p className="attn-feed__state attn-feed__state--muted" role="status">
                    Couldn&apos;t load attention items.
                </p>
            )}

            {!loading && !error && data?.items.length === 0 && (
                <p className="attn-feed__state attn-feed__state--clear" role="status">
                    <span className="attn-feed__check" aria-hidden="true">✓</span>
                    All clear — nothing needs your attention right now.
                </p>
            )}

            {!loading && !error && data && data.items.length > 0 && (
                <ul className="attn-feed__list" aria-label="Attention items">
                    {data.items.map((item, i) => (
                        <AttentionRow key={`${item.type}-${i}`} item={item} />
                    ))}
                </ul>
            )}

            <style>{`
                .attn-feed {
                    padding: 4px 0 2px;
                }
                .attn-feed__heading {
                    margin: 0 0 14px;
                    font-size: 1rem;
                    font-weight: 600;
                    color: var(--text);
                    letter-spacing: -0.01em;
                }
                .attn-feed__state {
                    margin: 0;
                    font-size: 0.86rem;
                    line-height: 1.5;
                    padding: 6px 0;
                }
                .attn-feed__state--muted {
                    color: var(--muted);
                }
                .attn-feed__state--clear {
                    color: var(--muted);
                    display: flex;
                    align-items: center;
                    gap: 7px;
                }
                .attn-feed__check {
                    font-size: 0.85rem;
                    opacity: 0.7;
                }
                .attn-feed__list {
                    list-style: none;
                    margin: 0;
                    padding: 0;
                    display: flex;
                    flex-direction: column;
                    gap: 2px;
                }

                /* Row */
                .attn-row {
                    border-radius: 8px;
                    overflow: hidden;
                }
                .attn-row__link {
                    display: block;
                    text-decoration: none;
                    color: inherit;
                    padding: 10px 12px;
                    border-radius: 8px;
                    border: 1px solid transparent;
                    transition: background 140ms ease, border-color 140ms ease;
                }
                .attn-row__link:hover {
                    background: var(--bg-strong);
                    border-color: var(--panel-border);
                }
                .attn-row__link:focus-visible {
                    outline: 2px solid var(--text);
                    outline-offset: 2px;
                }
                .attn-row__inner {
                    display: flex;
                    align-items: flex-start;
                    gap: 12px;
                }

                /* Severity badge */
                .attn-row__severity {
                    display: flex;
                    align-items: center;
                    gap: 5px;
                    flex-shrink: 0;
                    padding: 3px 8px;
                    border-radius: 5px;
                    background: var(--dot-bg);
                    margin-top: 1px;
                }
                .attn-row__dot {
                    width: 7px;
                    height: 7px;
                    border-radius: 50%;
                    background: var(--dot-color);
                    flex-shrink: 0;
                }
                .attn-row__severity-label {
                    font-size: 0.72rem;
                    font-weight: 700;
                    letter-spacing: 0.04em;
                    text-transform: uppercase;
                    color: var(--dot-color);
                    font-variant-numeric: tabular-nums;
                    white-space: nowrap;
                }

                /* Text block */
                .attn-row__text {
                    display: flex;
                    flex-direction: column;
                    gap: 2px;
                    min-width: 0;
                }
                .attn-row__title {
                    font-size: 0.88rem;
                    font-weight: 600;
                    color: var(--text);
                    line-height: 1.4;
                }
                .attn-row__detail {
                    font-size: 0.82rem;
                    color: var(--muted);
                    line-height: 1.5;
                }

                /* Reduced motion */
                @media (prefers-reduced-motion: reduce) {
                    .attn-row__link {
                        transition: none;
                    }
                }
            `}</style>
        </section>
    );
}
