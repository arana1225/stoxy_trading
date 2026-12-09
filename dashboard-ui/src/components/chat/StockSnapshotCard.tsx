"use client";

import type { StockSnapshot, SnapshotFact } from "@/lib/types";

// Muted, on-brand directional tones — NOT traffic-light alarm colors.
const FAVOR = "#3f7a5a";   // muted sage
const AGAINST = "#a8553f"; // muted clay
const WATCH = "#7a6a3f";   // muted ochre

function Column({
    title, dot, accent, facts,
}: { title: string; dot: string; accent: string; facts: SnapshotFact[] }) {
    if (!facts.length) return null;
    return (
        <div style={{ marginTop: "10px" }}>
            <div style={{
                display: "flex", alignItems: "center", gap: "7px",
                fontSize: "0.72rem", fontWeight: 700, letterSpacing: "0.04em",
                textTransform: "uppercase", color: accent, marginBottom: "6px",
            }}>
                <span aria-hidden style={{
                    width: 8, height: 8, borderRadius: 999, background: dot,
                    display: "inline-block",
                }} />
                {title}
            </div>
            <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "grid", gap: "8px" }}>
                {facts.map((f, i) => (
                    <li key={`${f.factor}-${i}`} style={{
                        borderLeft: `2px solid ${accent}`, paddingLeft: "10px",
                    }}>
                        <div style={{ fontWeight: 600, fontSize: "0.86rem", color: "var(--text)" }}>
                            {f.label}
                        </div>
                        <div style={{ fontSize: "0.82rem", lineHeight: 1.5, color: "var(--muted)" }}>
                            {f.plain_english}
                        </div>
                    </li>
                ))}
            </ul>
        </div>
    );
}

export function StockSnapshotCard({ data }: { data: StockSnapshot }) {
    const hasAny =
        data.tailwinds.length || data.headwinds.length || data.watch.length;
    if (!hasAny) return null;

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
                display: "flex", justifyContent: "space-between",
                alignItems: "baseline", gap: "8px", flexWrap: "wrap",
            }}>
                <div style={{ fontWeight: 700, fontSize: "0.92rem", color: "var(--text)" }}>
                    {data.symbol} — what&apos;s moving it right now
                </div>
                <div style={{ fontSize: "0.7rem", color: "var(--muted)" }}>
                    {data.synced_at}
                </div>
            </div>

            <Column title="Working in its favor" dot={FAVOR} accent={FAVOR} facts={data.tailwinds} />
            <Column title="Working against it" dot={AGAINST} accent={AGAINST} facts={data.headwinds} />
            <Column title="Worth watching" dot={WATCH} accent={WATCH} facts={data.watch} />

            {data.synthesis && (
                <div style={{
                    marginTop: "12px", paddingTop: "10px",
                    borderTop: "1px solid var(--panel-border)",
                    fontSize: "0.82rem", lineHeight: 1.55, color: "var(--text)",
                    fontStyle: "italic",
                }}>
                    {data.synthesis}
                </div>
            )}
        </div>
    );
}
