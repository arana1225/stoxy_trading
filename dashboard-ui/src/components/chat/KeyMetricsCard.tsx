"use client";

import type { KeyMetrics, KeyMetric } from "@/lib/types";
import { formatMetric, formatSignedPercent } from "@/lib/format";

// Deterministic, server-grounded metric values. The LLM never transcribes these;
// the exact figure the user trusts lives here, each with its own source + as-of.
// NOTE: never use formatPercent here — its "<=1 means a fraction" rule would turn
// a 0.56% yield into 56%. Our values are already percentages.
function formatValue(m: KeyMetric): string {
    switch (m.fmt) {
        case "inr":
            return `₹${formatMetric(m.value, 2)}`;
        case "signed_pct":
            return formatSignedPercent(m.value, 2);
        case "pct":
            return `${formatMetric(m.value, 2)}%`;
        case "ratio":
        default:
            return formatMetric(m.value, 1);
    }
}

function provenance(m: KeyMetric): string {
    return m.as_of ? `${m.source} · ${m.as_of}` : m.source;
}

export function KeyMetricsCard({ data }: { data: KeyMetrics }) {
    if (!data?.metrics?.length) return null;

    return (
        <section
            aria-label={`Key metrics for ${data.symbol}`}
            style={{
                marginTop: "10px",
                border: "1px solid var(--panel-border)",
                borderRadius: "14px",
                background: "rgba(255,250,244,0.7)",
                padding: "14px 16px",
                maxWidth: "100%",
            }}
        >
            <div
                style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "baseline",
                    gap: "8px",
                    flexWrap: "wrap",
                    marginBottom: "10px",
                }}
            >
                <div style={{ fontWeight: 700, fontSize: "0.92rem", color: "var(--text)" }}>
                    {data.symbol} — key metrics
                </div>
                {data.as_of && (
                    <div style={{ fontSize: "0.7rem", color: "var(--muted)" }}>
                        as of {data.as_of}
                    </div>
                )}
            </div>

            <dl
                style={{
                    margin: 0,
                    display: "grid",
                    gridTemplateColumns: "repeat(auto-fit, minmax(130px, 1fr))",
                    gap: "10px",
                }}
            >
                {data.metrics.map((m) => (
                    <div
                        key={m.key}
                        style={{
                            border: "1px solid var(--panel-border)",
                            borderRadius: "10px",
                            padding: "8px 10px",
                            background: "rgba(255,255,255,0.55)",
                        }}
                    >
                        <dt
                            style={{
                                fontSize: "0.7rem",
                                fontWeight: 600,
                                letterSpacing: "0.03em",
                                textTransform: "uppercase",
                                color: "var(--muted)",
                            }}
                        >
                            {m.label}
                        </dt>
                        <dd
                            style={{
                                margin: "3px 0 0",
                                fontSize: "1.02rem",
                                fontWeight: 700,
                                color: "var(--text)",
                                fontVariantNumeric: "tabular-nums",
                            }}
                        >
                            {formatValue(m)}
                        </dd>
                        <div
                            style={{
                                marginTop: "4px",
                                fontSize: "0.66rem",
                                color: "var(--muted)",
                                lineHeight: 1.4,
                            }}
                        >
                            {provenance(m)}
                        </div>
                        {m.note && (
                            <div
                                title={m.note}
                                style={{
                                    marginTop: "3px",
                                    fontSize: "0.64rem",
                                    color: "var(--muted)",
                                    fontStyle: "italic",
                                    lineHeight: 1.4,
                                }}
                            >
                                Older than the price — {m.note}
                            </div>
                        )}
                    </div>
                ))}
            </dl>
        </section>
    );
}
