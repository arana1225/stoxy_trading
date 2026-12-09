"use client";

import { useEffect, useState } from "react";

import { ConcentrationWarnings } from "@/components/portfolio/ConcentrationWarnings";
import { PortfolioHealthPanel } from "@/components/portfolio/PortfolioHealthPanel";
import { StaleDataBanner } from "@/components/shared/StaleDataBanner";
import { DisclaimerFooter } from "@/components/shared/DisclaimerFooter";
import { useAuth } from "@/lib/auth-context";
import { fetchPortfolioHealth } from "@/lib/api";
import type { PortfolioHealthResponse } from "@/lib/types";

export default function HealthPage() {
    const { effectiveTier } = useAuth();
    const isPro = effectiveTier === "pro" || effectiveTier === "pro+";

    const [data, setData] = useState<PortfolioHealthResponse | null>(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);
    const [brokerDown, setBrokerDown] = useState(false);

    useEffect(() => {
        fetchPortfolioHealth()
            .then(setData)
            .catch((err: unknown) => {
                const msg = err instanceof Error ? err.message : String(err);
                if (msg.includes("401") || msg.includes("403")) {
                    setError("Sign in to view your portfolio health.");
                } else if (msg.includes("token_expired")) {
                    setBrokerDown(true);
                    setError(null);
                } else if (msg.includes("503")) {
                    setBrokerDown(true);
                    setError(null);
                } else {
                    setError("Failed to load portfolio health. Please try again.");
                }
            })
            .finally(() => setLoading(false));
    }, []);

    const hasNoHoldings = data?.status === "no_holdings";

    return (
        <main className="page-shell">
            {/* Hero */}
            <div className="hero">
                <p className="eyebrow">Portfolio</p>
                <h1>Portfolio Health</h1>
                <p
                    className="hero-copy"
                    style={{ maxWidth: 600, marginTop: 10, lineHeight: 1.6 }}
                >
                    Risk decomposition of your live holdings — NIFTY beta, sector mix,
                    market-cap exposure, and concentration warnings.
                </p>
            </div>

            {/* Broker down banner (token expired or 5xx) */}
            {brokerDown && (
                <div style={{ maxWidth: 860 }}>
                    <StaleDataBanner visible reason="broker" reconnectHref="/connect" />
                </div>
            )}

            {loading && (
                <div className="panel" style={{ maxWidth: 860 }}>
                    <p style={{ color: "var(--muted)", fontSize: "0.85rem" }}>
                        Loading portfolio health…
                    </p>
                </div>
            )}

            {error && (
                <div className="panel" style={{ maxWidth: 860 }}>
                    <p role="alert" style={{ color: "var(--critical)", fontSize: "0.88rem" }}>
                        {error}
                    </p>
                </div>
            )}

            {hasNoHoldings && !loading && (
                <div className="panel" style={{ maxWidth: 860 }}>
                    <p style={{ color: "var(--muted)", fontSize: "0.88rem" }}>
                        No holdings found. Connect your Zerodha account on the{" "}
                        <a
                            href="/connect"
                            style={{ color: "var(--text)", textDecoration: "underline" }}
                        >
                            Portfolio
                        </a>{" "}
                        page to see your health breakdown.
                    </p>
                </div>
            )}

            {data && !hasNoHoldings && !loading && (
                <>
                    {/* Concentration warnings */}
                    <div className="panel" style={{ maxWidth: 860 }}>
                        <div className="panel-header">
                            <div>
                                <h2 style={{ margin: 0 }}>Concentration warnings</h2>
                                <p
                                    className="panel-subtitle"
                                    style={{ margin: "6px 0 0", fontSize: "0.88rem" }}
                                >
                                    Flags for single-stock, sector, and portfolio-level concentration.
                                </p>
                            </div>
                            <span
                                style={{
                                    fontSize: "0.75rem",
                                    fontWeight: 600,
                                    color: data.concentration_warnings.length > 0
                                        ? "var(--critical)"
                                        : "var(--good)",
                                    padding: "4px 10px",
                                    borderRadius: 8,
                                    background: data.concentration_warnings.length > 0
                                        ? "rgba(186,60,28,0.10)"
                                        : "rgba(31,143,97,0.10)",
                                    border: `1px solid ${data.concentration_warnings.length > 0
                                        ? "rgba(186,60,28,0.25)"
                                        : "rgba(31,143,97,0.25)"}`,
                                    whiteSpace: "nowrap",
                                    alignSelf: "center",
                                }}
                            >
                                {data.concentration_warnings.length === 0
                                    ? "All clear"
                                    : `${data.concentration_warnings.length} warning${data.concentration_warnings.length !== 1 ? "s" : ""}`}
                            </span>
                        </div>
                        <ConcentrationWarnings
                            warnings={data.concentration_warnings}
                            isPro={isPro}
                        />
                    </div>

                    {/* Full decomposition */}
                    <div className="panel" style={{ maxWidth: 860 }}>
                        <div className="panel-header">
                            <div>
                                <h2 style={{ margin: 0 }}>Risk breakdown</h2>
                                <p
                                    className="panel-subtitle"
                                    style={{ margin: "6px 0 0", fontSize: "0.88rem" }}
                                >
                                    Beta, volatility, and factor sensitivities for each position.
                                </p>
                            </div>
                        </div>
                        <PortfolioHealthPanel data={data} />
                    </div>
                </>
            )}

            {/* Disclaimer */}
            <DisclaimerFooter suffix="VaR estimates use a diagonal covariance approximation — actual risk may be higher in correlated drawdowns." />
        </main>
    );
}
