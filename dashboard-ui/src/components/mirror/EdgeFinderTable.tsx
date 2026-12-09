import type { EdgeSegment } from "@/lib/types";

type Props = {
    segments: EdgeSegment[];
    title?: string;
};

function directionBadge(direction: string) {
    if (direction === "positive") {
        return <span className="status-badge good">+ Edge</span>;
    }
    if (direction === "negative") {
        return <span className="status-badge critical">− Leak</span>;
    }
    return <span className="status-badge neutral">Neutral</span>;
}

function formatCi(lo: number | null, hi: number | null): string {
    if (lo == null || hi == null) return "—";
    return `[${lo.toFixed(1)}, ${hi.toFixed(1)}]%`;
}

export function EdgeFinderTable({ segments, title }: Props) {
    if (segments.length === 0) {
        return (
            <div className="empty-state" style={{ padding: "24px", textAlign: "center" }}>
                No statistically significant segments found for this period.
            </div>
        );
    }

    return (
        <div>
            {title && (
                <p style={{ margin: "0 0 12px", fontWeight: 600, fontSize: "0.85rem", color: "var(--muted)" }}>
                    {title.toUpperCase()}
                </p>
            )}
            <div style={{ overflowX: "auto" }}>
                <table
                    style={{
                        width: "100%",
                        borderCollapse: "collapse",
                        fontSize: "0.84rem",
                    }}
                >
                    <thead>
                        <tr
                            style={{
                                borderBottom: "1px solid var(--panel-border)",
                                color: "var(--muted)",
                                fontWeight: 600,
                                textAlign: "left",
                            }}
                        >
                            <th style={{ padding: "8px 12px 8px 0" }}>Dimension</th>
                            <th style={{ padding: "8px 12px" }}>Segment</th>
                            <th style={{ padding: "8px 12px", textAlign: "right" }}>Mean Return</th>
                            <th style={{ padding: "8px 12px", textAlign: "right" }}>Win Rate</th>
                            <th style={{ padding: "8px 12px", textAlign: "right" }}>95% CI</th>
                            <th style={{ padding: "8px 12px", textAlign: "right" }}>n</th>
                            <th style={{ padding: "8px 12px" }}>Signal</th>
                        </tr>
                    </thead>
                    <tbody>
                        {segments.map((seg, i) => (
                            <tr
                                key={i}
                                style={{
                                    borderBottom: "1px solid var(--panel-border)",
                                    background: i % 2 === 0 ? "transparent" : "rgba(102,71,42,0.03)",
                                }}
                            >
                                <td
                                    style={{
                                        padding: "10px 12px 10px 0",
                                        color: "var(--muted)",
                                        textTransform: "capitalize",
                                    }}
                                >
                                    {seg.dimension.replace(/_/g, " ")}
                                </td>
                                <td style={{ padding: "10px 12px", fontWeight: 600, color: "var(--text)" }}>
                                    {seg.value}
                                </td>
                                <td
                                    style={{
                                        padding: "10px 12px",
                                        textAlign: "right",
                                        fontWeight: 700,
                                        color:
                                            seg.mean_return_pct > 0
                                                ? "var(--good)"
                                                : seg.mean_return_pct < 0
                                                  ? "var(--critical)"
                                                  : "var(--neutral)",
                                    }}
                                >
                                    {seg.mean_return_pct > 0 ? "+" : ""}
                                    {seg.mean_return_pct.toFixed(2)}%
                                </td>
                                <td style={{ padding: "10px 12px", textAlign: "right", color: "var(--muted)" }}>
                                    {(seg.win_rate * 100).toFixed(0)}%
                                </td>
                                <td
                                    style={{
                                        padding: "10px 12px",
                                        textAlign: "right",
                                        color: "var(--muted)",
                                        fontFamily: "monospace",
                                        fontSize: "0.78rem",
                                    }}
                                >
                                    {formatCi(seg.ci_lower_pct, seg.ci_upper_pct)}
                                </td>
                                <td style={{ padding: "10px 12px", textAlign: "right", color: "var(--muted)" }}>
                                    {seg.trade_count}
                                </td>
                                <td style={{ padding: "10px 12px" }}>{directionBadge(seg.direction)}</td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            </div>
            <p style={{ margin: "10px 0 0", fontSize: "0.76rem", color: "var(--muted)" }}>
                Segments with ≥ 50 trades; Benjamini–Hochberg FDR corrected. Significance ≠ future guarantee.
            </p>
        </div>
    );
}
