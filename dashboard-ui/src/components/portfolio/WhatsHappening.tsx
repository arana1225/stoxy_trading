"use client";

import { TrendingUp, TrendingDown, Activity, Award, Users, Briefcase } from "lucide-react";

type Props = {
    symbolName?: string;
    ltp: number | null;
    fiftyTwoHigh: number | null;
    fiftyTwoLow: number | null;
    stock3m: number | null;
    sector3m: number | null;
    sector: string | null;
    sectorRegime: string | null;
    rankPct: number | null;
    outperformingPeersCount: number;
    underperformingPeersCount: number;
    roe: number | null;
    roeMedian: number | null;
    pe: number | null;
    peMedian: number | null;
    debtEquity: number | null;
    debtEquityMedian: number | null;
};

type Observation = {
    icon: React.ReactNode;
    headline: string;
    detail?: string;
};

function inrShort(v: number): string {
    return `₹${v.toFixed(0)}`;
}

function buildPositionObservation({
    ltp,
    fiftyTwoHigh,
    fiftyTwoLow,
}: Pick<Props, "ltp" | "fiftyTwoHigh" | "fiftyTwoLow">): Observation | null {
    if (ltp == null || fiftyTwoHigh == null || fiftyTwoLow == null || fiftyTwoHigh <= fiftyTwoLow) {
        return null;
    }
    const range = fiftyTwoHigh - fiftyTwoLow;
    const positionInRange = (ltp - fiftyTwoLow) / range;
    const pctFromHigh = ((fiftyTwoHigh - ltp) / fiftyTwoHigh) * 100;
    const pctFromLow = ((ltp - fiftyTwoLow) / fiftyTwoLow) * 100;

    if (positionInRange >= 0.9) {
        return {
            icon: <TrendingUp size={14} />,
            headline: "Trading near its 52-week high",
            detail: `Only ${pctFromHigh.toFixed(1)}% below the ${inrShort(fiftyTwoHigh)} peak.`,
        };
    }
    if (positionInRange <= 0.1) {
        return {
            icon: <TrendingDown size={14} />,
            headline: "Trading near its 52-week low",
            detail: `Just ${pctFromLow.toFixed(1)}% above the ${inrShort(fiftyTwoLow)} trough.`,
        };
    }
    if (positionInRange >= 0.6) {
        return {
            icon: <Activity size={14} />,
            headline: "In the upper part of its yearly range",
            detail: `Current ${inrShort(ltp)} sits in the ${inrShort(fiftyTwoLow)}–${inrShort(fiftyTwoHigh)} range.`,
        };
    }
    if (positionInRange <= 0.4) {
        return {
            icon: <Activity size={14} />,
            headline: "In the lower part of its yearly range",
            detail: `Current ${inrShort(ltp)} sits in the ${inrShort(fiftyTwoLow)}–${inrShort(fiftyTwoHigh)} range.`,
        };
    }
    return {
        icon: <Activity size={14} />,
        headline: "Mid-range vs the past year",
        detail: `Current ${inrShort(ltp)} sits between ${inrShort(fiftyTwoLow)} and ${inrShort(fiftyTwoHigh)}.`,
    };
}

function buildPeerObservation({
    sector,
    stock3m,
    sector3m,
    rankPct,
    outperformingPeersCount,
    underperformingPeersCount,
}: Pick<
    Props,
    "sector" | "stock3m" | "sector3m" | "rankPct" | "outperformingPeersCount" | "underperformingPeersCount"
>): Observation | null {
    if (stock3m == null || sector3m == null) return null;
    const delta = stock3m - sector3m;
    const sectorName = sector || "its sector";

    // Best in peer set
    if (rankPct != null && rankPct >= 95 && outperformingPeersCount === 0) {
        return {
            icon: <Award size={14} />,
            headline: `Top performer in ${sectorName} over 3 months`,
            detail: `Up ${stock3m.toFixed(1)}% while peer average is ${sector3m.toFixed(1)}%.`,
        };
    }
    if (delta >= 3) {
        return {
            icon: <TrendingUp size={14} />,
            headline: `Outpacing ${sectorName} over 3 months`,
            detail: `Stock ${stock3m >= 0 ? "+" : ""}${stock3m.toFixed(1)}% vs sector ${sector3m >= 0 ? "+" : ""}${sector3m.toFixed(1)}%.`,
        };
    }
    if (delta <= -3) {
        return {
            icon: <TrendingDown size={14} />,
            headline: `Lagging ${sectorName} over 3 months`,
            detail: `Stock ${stock3m >= 0 ? "+" : ""}${stock3m.toFixed(1)}% vs sector ${sector3m >= 0 ? "+" : ""}${sector3m.toFixed(1)}%.`,
        };
    }
    // Roughly in line
    return {
        icon: <Users size={14} />,
        headline: `Roughly in line with ${sectorName}`,
        detail: `Stock ${stock3m >= 0 ? "+" : ""}${stock3m.toFixed(1)}% vs sector ${sector3m >= 0 ? "+" : ""}${sector3m.toFixed(1)}% over 3 months.`,
    };
}

