"use client";

import { useEffect, useState } from "react";

import { ScenarioSimulator } from "@/components/scenarios/ScenarioSimulator";
import type { PortfolioScenarioData } from "@/components/scenarios/ScenarioSimulator";
import { DisclaimerFooter } from "@/components/shared/DisclaimerFooter";
import { fetchPortfolioScenario } from "@/lib/api";

export default function ScenariosPage() {
    const [data, setData] = useState<PortfolioScenarioData | null>(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);
    const [horizon, setHorizon] = useState(21);

    const load = async (h: number) => {
        setLoading(true);
        try {
            const result = await fetchPortfolioScenario(h);
            setData(result as PortfolioScenarioData);
            setError(null);
        } catch {
            setError("Failed to load portfolio scenarios.");
        } finally {
            setLoading(false);
        }
    };

    useEffect(() => {
        load(horizon);
    }, []);

    const handleChangeHorizon = (h: number) => {
        setHorizon(h);
        load(h);
    };

    return (
        <main className="page-shell">
            <div className="hero">
                <p className="eyebrow">Scenarios</p>
                <h1>Portfolio Scenario Simulator</h1>
                <p className="hero-copy">
                    Calibrated quantile bands aggregated across your live holdings.
                    Probability of portfolio gain or loss over your chosen horizon — not point predictions.
                </p>
            </div>

            {loading ? (
                <div className="panel" style={{ padding: 32, textAlign: "center" }}>
                    <p style={{ color: "var(--muted)" }}>Building portfolio scenario…</p>
                </div>
            ) : error ? (
                <div className="panel error-banner" style={{ padding: 24 }}>{error}</div>
            ) : data ? (
                <section className="panel" style={{ maxWidth: 760 }}>
                    <ScenarioSimulator
                        data={data}
                        horizon={horizon}
                        onChangeHorizon={handleChangeHorizon}
                    />
                </section>
            ) : null}

            <DisclaimerFooter suffix="Portfolio scenario bands are probabilistic estimates using value-weighted quantile regression. Not investment advice. Past signal calibration does not guarantee future accuracy." />
        </main>
    );
}
