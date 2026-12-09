import type { BleedItem } from "@/lib/types";

type Props = {
    items: BleedItem[];
};

const CATEGORY_LABEL: Record<string, string> = {
    charges_drag: "Charges",
    behavioral: "Behaviour",
    edge_leaks: "Edge",
    timing: "Timing",
};

const SEVERITY_LEFT_BORDER: Record<string, string> = {
    high: "3px solid var(--critical)",
    medium: "3px solid var(--warning)",
    low: "3px solid var(--good)",
};

const SEVERITY_BADGE_CLASS: Record<string, string> = {
    high: "critical",
    medium: "warning",
    low: "good",
};

export function BleedItemsTable({ items }: Props) {
    if (items.length === 0) {
        return (
            <div className="empty-state" style={{ padding: "32px", textAlign: "center" }}>
                No significant bleed items detected for this period.
            </div>
        );
    }

    return (
        <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
            {items.map((item, idx) => (
                <div
                    key={idx}
                    className="signal-card"
                    style={{
                        borderLeft: SEVERITY_LEFT_BORDER[item.severity],
                        borderRadius: "16px",
                        padding: "16px 20px",
                        display: "grid",
                        gridTemplateColumns: "1fr auto",
                        gap: "12px",
                        alignItems: "start",
                    }}
                >
                    <div>
                        <div style={{ display: "flex", alignItems: "center", gap: "8px", marginBottom: "6px" }}>
                            <span
                                className={`status-badge ${SEVERITY_BADGE_CLASS[item.severity]}`}
                                style={{ fontSize: "0.7rem" }}
                            >
                                {CATEGORY_LABEL[item.category] ?? item.category}
                            </span>
                            <span style={{ fontWeight: 700, fontSize: "0.95rem", color: "var(--text)" }}>
                                {item.label}
                            </span>
                        </div>
                        <ul
                            style={{
                                margin: "0",
                                padding: "0 0 0 16px",
                                color: "var(--muted)",
                                fontSize: "0.8rem",
                                lineHeight: 1.6,
                            }}
                        >
                            {item.evidence.map((e, ei) => (
                                <li key={ei}>{e}</li>
                            ))}
                        </ul>
                    </div>
                    <div style={{ textAlign: "right" }}>
                        <strong
                            style={{
                                display: "block",
                                fontSize: "1.6rem",
                                fontFamily: "var(--font-display)",
                                color:
                                    item.severity === "high"
                                        ? "var(--critical)"
                                        : item.severity === "medium"
                                          ? "var(--warning)"
                                          : "var(--good)",
                                lineHeight: 1,
                            }}
                        >
                            {item.estimated_annual_drag_bps.toFixed(0)}
                        </strong>
                        <span style={{ fontSize: "0.72rem", color: "var(--muted)" }}>bps / yr</span>
                    </div>
                </div>
            ))}
        </div>
    );
}
