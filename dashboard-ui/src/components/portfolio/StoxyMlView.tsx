"use client";
import type { TargetedPredictionsResponse } from "@/lib/types";

// predictions shape from /targeted/{symbol}:
//   { excess_return: { t1: {...}, t5: {...}, t21: {...}, t63: {...} }, vol_adj_return: { ... } }
// Each cell: { status, no_trade, reason? } | { status:"READY", no_trade:false, predicted_excess_return_pct, ... }

type Cell = Record<string, unknown>;

type Props = {
    data: TargetedPredictionsResponse | null;
    tier: string;
};

const HORIZON_LABELS: Record<string, string> = {
    t1: "1-day", t5: "5-day", t21: "21-day", t63: "63-day",
};

export function StoxyMlView({ data, tier }: Props) {
    if (tier !== "pro+") return null;

    const predictions = (data?.predictions ?? {}) as Record<string, Record<string, Cell>>;
    const excessByHorizon = predictions["excess_return"] ?? {};

    // Ready cells: status=READY and no_trade=false
    const readyHorizons = Object.entries(excessByHorizon)
        .filter(([, cell]) => !cell["no_trade"] && cell["status"] === "READY")
        .sort(([a], [b]) => {
            const order = ["t1", "t5", "t21", "t63"];
            return order.indexOf(a) - order.indexOf(b);
        });

    const hasAny = readyHorizons.length > 0;

    return (
        <section aria-label="Stoxy ML estimates">
            <div style={{ display: "flex", alignItems: "baseline", gap: 10, marginBottom: 12 }}>
                <h2 style={{ margin: 0 }}>Stoxy ML estimates</h2>
                <span style={{ fontSize: "0.68rem", fontWeight: 700, letterSpacing: "0.05em", textTransform: "uppercase", padding: "3px 9px", borderRadius: 999, background: "rgba(71,85,105,0.12)", border: "1px solid rgba(71,85,105,0.22)", color: "var(--muted)" }}>Pro+</span>
            </div>
            {!hasAny ? (
                <p style={{ fontSize: "0.88rem", color: "var(--muted)" }}>
                    No ML model currently passes governance gates for this stock. We show estimates only when walk-forward validation passes.
                </p>
            ) : (
                <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                    {readyHorizons.map(([hKey, cell]) => {
                        const pct = typeof cell["predicted_excess_return_pct"] === "number" ? cell["predicted_excess_return_pct"] : null;
                        const rmse = typeof cell["test_rmse"] === "number" ? (cell["test_rmse"] as number).toFixed(3) : "—";
                        const mv = cell["model_version"];
                        const sig = typeof cell["signal"] === "string" ? cell["signal"] : null;
                        const sigStr = typeof cell["signal_strength"] === "string" ? cell["signal_strength"] : null;
                        const label = HORIZON_LABELS[hKey] ?? hKey;
                        return (
                            <div key={hKey} style={{ padding: "12px 14px", borderRadius: 12, background: "var(--bg-strong)", border: "1px solid var(--panel-border)" }}>
                                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", flexWrap: "wrap", gap: 8 }}>
                                    <span style={{ fontSize: "0.82rem", fontWeight: 600 }}>{label} excess vs NIFTY</span>
                                    <span style={{ fontSize: "0.78rem", color: "var(--muted)" }}>
                                        model v{mv != null ? String(mv) : "—"} · RMSE {rmse}
                                    </span>
                                </div>
                                <p style={{ margin: "6px 0 4px", fontSize: "0.88rem" }}>
                                    Model estimate:{" "}
                                    <strong>
                                        {pct != null ? `${pct > 0 ? "+" : ""}${pct.toFixed(2)}%` : "—"}
                                    </strong>
                                    {sig && (
                                        <span style={{ marginLeft: 10, fontSize: "0.78rem", color: "var(--muted)" }}>
                                            {sig}{sigStr ? ` · ${sigStr}` : ""}
                                        </span>
                                    )}
                                </p>
                                <p style={{ margin: 0, fontSize: "0.74rem", color: "var(--muted)" }}>
                                    Statistical estimate of excess return vs NIFTY. Not investment advice. Outcome may differ materially.
                                </p>
                            </div>
                        );
                    })}
                </div>
            )}
        </section>
    );
}
