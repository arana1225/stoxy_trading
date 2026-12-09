"use client";

import { useEffect, useState } from "react";

import { Panel } from "@/components/panel";
import { fetchCoverageMap } from "@/lib/api";
import type { CoverageCell, CoverageMapResponse, CoverageStatus } from "@/lib/types";

const HORIZON_LABELS: Record<number, string> = {
    1: "1d",
    5: "1w",
    21: "1m",
    63: "3m",
};

function cellTone(status: CoverageStatus): string {
    if (status === "READY") return "coverage-ready";
    if (status === "EXPERIMENTAL") return "coverage-experimental";
    return "coverage-no-model";
}

function CoverageCell({ cell, symbol, horizon, targetType }: {
    cell: CoverageCell;
    symbol: string;
    horizon: number;
    targetType: string;
}) {
    const label = HORIZON_LABELS[horizon] ?? `${horizon}d`;
    const tone = cellTone(cell.status);
    const rmseRatio =
        cell.test_rmse != null && cell.zero_pred_rmse != null && cell.zero_pred_rmse > 0
            ? cell.test_rmse / cell.zero_pred_rmse
            : null;

    return (
        <div className={`coverage-cell ${tone}`} title={`${symbol} ${label} (${targetType})`}>
            <span className="coverage-cell-status">{cell.status}</span>
            {cell.status === "READY" && rmseRatio != null ? (
                <span className="coverage-cell-meta">rmse {rmseRatio.toFixed(2)}×</span>
            ) : null}
            {cell.model_version != null ? (
                <span className="coverage-cell-meta">v{cell.model_version}</span>
            ) : null}
        </div>
    );
}

function SummaryChips({ summary }: { summary: CoverageMapResponse["summary"] }) {
    return (
        <div className="coverage-summary">
            <span className="chip chip-ready">{summary.ready} READY</span>
            <span className="chip chip-experimental">{summary.experimental} EXPERIMENTAL</span>
            <span className="chip chip-no-model">{summary.no_model} NO_MODEL</span>
            <span className="chip chip-neutral">{summary.ready_pct.toFixed(0)}% ready coverage</span>
        </div>
    );
}

// Shape returned by GET /targeted/coverage
type CoverageApiResponse = {
    generated_at: string | null;
    total_cells: number;
    ready: number;
    experimental: number;
    no_model: number;
    ready_pct: number;
    cells: Array<{
        symbol: string;
        horizon: number;
        target_type: string;
        status: CoverageStatus;
        version?: number | null;
        test_rmse?: number | null;
        zero_pred_rmse?: number | null;
        fit_status?: string | null;
        last_updated?: string | null;
    }>;
};

export function CoverageMapPanel() {
    const [data, setData] = useState<CoverageApiResponse | null>(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        let cancelled = false;
        fetchCoverageMap()
            .then((d) => { if (!cancelled) { setData(d as unknown as CoverageApiResponse); setLoading(false); } })
            .catch((e) => { if (!cancelled) { setError(e?.message ?? "Failed to load coverage map"); setLoading(false); } });
        return () => { cancelled = true; };
    }, []);

    // Derive dimension arrays from the flat cells list
    const symbols = data ? [...new Set(data.cells.map((c) => c.symbol))].sort() : [];
    const horizons = data ? [...new Set(data.cells.map((c) => c.horizon))].sort((a, b) => a - b) : [];
    const targetTypes = data ? [...new Set(data.cells.map((c) => c.target_type))].sort() : [];

    // Build lookup: symbol -> horizon -> target_type -> cell
    type CellItem = NonNullable<typeof data>["cells"][0];
    const cellMap = new Map<string, CellItem>();
    if (data) {
        for (const c of data.cells) {
            cellMap.set(`${c.symbol}|${c.horizon}|${c.target_type}`, c);
        }
    }

    return (
        <Panel
            title="ML Coverage Map"
            subtitle="Per (symbol × horizon × target-type) status from the governance gate. Only READY cells serve live predictions."
        >
            {loading ? <div className="empty-state">Loading coverage map…</div> : null}
            {error ? <div className="error-banner">{error}</div> : null}
            {data ? (
                <>
                    <div className="coverage-summary">
                        <span className="chip chip-ready">{data.ready} READY</span>
                        <span className="chip chip-experimental">{data.experimental} EXPERIMENTAL</span>
                        <span className="chip chip-no-model">{data.no_model} NO_MODEL</span>
                        <span className="chip chip-neutral">{data.ready_pct.toFixed(0)}% ready coverage</span>
                    </div>
                    {symbols.length === 0 ? (
                        <div className="empty-state">No coverage data yet — train Phase 5 models first.</div>
                    ) : (
                        <div className="table-wrap">
                            <table className="coverage-table">
                                <thead>
                                    <tr>
                                        <th>Symbol</th>
                                        {horizons.flatMap((h) =>
                                            targetTypes.map((tt) => (
                                                <th key={`${h}-${tt}`}>
                                                    {HORIZON_LABELS[h] ?? `${h}d`}
                                                    <div className="table-meta">{tt === "excess_return" ? "excess" : "vol-adj"}</div>
                                                </th>
                                            ))
                                        )}
                                    </tr>
                                </thead>
                                <tbody>
                                    {symbols.map((sym) => (
                                        <tr key={sym}>
                                            <td><strong>{sym}</strong></td>
                                            {horizons.flatMap((h) =>
                                                targetTypes.map((tt) => {
                                                    const cell = cellMap.get(`${sym}|${h}|${tt}`);
                                                    if (!cell) {
                                                        return (
                                                            <td key={`${h}-${tt}`}>
                                                                <div className="coverage-cell coverage-no-model">
                                                                    <span className="coverage-cell-status">NO_MODEL</span>
                                                                </div>
                                                            </td>
                                                        );
                                                    }
                                                    return (
                                                        <td key={`${h}-${tt}`}>
                                                            <CoverageCell
                                                                cell={{ status: cell.status, model_version: cell.version, test_rmse: cell.test_rmse, zero_pred_rmse: cell.zero_pred_rmse, fit_status: cell.fit_status }}
                                                                symbol={sym}
                                                                horizon={h}
                                                                targetType={tt}
                                                            />
                                                        </td>
                                                    );
                                                })
                                            )}
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </div>
                    )}
                </>
            ) : null}
        </Panel>
    );
}
