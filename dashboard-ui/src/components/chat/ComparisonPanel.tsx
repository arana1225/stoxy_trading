"use client";

import type { ComparisonPanel as ComparisonPanelType, ComparisonMetricRow } from "@/lib/types";
import { formatMetric, formatSignedPercent } from "@/lib/format";

// Deterministic multi-symbol comparison (B04). Values are rendered verbatim from
// the compare_symbols tool result — the LLM never transcribes them. The per-metric
// highlight marks the factual extremum (lowest P/E, highest ROE) as DATA, not a
// verdict: there is no overall "winner" and no buy/sell. The highlight is paired
// with a text label ("lowest"/"highest"), never colour alone (a11y + SEBI).
function formatCell(value: number | null, fmt: ComparisonMetricRow["fmt"]): string {
    if (value === null || value === undefined || Number.isNaN(value)) return "—";
    switch (fmt) {
        case "inr":
            return `₹${formatMetric(value, 2)}`;
        case "signed_pct":
            return formatSignedPercent(value, 2);
        case "pct":
            return `${formatMetric(value, 2)}%`;
        case "ratio":
        default:
            return formatMetric(value, 2);
    }
}

function bestLabel(better: ComparisonMetricRow["better"]): string {
    if (better === "low") return "lowest";
    if (better === "high") return "highest";
    return "";
}

export function ComparisonPanel({ data }: { data: ComparisonPanelType }) {
    if (!data?.symbols?.length || !data?.metrics?.length) return null;

    const { symbols, metrics } = data;

    return (
        <section
            aria-label={`Comparison of ${symbols.join(", ")}`}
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
                    Comparison{data.sector ? ` · ${data.sector}` : ""}
                </div>
                {data.as_of && (
                    <div style={{ fontSize: "0.7rem", color: "var(--muted)" }}>
                        as of {data.as_of}
                    </div>
                )}
            </div>

            <div style={{ overflowX: "auto" }}>
                <table
                    style={{
                        borderCollapse: "collapse",
                        width: "100%",
                        fontSize: "0.82rem",
                        fontVariantNumeric: "tabular-nums",
                    }}
                >
                    <thead>
                        <tr>
                            <th
                                scope="col"
                                style={{
                                    textAlign: "left",
                                    padding: "6px 10px",
                                    fontSize: "0.68rem",
                                    fontWeight: 600,
                                    textTransform: "uppercase",
                                    letterSpacing: "0.03em",
                                    color: "var(--muted)",
                                    borderBottom: "2px solid var(--panel-border)",
                                }}
                            >
                                Metric
                            </th>
                            {symbols.map((s) => (
                                <th
                                    key={s}
                                    scope="col"
                                    style={{
                                        textAlign: "right",
                                        padding: "6px 10px",
                                        fontWeight: 700,
                                        color: "var(--text)",
                                        borderBottom: "2px solid var(--panel-border)",
                                        whiteSpace: "nowrap",
                                    }}
                                >
                                    {s}
                                </th>
                            ))}
                        </tr>
                    </thead>
                    <tbody>
                        {metrics.map((m) => (
                            <tr key={m.key}>
                                <th
                                    scope="row"
                                    style={{
                                        textAlign: "left",
                                        padding: "6px 10px",
                                        fontWeight: 600,
                                        color: "var(--muted)",
                                        borderBottom: "1px solid var(--panel-border)",
                                        whiteSpace: "nowrap",
                                    }}
                                >
                                    {m.label}
                                </th>
                                {symbols.map((s) => {
                                    const isBest = m.best === s;
                                    return (
                                        <td
                                            key={s}
                                            style={{
                                                textAlign: "right",
                                                padding: "6px 10px",
                                                borderBottom: "1px solid var(--panel-border)",
                                                color: "var(--text)",
                                                fontWeight: isBest ? 700 : 500,
                                                background: isBest ? "rgba(83,52,28,0.06)" : "transparent",
                                                whiteSpace: "nowrap",
                                            }}
                                        >
                                            {formatCell(m.values[s] ?? null, m.fmt)}
                                            {isBest && (
                                                <span
                                                    style={{
                                                        marginLeft: "6px",
                                                        fontSize: "0.6rem",
                                                        fontWeight: 600,
                                                        textTransform: "uppercase",
                                                        letterSpacing: "0.03em",
                                                        color: "var(--muted)",
                                                    }}
                                                >
                                                    {bestLabel(m.better)}
                                                </span>
                                            )}
                                        </td>
                                    );
                                })}
                            </tr>
                        ))}
                    </tbody>
                </table>
            </div>

            <div
                style={{
                    marginTop: "8px",
                    fontSize: "0.66rem",
                    color: "var(--muted)",
                    lineHeight: 1.5,
                    fontStyle: "italic",
                }}
            >
                Highlight marks the factual extremum per metric (lowest P/E, highest ROE) — not a
                recommendation. End-of-day figures.
            </div>
        </section>
    );
}
