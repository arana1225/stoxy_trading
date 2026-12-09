"use client";

import { useEffect, useState } from "react";

import { Panel } from "@/components/panel";
import { fetchScenarios } from "@/lib/api";
import type { ScenarioHorizon, ScenariosAllResponse } from "@/lib/types";

const HORIZON_LABELS: Record<number, string> = {
    1: "1-day",
    5: "1-week",
    21: "1-month",
    63: "3-month",
};

function labelTone(label?: string | null): string {
    if (!label) return "neutral";
    const l = label.toLowerCase();
    if (l.includes("bull") || l.includes("strong up")) return "good";
    if (l.includes("bear") || l.includes("strong down")) return "critical";
    if (l.includes("cautious") || l.includes("down")) return "warning";
    return "neutral";
}

function fmtPct(v?: number | null, decimals = 1): string {
    if (v == null) return "—";
    return `${v >= 0 ? "+" : ""}${v.toFixed(decimals)}%`;
}

function fmtProb(v?: number | null): string {
    if (v == null) return "—";
    return `${(v * 100).toFixed(0)}%`;
}

function ScenarioCard({ s }: { s: ScenarioHorizon }) {
    const label = HORIZON_LABELS[s.horizon] ?? `${s.horizon}d`;
    const tone = labelTone(s.scenario_label);

    if (s.no_model || s.error) {
        return (
            <div className="scenario-card scenario-card-empty">
                <div className="scenario-horizon">{label}</div>
                <div className="scenario-no-model">NO MODEL</div>
                {s.error ? <p className="scenario-reason">{s.error}</p> : null}
            </div>
        );
    }

    return (
        <div className={`scenario-card scenario-card-${tone}`}>
            <div className="scenario-horizon">{label}</div>

            {s.scenario_label ? (
                <div className={`scenario-label scenario-label-${tone}`}>{s.scenario_label}</div>
            ) : null}

            <div className="scenario-bands">
                <div className="scenario-band-row">
                    <span>80% band</span>
                    <span>{fmtPct(s.band_80_low_pct)} → {fmtPct(s.band_80_high_pct)}</span>
                </div>
                <div className="scenario-band-row scenario-band-inner">
                    <span>50% band</span>
                    <span>{fmtPct(s.band_50_low_pct)} → {fmtPct(s.band_50_high_pct)}</span>
                </div>
                <div className="scenario-band-row">
                    <span>Median</span>
                    <span className="scenario-median">{fmtPct(s.band_50_low_pct != null && s.band_50_high_pct != null
                        ? (s.band_50_low_pct + s.band_50_high_pct) / 2 : null)}</span>
                </div>
            </div>

            <div className="scenario-probs">
                <div className="scenario-prob-row">
                    <span>P(gain &gt; 2%)</span>
                    <span className="prob-good">{fmtProb(s.p_gain_2pct)}</span>
                </div>
                <div className="scenario-prob-row">
                    <span>P(loss &gt; 2%)</span>
                    <span className="prob-bad">{fmtProb(s.p_loss_2pct)}</span>
                </div>
            </div>

            {s.model_version != null ? (
                <div className="scenario-meta">model v{s.model_version}</div>
            ) : null}
        </div>
    );
}

type ScenariosPanelProps = {
    symbols: string[];
};

export function ScenariosPanel({ symbols }: ScenariosPanelProps) {
    const [selected, setSelected] = useState<string>(symbols[0] ?? "");
    const [data, setData] = useState<ScenariosAllResponse | null>(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        if (!selected) return;
        let cancelled = false;
        setLoading(true);
        setError(null);
        fetchScenarios(selected)
            .then((d) => { if (!cancelled) { setData(d); setLoading(false); } })
            .catch((e) => { if (!cancelled) { setError(e?.message ?? "Failed to load scenarios"); setLoading(false); } });
        return () => { cancelled = true; };
    }, [selected]);

    if (!symbols.length) {
        return (
            <Panel title="Probabilistic Scenarios" subtitle="Pro · Quantile return bands calibrated on holdout data.">
                <div className="empty-state">No symbols in universe.</div>
            </Panel>
        );
    }

    return (
        <Panel
            title="Probabilistic Scenarios"
            subtitle="Pro · q10/q25/q50/q75/q90 return quantiles across horizons. 70% band must contain realized returns ~70% of the time."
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

            {loading ? <div className="empty-state">Loading scenarios for {selected}…</div> : null}
            {error ? <div className="error-banner">{error}</div> : null}

            {data && !loading ? (
                <div className="scenarios-grid">
                    {(Array.isArray(data.horizons)
                        ? data.horizons
                        : Object.values(data.horizons as Record<string, ScenarioHorizon>)
                    ).map((s) => (
                        <ScenarioCard key={s.horizon} s={s} />
                    ))}
                </div>
            ) : null}
        </Panel>
    );
}
