"use client";

import Link from "next/link";
import type { DnaThing } from "@/lib/types";

type Props = { items: DnaThing[] };

// Severity → muted, accessible color (never pure red/green per SEBI + a11y rules)
// Color is always paired with the severity word for screen reader / color-blind users.
const SEVERITY_STYLES: Record<DnaThing["severity"], { dotColor: string; label: string }> = {
    high: { dotColor: "#b05c1e", label: "High" },   // muted amber-brown — not pure red
    med:  { dotColor: "#8c7a1e", label: "Medium" },  // muted ochre
    low:  { dotColor: "#6c7a5a", label: "Low" },     // muted sage — not pure green
};

export function ThreeThingsList({ items }: Props) {
    if (!items || items.length === 0) return null;

    const visibleItems = items.slice(0, 3);

    return (
        <div className="ttl-wrap">
            <p className="ttl-heading">Worth a look</p>
            <ul className="ttl-list" role="list">
                {visibleItems.map((item, idx) => {
                    const sev = SEVERITY_STYLES[item.severity] ?? SEVERITY_STYLES.low;
                    // href may be in-page anchor (#composition) or a route (/portfolio/MPL)
                    const isAnchor = item.href.startsWith("#");

                    return (
                        <li key={`${item.type}-${idx}`} className="ttl-row">
                            {/* Severity dot + word — paired so color is never the only signal */}
                            <span
                                className="ttl-sev"
                                aria-label={`Severity: ${sev.label}`}
                            >
                                <span
                                    className="ttl-dot"
                                    aria-hidden="true"
                                    style={{ background: sev.dotColor }}
                                />
                                <span className="ttl-sev-word">{sev.label}</span>
                            </span>

                            {/* Text + link */}
                            {isAnchor ? (
                                <a href={item.href} className="ttl-text">
                                    {item.text}
                                </a>
                            ) : (
                                <Link href={item.href} className="ttl-text">
                                    {item.text}
                                </Link>
                            )}
                        </li>
                    );
                })}
            </ul>

            <style>{`
                .ttl-wrap {
                    margin-top: 14px;
                }
                .ttl-heading {
                    margin: 0 0 8px;
                    font-size: 0.72rem;
                    font-weight: 700;
                    text-transform: uppercase;
                    letter-spacing: 0.1em;
                    color: var(--muted);
                }
                .ttl-list {
                    margin: 0;
                    padding: 0;
                    list-style: none;
                    display: flex;
                    flex-direction: column;
                    gap: 6px;
                }
                .ttl-row {
                    display: flex;
                    align-items: baseline;
                    gap: 10px;
                }
                .ttl-sev {
                    display: inline-flex;
                    align-items: center;
                    gap: 5px;
                    flex-shrink: 0;
                    min-width: 72px;
                }
                .ttl-dot {
                    width: 7px;
                    height: 7px;
                    border-radius: 50%;
                    flex-shrink: 0;
                    /* reduces motion: the dot is static, no pulse */
                }
                .ttl-sev-word {
                    font-size: 0.7rem;
                    font-weight: 600;
                    color: var(--muted);
                    text-transform: uppercase;
                    letter-spacing: 0.05em;
                }
                .ttl-text {
                    font-size: 0.85rem;
                    color: var(--text);
                    line-height: 1.45;
                    text-decoration: underline;
                    text-decoration-color: var(--panel-border);
                    text-underline-offset: 2px;
                    transition: text-decoration-color 120ms ease;
                }
                .ttl-text:hover {
                    text-decoration-color: var(--muted);
                }
                .ttl-text:focus-visible {
                    outline: 2px solid var(--text);
                    outline-offset: 2px;
                    border-radius: 2px;
                }
            `}</style>
        </div>
    );
}