function buildQualityObservation({
    roe,
    roeMedian,
    pe,
    peMedian,
    debtEquity,
    debtEquityMedian,
}: Pick<Props, "roe" | "roeMedian" | "pe" | "peMedian" | "debtEquity" | "debtEquityMedian">): Observation | null {
    // Priority: ROE > P/E > D/E
    if (roe != null && roeMedian != null && roeMedian > 0) {
        const ratio = roe / roeMedian;
        if (ratio >= 1.5) {
            return {
                icon: <Briefcase size={14} />,
                headline: "Strong profitability",
                detail: `Return on equity ${roe.toFixed(1)}% vs typical NIFTY 50 company ${roeMedian.toFixed(1)}%.`,
            };
        }
        if (ratio <= 0.7) {
            return {
                icon: <Briefcase size={14} />,
                headline: "Below-average profitability",
                detail: `Return on equity ${roe.toFixed(1)}% lags typical NIFTY 50 company ${roeMedian.toFixed(1)}%.`,
            };
        }
        return {
            icon: <Briefcase size={14} />,
            headline: "Average profitability vs NIFTY 50",
            detail: `Return on equity ${roe.toFixed(1)}% near typical ${roeMedian.toFixed(1)}%.`,
        };
    }
    if (pe != null && peMedian != null && peMedian > 0) {
        const deltaPct = ((pe - peMedian) / peMedian) * 100;
        if (deltaPct > 20) {
            return {
                icon: <Briefcase size={14} />,
                headline: "Trading at a premium",
                detail: `P/E ${pe.toFixed(1)} is ${Math.abs(deltaPct).toFixed(0)}% above NIFTY 50 median ${peMedian.toFixed(1)}.`,
            };
        }
        if (deltaPct < -20) {
            return {
                icon: <Briefcase size={14} />,
                headline: "Trading at a discount",
                detail: `P/E ${pe.toFixed(1)} is ${Math.abs(deltaPct).toFixed(0)}% below NIFTY 50 median ${peMedian.toFixed(1)}.`,
            };
        }
    }
    if (debtEquity != null && debtEquityMedian != null && debtEquityMedian > 0) {
        const ratio = debtEquity / debtEquityMedian;
        if (ratio > 1.5) {
            return {
                icon: <Briefcase size={14} />,
                headline: "More leveraged than typical NIFTY 50 company",
                detail: `Debt-to-equity ${debtEquity.toFixed(2)} vs NIFTY 50 median ${debtEquityMedian.toFixed(2)}.`,
            };
        }
    }
    return null;
}

export function WhatsHappening(props: Props) {
    const observations: Observation[] = [
        buildPositionObservation(props),
        buildPeerObservation(props),
        buildQualityObservation(props),
    ].filter((o): o is Observation => o !== null);

    if (observations.length === 0) return null;

    return (
        <div className="whats-happening" aria-label="What's happening with this stock">
            <ul className="whats-happening__list">
                {observations.map((obs, i) => (
                    <li key={i} className="whats-happening__item">
                        <span className="whats-happening__icon" aria-hidden>
                            {obs.icon}
                        </span>
                        <div className="whats-happening__text">
                            <span className="whats-happening__headline">{obs.headline}</span>
                            {obs.detail && (
                                <span className="whats-happening__detail">{obs.detail}</span>
                            )}
                        </div>
                    </li>
                ))}
            </ul>
            <p className="whats-happening__note">
                Plain-English observations from current data, not buy / sell signals.
            </p>
        </div>
    );
}
