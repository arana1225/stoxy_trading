"use client";

import { useEffect, useState } from "react";

import { Panel } from "@/components/panel";
import { fetchTargetedPredictions } from "@/lib/api";
import type { TargetedHorizonResult, TargetedPredictionsResponse } from "@/lib/types";

const HORIZON_LABELS: Record<number, string> = {
    1: "1-day",
    5: "1-week",
    21: "1-month",
    63: "3-month",
};

function signalTone(signal?: string | null): string {
    if (!signal) return "neutral";
    if (signal === "OUTPERFORM") return "good";
    if (signal === "UNDERPERFORM") return "critical";
    return "neutral";
}

function strengthLabel(strength?: string | null): string {
    if (!strength) return "";
    return strength.charAt(0).toUpperCase() + strength.slice(1);
}

function SignalCard({ result }: { result: TargetedHorizonResult }) {
    const horizon = HORIZON_LABELS[result.horizon] ?? `${result.horizon}d`;
    const tone = signalTone(result.signal);
    const pct = result.predicted_value_pct;
    const targetLabel = result.target_type === "excess_return" ? "excess return" : "vol-adj return";

    if (result.no_trade) {
        return (
            <div className="signal-card signal-card-no-trade">
                <div className="signal-card-header">
                    <span className="signal-horizon">{horizon}</span>
                    <span className="signal-target-type">{targetLabel}</span>
                </div>
                <div className="signal-no-trade">NO TRADE</div>
                <p className="signal-reason">{result.no_trade_reason ?? "No ready model"}</p>
            </div>
        );
    }

    return (
        <div className={`signal-card signal-card-active signal-card-${tone}`}>
            <div className="signal-card-header">
                <span className="signal-horizon">{horizon}</span>
                <span className="signal-target-type">{targetLabel}</span>
            </div>
            <div className={`signal-value signal-${tone}`}>{result.signal}</div>
            {pct != null ? (
                <div className="signal-pct">{pct >= 0 ? "+" : ""}{pct.toFixed(2)}%</div>
            ) : null}
            {result.signal_strength ? (
                <div className="signal-strength">{strengthLabel(result.signal_strength)} conviction</div>
            ) : null}
            <div className="signal-meta-row">
                {result.model_version != null ? <span>v{result.model_version}</span> : null}
                {result.fit_status ? <span>{result.fit_status}</span> : null}
            </div>
        </div>
    );
}

function SymbolBlock({ symbol, predictions }: { symbol: string; predictions: TargetedHorizonResult[] }) {
    const ready = predictions.filter((p) => !p.no_trade);
    return (
        <div className="predictions-symbol-block">
            <div className="predictions-symbol-header">
                <strong>{symbol}</strong>
                <span className="predictions-ready-count">{ready.length}/{predictions.length} signals</span>
            </div>
            <div className="predictions-cards-grid">
                {predictions.map((p, i) => (
                    <SignalCard key={i} result={p} />
                ))}
            </div>
        </div>
    );
}

type PredictionsPanelProps = {
    symbols: string[];
};

export function PredictionsPanel({ symbols }: PredictionsPanelProps) {
    const [selected, setSelected] = useState<string>(symbols[0] ?? "");
    const [data, setData] = useState<TargetedPredictionsResponse | null>(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        if (!selected) return;
        let cancelled = false;
        setLoading(true);
        setError(null);
        fetchTargetedPredictions(selected)
            .then((d) => { if (!cancelled) { setData(d); setLoading(false); } })
            .catch((e) => { if (!cancelled) { setError(e?.message ?? "Failed to load predictions"); setLoading(false); } });
        return () => { cancelled = true; };
    }, [selected]);

    if (!symbols.length) {
        return (
            <Panel title="Targeted ML Predictions" subtitle="Pro+ · Calibrated ML signals where governance gates pass.">
                <div className="empty-state">No symbols in universe.</div>
            </Panel>
        );
    }

    return (
        <Panel
            title="Targeted ML Predictions"
            subtitle="Pro+ · Excess return vs NIFTY and vol-adjusted return signals. Only READY cells from walk-forward governance."
        >
            <div className="predictions-sym-selector">
                {symbols.map((s) => (
                    <button
                        key={s}
                        className={`sym-chip ${selected === s ? "sym-chip-active" : ""}`}
                        onClick={() => setSelected(s)}
                    >
                        {s}
                    </button>
                ))}
            </div>

            {loading ? <div className="empty-state">Loading predictions for {selected}…</div> : null}
            {error ? <div className="error-banner">{error}</div> : null}

            {data && !loading ? (
                <SymbolBlock
                    symbol={data.symbol}
                    predictions={
                        Array.isArray(data.predictions)
                            ? data.predictions
                            : Object.entries(data.predictions as Record<string, Record<string, TargetedHorizonResult>>).flatMap(
                                ([targetType, byHorizon]) =>
                                    Object.entries(byHorizon).map(([horizon, result]) => ({
                                        ...result,
                                        target_type: targetType,
                                        horizon: Number(horizon),
                                    }))
                            )
                    }
                />
            ) : null}
        </Panel>
    );
}
