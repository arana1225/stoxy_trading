import type { AttributionComponents } from "@/lib/types";

type Props = {
    components: AttributionComponents;
    portfolioXirr: number | null;
    benchmarkReturn: number | null;
};

type ComponentDef = {
    key: keyof AttributionComponents;
    label: string;
    positiveColor: string;
    negativeColor: string;
    description: string;
};

const COMPONENT_DEFS: ComponentDef[] = [
    {
        key: "beta_component",
        label: "Beta",
        positiveColor: "#3b82f6",
        negativeColor: "#93c5fd",
        description: "Market return (NIFTY exposure)",
    },
    {
        key: "selection",
        label: "Selection",
        positiveColor: "var(--good)",
        negativeColor: "var(--critical)",
        description: "Stock-selection alpha vs benchmark",
    },
    {
        key: "charges_drag",
        label: "Charges",
        positiveColor: "var(--good)",
        negativeColor: "var(--warning)",
        description: "Transaction cost drag",
    },
    {
        key: "timing",
        label: "Timing",
        positiveColor: "var(--good)",
        negativeColor: "var(--critical)",
        description: "Capital deployment timing residual",
    },
];

function pct(v: number): string {
    return `${v >= 0 ? "+" : ""}${(v * 100).toFixed(2)}%`;
}

export function ReturnAttributionBar({ components, portfolioXirr, benchmarkReturn }: Props) {
    const values = COMPONENT_DEFS.map((def) => ({
        ...def,
        value: components[def.key] ?? 0,
    }));

    // Scale bars relative to the largest absolute value
    const maxAbs = Math.max(...values.map((v) => Math.abs(v.value)), 0.001);

    return (
        <div>
            <div
                style={{
                    display: "grid",
                    gridTemplateColumns: "repeat(2, 1fr)",
                    gap: "12px",
                    marginBottom: "20px",
                }}
            >
                <div className="metric-card" style={{ padding: "14px 18px" }}>
                    <p style={{ margin: "0 0 4px", fontSize: "0.78rem", color: "var(--muted)", fontWeight: 600 }}>
                        PORTFOLIO XIRR
                    </p>
                    <strong
                        style={{
                            fontSize: "1.6rem",
                            color:
                                portfolioXirr == null
                                    ? "var(--neutral)"
                                    : portfolioXirr >= 0
                                      ? "var(--good)"
                                      : "var(--critical)",
                            fontFamily: "var(--font-display)",
                        }}
                    >
                        {portfolioXirr == null ? "—" : pct(portfolioXirr)}
                    </strong>
                </div>
                <div className="metric-card" style={{ padding: "14px 18px" }}>
                    <p style={{ margin: "0 0 4px", fontSize: "0.78rem", color: "var(--muted)", fontWeight: 600 }}>
                        NIFTY BENCHMARK
                    </p>
                    <strong
                        style={{
                            fontSize: "1.6rem",
                            color: "var(--neutral)",
                            fontFamily: "var(--font-display)",
                        }}
                    >
                        {benchmarkReturn == null ? "—" : pct(benchmarkReturn)}
                    </strong>
                </div>
            </div>

            <div style={{ display: "flex", flexDirection: "column", gap: "14px" }}>
                {values.map((item) => {
                    const barWidth = `${(Math.abs(item.value) / maxAbs) * 100}%`;
                    const isPositive = item.value >= 0;
                    const barColor = isPositive ? item.positiveColor : item.negativeColor;
                    return (
                        <div key={item.key}>
                            <div
                                style={{
                                    display: "flex",
                                    justifyContent: "space-between",
                                    marginBottom: "4px",
                                }}
                            >
                                <span
                                    style={{
                                        fontWeight: 600,
                                        fontSize: "0.88rem",
                                        color: "var(--text)",
                                    }}
                                >
                                    {item.label}
                                </span>
                                <span
                                    style={{
                                        fontWeight: 700,
                                        fontSize: "0.88rem",
                                        color: isPositive ? "var(--good)" : "var(--critical)",
                                        fontFamily: "monospace",
                                    }}
                                >
                                    {pct(item.value)}
                                </span>
                            </div>
                            <div
                                style={{
                                    height: "10px",
                                    borderRadius: "5px",
                                    background: "var(--bg-strong)",
                                    overflow: "hidden",
                                }}
                            >
                                <div
                                    style={{
                                        width: barWidth,
                                        height: "100%",
                                        background: barColor,
                                        borderRadius: "5px",
                                        transition: "width 0.5s ease",
                                    }}
                                />
                            </div>
                            <p style={{ margin: "3px 0 0", fontSize: "0.74rem", color: "var(--muted)" }}>
                                {item.description}
                            </p>
                        </div>
                    );
                })}
            </div>
        </div>
    );
}
