import type { BehavioralPattern } from "@/lib/types";

type Props = {
    archetype: string | null;
    patterns: BehavioralPattern[];
};

const PATTERN_DISPLAY: Record<string, string> = {
    disposition_effect: "Disposition",
    overtrading: "Overtrading",
    fomo_entry: "FOMO",
    revenge_trading: "Revenge",
    panic_exit: "Panic Exit",
    no_stop_discipline: "No Stop",
    oversizing: "Oversizing",
};

function scoreColor(score: number): string {
    if (score >= 0.7) return "var(--critical)";
    if (score >= 0.4) return "var(--warning)";
    return "var(--good)";
}

export function BehavioralArchetypeChip({ archetype, patterns }: Props) {
    const activePatterns = patterns
        .filter((p) => p.score >= 0.4 && p.confidence !== "insufficient")
        .sort((a, b) => b.score - a.score)
        .slice(0, 5);

    return (
        <div className="metric-card" style={{ gridColumn: "span 2" }}>
            <p style={{ margin: "0 0 8px", fontWeight: 600, fontSize: "0.85rem", color: "var(--muted)" }}>
                BEHAVIORAL ARCHETYPE
            </p>
            <div
                style={{
                    display: "inline-block",
                    padding: "8px 20px",
                    borderRadius: "999px",
                    background: "rgba(102,71,42,0.09)",
                    border: "1px solid var(--panel-border)",
                    fontFamily: "var(--font-display)",
                    fontSize: "1.25rem",
                    fontWeight: 700,
                    color: "var(--text)",
                    marginBottom: "18px",
                }}
            >
                {archetype ?? "Balanced"}
            </div>

            {activePatterns.length > 0 && (
                <>
                    <p style={{ margin: "0 0 10px", color: "var(--muted)", fontSize: "0.82rem" }}>
                        Dominant patterns
                    </p>
                    <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
                        {activePatterns.map((p) => (
                            <div key={p.name} style={{ display: "flex", alignItems: "center", gap: "10px" }}>
                                <span
                                    style={{
                                        minWidth: "90px",
                                        fontSize: "0.8rem",
                                        fontWeight: 600,
                                        color: "var(--text)",
                                    }}
                                >
                                    {PATTERN_DISPLAY[p.name] ?? p.name}
                                </span>
                                <div
                                    style={{
                                        flex: 1,
                                        height: "6px",
                                        borderRadius: "3px",
                                        background: "var(--bg-strong)",
                                        overflow: "hidden",
                                    }}
                                >
                                    <div
                                        style={{
                                            width: `${p.score * 100}%`,
                                            height: "100%",
                                            background: scoreColor(p.score),
                                            borderRadius: "3px",
                                            transition: "width 0.4s ease",
                                        }}
                                    />
                                </div>
                                <span
                                    style={{
                                        minWidth: "36px",
                                        fontSize: "0.8rem",
                                        fontWeight: 700,
                                        color: scoreColor(p.score),
                                        textAlign: "right",
                                    }}
                                >
                                    {(p.score * 100).toFixed(0)}
                                </span>
                            </div>
                        ))}
                    </div>
                </>
            )}

            {activePatterns.length === 0 && (
                <p style={{ color: "var(--muted)", fontSize: "0.85rem", margin: 0 }}>
                    No dominant patterns detected — all pattern scores below threshold.
                </p>
            )}
        </div>
    );
}
