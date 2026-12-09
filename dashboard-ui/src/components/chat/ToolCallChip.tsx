import type { ToolCallSummary } from "@/lib/types";

const TOOL_LABELS: Record<string, string> = {
    get_symbol_digest: "Symbol Digest",
    get_predictions: "ML Predictions",
    get_strategy_signals: "Strategy Signals",
    get_regime: "Market Regime",
    get_holdings: "Holdings",
    get_trade_history: "Trade History",
    get_behavioral_model: "Behavioral Model",
    get_portfolio_decomposition: "Portfolio Decomposition",
};

type Props = {
    calls: ToolCallSummary[];
};

export function ToolCallChip({ calls }: Props) {
    if (!calls || calls.length === 0) return null;

    return (
        <div
            style={{
                display: "flex",
                flexWrap: "wrap",
                gap: "6px",
                marginTop: "10px",
            }}
        >
            <span
                style={{
                    fontSize: "0.7rem",
                    color: "var(--muted)",
                    fontWeight: 600,
                    alignSelf: "center",
                    letterSpacing: "0.04em",
                    textTransform: "uppercase",
                }}
            >
                Sources:
            </span>
            {calls.map((c, i) => (
                <span
                    key={i}
                    title={`${c.name}: ${c.result_preview}`}
                    style={{
                        padding: "2px 8px",
                        borderRadius: "999px",
                        border: "1px solid var(--panel-border)",
                        background: "rgba(102,71,42,0.06)",
                        fontSize: "0.72rem",
                        color: "var(--muted)",
                        cursor: "default",
                        whiteSpace: "nowrap",
                    }}
                >
                    {TOOL_LABELS[c.name] ?? c.name}
                </span>
            ))}
        </div>
    );
}
