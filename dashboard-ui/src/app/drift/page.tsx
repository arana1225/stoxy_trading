"use client";

import { useEffect, useState } from "react";
import { fetchDriftAlerts, ackDriftAlert } from "@/lib/api";
import { DisclaimerFooter } from "@/components/shared/DisclaimerFooter";

type DriftMetricDetail = {
    label: string;
    purchase: number | null;
    current: number | null;
    pct_change: number | null;
    flagged: boolean;
    direction?: string;
    reason?: string;
};

type DriftAlert = {
    id: number;
    symbol: string;
    drift_score: number;
    drift_metrics: Record<string, DriftMetricDetail>;
    summary: string;
    alert_date: string;
    acknowledged: boolean;
};

type DriftResponse = {
    alerts: DriftAlert[];
    generated_at: string;
    cached: boolean;
};

function scoreLabel(score: number): string {
    if (score >= 0.6) return "High Drift";
    if (score >= 0.35) return "Moderate Drift";
    return "Low Drift";
}

function scoreClass(score: number): string {
    if (score >= 0.6) return "drift-score--high";
    if (score >= 0.35) return "drift-score--moderate";
    return "drift-score--low";
}

function fmt(v: number | null): string {
    if (v === null || v === undefined) return "—";
    return v.toLocaleString("en-IN", { maximumFractionDigits: 2 });
}

function fmtPct(v: number | null): string {
    if (v === null) return "—";
    return `${v >= 0 ? "+" : ""}${v.toFixed(1)}%`;
}

function MetricRow({ name, detail }: { name: string; detail: DriftMetricDetail }) {
    if (!detail.flagged) return null;
    return (
        <div className="drift-metric-row">
            <span className="drift-metric-label">{detail.label}</span>
            <span className="drift-metric-values">
                <span className="drift-metric-old">{fmt(detail.purchase)}</span>
                <span className="drift-metric-arrow">→</span>
                <span className="drift-metric-new">{fmt(detail.current)}</span>
            </span>
            <span className={`drift-metric-change ${(detail.pct_change ?? 0) < 0 ? "drift-metric-change--neg" : "drift-metric-change--pos"}`}>
                {fmtPct(detail.pct_change)}
            </span>
        </div>
    );
}

function AlertCard({ alert, onAck }: { alert: DriftAlert; onAck: (id: number) => void }) {
    const [acking, setAcking] = useState(false);
    const flaggedMetrics = Object.entries(alert.drift_metrics).filter(([, d]) => d.flagged);

    async function handleAck() {
        setAcking(true);
        try {
            await ackDriftAlert(alert.id);
            onAck(alert.id);
        } finally {
            setAcking(false);
        }
    }

    return (
        <div className="drift-card">
            <div className="drift-card__header">
                <div className="drift-card__symbol-row">
                    <span className="drift-card__symbol">{alert.symbol}</span>
                    <span className={`drift-score ${scoreClass(alert.drift_score)}`}>
                        {scoreLabel(alert.drift_score)} · {(alert.drift_score * 100).toFixed(0)}%
                    </span>
                </div>
                <p className="drift-card__summary">{alert.summary}</p>
            </div>

            {flaggedMetrics.length > 0 && (
                <div className="drift-metrics-table">
                    <div className="drift-metrics-header">
                        <span>Metric</span>
                        <span>At Purchase → Now</span>
                        <span>Change</span>
                    </div>
                    {flaggedMetrics.map(([name, detail]) => (
                        <MetricRow key={name} name={name} detail={detail} />
                    ))}
                </div>
            )}

            <div className="drift-card__footer">
                <span className="drift-card__date">{alert.alert_date}</span>
                <button
                    className="drift-ack-btn"
                    onClick={handleAck}
                    disabled={acking}
                >
                    {acking ? "Marking…" : "Acknowledge"}
                </button>
            </div>
        </div>
    );
}

export default function DriftPage() {
    const [data, setData] = useState<DriftResponse | null>(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);

    function load(forceRefresh = false) {
        setLoading(true);
        fetchDriftAlerts(forceRefresh)
            .then(d => setData(d as DriftResponse))
            .catch(() => setError("Failed to load drift alerts."))
            .finally(() => setLoading(false));
    }

    useEffect(() => { load(); }, []);

    function handleAck(id: number) {
        setData(prev => prev
            ? { ...prev, alerts: prev.alerts.filter(a => a.id !== id) }
            : prev
        );
    }

    return (
        <main className="page-shell">
            <div className="hero">
                <p className="eyebrow">Thesis Drift</p>
                <h1>Holding Thesis Alerts</h1>
                <p className="hero-copy">
                    Compares key fundamentals at the time of your purchase against current values.
                    Flags material changes so you can revisit whether the original thesis still holds.
                </p>
            </div>

            {loading ? (
                <div className="panel" style={{ padding: 32, textAlign: "center" }}>
                    <p style={{ color: "var(--muted)" }}>Analysing your holdings…</p>
                </div>
            ) : error ? (
                <div className="panel error-banner" style={{ padding: 24 }}>{error}</div>
            ) : data && (
                <>
                    <div className="drift-toolbar">
                        <span style={{ color: "var(--muted)", fontSize: "0.82rem" }}>
                            {data.alerts.length} alert{data.alerts.length !== 1 ? "s" : ""}
                            {data.cached ? " (cached)" : ""}
                        </span>
                        <button
                            className="drift-refresh-btn"
                            onClick={() => load(true)}
                        >
                            Refresh
                        </button>
                    </div>

                    {data.alerts.length === 0 ? (
                        <div className="panel" style={{ padding: 32, textAlign: "center", color: "var(--muted)" }}>
                            No material thesis drift detected in your current holdings.
                        </div>
                    ) : (
                        <div className="drift-alerts-list">
                            {data.alerts
                                .sort((a, b) => b.drift_score - a.drift_score)
                                .map(alert => (
                                    <AlertCard key={alert.id} alert={alert} onAck={handleAck} />
                                ))}
                        </div>
                    )}
                </>
            )}

            <DisclaimerFooter suffix="Thesis drift analysis is informational only. Changes in fundamentals do not constitute a recommendation to buy or sell. Stoxy is not a SEBI-registered adviser." />
        </main>
    );
}
