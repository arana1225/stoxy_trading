"use client";

import type { SignalEntry } from "@/lib/types";

// Match the StockSnapshotCard palette — muted, not traffic-light.
const POSITIVE = "#3f7a5a";  // muted sage (BUY / top-ranked)
const NEGATIVE = "#a8553f";  // muted clay (SELL / bottom-ranked)
const NEUTRAL  = "#7a6a3f";  // muted ochre (HOLD / WATCH)

function signalColor(entry: SignalEntry): string {
    if (entry.is_positive === true) return POSITIVE;
    if (entry.is_positive === false) return NEGATIVE;
    return NEUTRAL;
}

function SignalBadge({ entry }: { entry: SignalEntry }) {
    const color = signalColor(entry);
    return (
        <span style={{
            display: "inline-block",
            fontSize: "0.67rem",
            fontWeight: 700,
            letterSpacing: "0.06em",
            textTransform: "uppercase",
            color,
            border: `1px solid ${color}`,
            borderRadius: "4px",
            padding: "1px 6px",
            lineHeight: 1.4,
        }}>
            {entry.signal}
        </span>
    );
}

function SignalRow({ entry }: { entry: SignalEntry }) {
    const color = signalColor(entry);
    return (
        <li style={{
            borderLeft: `2px solid ${color}`,
            paddingLeft: "10px",
        }}>
            <div style={{
                display: "flex", alignItems: "center", gap: "8px",
                marginBottom: "3px",
            }}>
                <span style={{ fontWeight: 600, fontSize: "0.86rem", color: "var(--text)" }}>
                    {entry.strategy_label}
                </span>
                <SignalBadge entry={entry} />
            </div>
            <div style={{ fontSize: "0.79rem", lineHeight: 1.45, color: "var(--muted)", fontStyle: "italic" }}>
                {entry.strategy_desc}
            </div>
            {entry.reason && (
                <div style={{
                    marginTop: "3px",
                    fontSize: "0.82rem", lineHeight: 1.5, color: "var(--text)",
                    fontFamily: "var(--font-mono, monospace)",
                }}>
                    {entry.reason}
                </div>
            )}
        </li>
    );
}

export function StrategySignalsPanel({ signals }: { signals: SignalEntry[] }) {
    if (!signals.length) return null;

    return (
        <div style={{
            marginTop: "10px",
            border: "1px solid var(--panel-border)",
            borderRadius: "14px",
            background: "rgba(255,250,244,0.7)",
            padding: "14px 16px",
            maxWidth: "100%",
        }}>
            <div style={{
                fontSize: "0.72rem", fontWeight: 700, letterSpacing: "0.04em",
                textTransform: "uppercase", color: "var(--muted)",
                marginBottom: "10px",
            }}>
                Strategy Signals
            </div>
            <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "grid", gap: "10px" }}>
                {signals.map((entry) => (
                    <SignalRow key={entry.strategy_key} entry={entry} />
                ))}
            </ul>
        </div>
    );
}
