"use client";

import { useEffect, useState } from "react";

import { AlertsPanel } from "@/components/alerts-panel";
import { ChartsSection } from "@/components/charts-section";
import { CoverageMapPanel } from "@/components/coverage-map-panel";
import { FiltersBar } from "@/components/filters-bar";
import { LogsPanel } from "@/components/logs-panel";
import { OverviewCards } from "@/components/overview-cards";
import { Panel } from "@/components/panel";
import { PredictionsPanel } from "@/components/predictions-panel";
import { RegimePanel } from "@/components/regime-panel";
import { ScenariosPanel } from "@/components/scenarios-panel";
import { StockRankingsPanel } from "@/components/stock-rankings-panel";
import { fetchDashboardData } from "@/lib/api";
import type { DashboardFilters, DashboardPayload, FiltersResponse } from "@/lib/types";

const MVP_SYMBOLS = [
    "HDFCBANK", "RELIANCE", "TCS", "ICICIBANK", "INFY",
    "BHARTIARTL", "SBIN", "BAJFINANCE", "AXISBANK", "HCLTECH",
];

const emptyFilterOptions: FiltersResponse = {
    symbols: [],
    horizons: [],
    date_bounds: {
        min_prediction_date: null,
        max_prediction_date: null,
        min_target_date: null,
        max_target_date: null,
    },
};

export function DashboardShell() {
    const [filters, setFilters] = useState<DashboardFilters>({});
    const [data, setData] = useState<DashboardPayload | null>(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        let cancelled = false;

        async function load() {
            setLoading(true);
            setError(null);

            try {
                const payload = await fetchDashboardData(filters);
                if (!cancelled) {
                    setData(payload);
                }
            } catch (loadError) {
                if (!cancelled) {
                    setError(loadError instanceof Error ? loadError.message : "Failed to load dashboard data.");
                }
            } finally {
                if (!cancelled) {
                    setLoading(false);
                }
            }
        }

        load();
        return () => {
            cancelled = true;
        };
    }, [filters]);

    const filterOptions = data?.filterOptions || emptyFilterOptions;

    return (
        <main className="page-shell">
            <section className="hero">
                <div>
                    <p className="eyebrow">STOXY Dashboard</p>
                    <h1>Decision intelligence for model trust, failure detection, and retraining pressure.</h1>
                    <p className="hero-copy">
                        Read-only analytics over SQLite. No duplicated pipeline logic. Every signal below is derived from stored evaluation data.
                    </p>
                </div>
            </section>

            <Panel title="Filters" subtitle="Scope the dashboard by symbol, horizon, and date range.">
                <FiltersBar options={filterOptions} value={filters} onChange={setFilters} />
            </Panel>

            {loading ? <div className="empty-state">Loading dashboard intelligence...</div> : null}
            {error ? <div className="error-banner">{error}</div> : null}

            {data ? (
                <div className="dashboard-stack">
                    <StockRankingsPanel rankings={data.stockRankings} />
                    <OverviewCards overview={data.overview} />
                    <ChartsSection overview={data.overview} calibration={data.calibration} />
                    <div className="two-column-grid">
                        <AlertsPanel failures={data.failures} />
                        <LogsPanel logs={data.logs} />
                    </div>
                    <RegimePanel regime={data.regime} diagnosis={data.diagnosis} />
                    <ScenariosPanel symbols={MVP_SYMBOLS} />
                    <PredictionsPanel symbols={MVP_SYMBOLS} />
                    <CoverageMapPanel />
                </div>
            ) : null}
        </main>
    );
}