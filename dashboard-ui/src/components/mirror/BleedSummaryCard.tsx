import type { BleedItem } from "@/lib/types";

type Props = {
    totalDragBps: number;
    bleedItems: BleedItem[];
};

const SEVERITY_STYLES: Record<string, { bg: string; text: string; label: string }> = {
    high: { bg: "rgba(186,60,28,0.12)", text: "var(--critical)", label: "High" },
    medium: { bg: "rgba(215,165,17,0.14)", text: "var(--warning)", label: "Medium" },
    low: { bg: "rgba(31,143,97,0.12)", text: "var(--good)", label: "Low" },
};

export function BleedSummaryCard({ totalDragBps, bleedItems }: Props) {
    const counts = bleedItems.reduce(
        (acc, item) => {
            acc[item.severity] = (acc[item.severity] || 0) + 1;
            return acc;
        },
        {} as Record<string, number>,
    );

    const dragColor =
        totalDragBps >= 200
            ? "var(--critical)"
            : totalDragBps >= 80
              ? "var(--warning)"
              : "var(--good)";

    return (
        <div className="metric-card" style={{ gridColumn: "span 2" }}>
            <p style={{ margin: "0 0 4px", fontWeight: 600, fontSize: "0.85rem", color: "var(--muted)" }}>
                ESTIMATED ANNUAL DRAG
            </p>
            <strong
                style={{
                    display: "block",
                    fontSize: "3.2rem",
                    fontFamily: "var(--font-display)",
                    color: dragColor,
                    lineHeight: 1,
                    marginBottom: "12px",
                }}
            >
                {totalDragBps.toFixed(0)}
                <span style={{ fontSize: "1.2rem", marginLeft: "6px", color: "var(--muted)" }}>bps / yr</span>
            </strong>
            <p style={{ margin: "0 0 16px", color: "var(--muted)", fontSize: "0.82rem" }}>
                Combined estimated return drag from charges, behaviour, and negative edges
            </p>
            <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
                {(["high", "medium", "low"] as const).map((sev) =>
                    counts[sev] ? (
                        <span
                            key={sev}
                            className={`status-badge ${sev === "high" ? "critical" : sev === "medium" ? "warning" : "good"}`}
                        >
                            {counts[sev]} {SEVERITY_STYLES[sev].label}
                        </span>
                    ) : null,
                )}
                {bleedItems.length === 0 && (
                    <span className="status-badge neutral">No significant leaks detected</span>
                )}
            </div>
        </div>
    );
}
