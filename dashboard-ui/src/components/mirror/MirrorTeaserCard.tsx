import type { BleedItem } from "@/lib/types";

type Props = {
    totalDragBps: number;
    topBleedItem: BleedItem | null;
    sectionsAvailable: string[];
    upgradeCta: string;
    onUpgrade?: () => void;
};

export function MirrorTeaserCard({ totalDragBps, topBleedItem, sectionsAvailable, upgradeCta, onUpgrade }: Props) {
    const dragColor =
        totalDragBps >= 200
            ? "var(--critical)"
            : totalDragBps >= 80
              ? "var(--warning)"
              : "var(--good)";

    return (
        <div className="panel" style={{ textAlign: "center", maxWidth: "560px", margin: "0 auto" }}>
            <p className="eyebrow" style={{ marginBottom: "16px" }}>
                Skill &amp; Bleed Audit — Preview
            </p>
            <strong
                style={{
                    display: "block",
                    fontSize: "4rem",
                    fontFamily: "var(--font-display)",
                    color: dragColor,
                    lineHeight: 1,
                    marginBottom: "8px",
                }}
            >
                {totalDragBps.toFixed(0)}
            </strong>
            <p style={{ margin: "0 0 4px", color: "var(--muted)", fontSize: "0.9rem" }}>
                estimated basis points / year in return drag
            </p>

            {topBleedItem && (
                <div
                    style={{
                        margin: "20px 0",
                        padding: "14px 18px",
                        borderRadius: "14px",
                        background: "rgba(186,60,28,0.07)",
                        border: "1px solid rgba(186,60,28,0.2)",
                        textAlign: "left",
                    }}
                >
                    <p style={{ margin: "0 0 4px", fontSize: "0.75rem", color: "var(--muted)", fontWeight: 600 }}>
                        LARGEST LEAK DETECTED
                    </p>
                    <p style={{ margin: 0, fontWeight: 700, color: "var(--text)" }}>
                        {topBleedItem.label}
                        <span style={{ marginLeft: "10px", color: "var(--critical)" }}>
                            {topBleedItem.estimated_annual_drag_bps.toFixed(0)} bps/yr
                        </span>
                    </p>
                </div>
            )}

            <div
                style={{
                    margin: "20px 0",
                    display: "flex",
                    gap: "8px",
                    flexWrap: "wrap",
                    justifyContent: "center",
                }}
            >
                {sectionsAvailable.map((section) => (
                    <span key={section} className="status-badge neutral" style={{ filter: "blur(0px)" }}>
                        {section.replace(/_/g, " ")}
                    </span>
                ))}
            </div>

            <div
                style={{
                    filter: "blur(4px)",
                    userSelect: "none",
                    pointerEvents: "none",
                    margin: "0 0 20px",
                    fontSize: "0.85rem",
                    color: "var(--muted)",
                    lineHeight: 1.6,
                }}
            >
                Your detailed attribution breakdown, behavioral archetype analysis, hidden edge segments, and
                personalised Socratic narrative are waiting behind the Pro tier...
            </div>

            <button
                onClick={onUpgrade}
                style={{
                    padding: "12px 28px",
                    borderRadius: "999px",
                    background: "var(--text)",
                    color: "var(--bg)",
                    fontFamily: "var(--font-display)",
                    fontWeight: 700,
                    fontSize: "0.95rem",
                    border: "none",
                    cursor: "pointer",
                    transition: "opacity 0.15s",
                }}
                onMouseEnter={(e) => (e.currentTarget.style.opacity = "0.85")}
                onMouseLeave={(e) => (e.currentTarget.style.opacity = "1")}
            >
                Upgrade to Pro
            </button>
            <p style={{ margin: "12px 0 0", fontSize: "0.78rem", color: "var(--muted)" }}>{upgradeCta}</p>
        </div>
    );
}
