"use client";

type Props = {
    beta: number | null;
};

function describeBeta(beta: number): string {
    if (beta >= 1.3) return "More volatile than NIFTY";
    if (beta >= 1.05) return "Slightly more volatile than NIFTY";
    if (beta >= 0.95) return "Moves with NIFTY";
    if (beta >= 0.5) return "Less volatile than NIFTY (defensive)";
    if (beta >= 0) return "Weakly correlated with NIFTY";
    return "Moves opposite to NIFTY";
}

export function BetaGauge({ beta }: Props) {
    if (beta == null || Number.isNaN(beta)) {
        return <div className="beta-gauge beta-gauge--empty">Beta not available</div>;
    }

    // Map beta from [-2, +2] onto [0%, 100%] for the marker.
    const clamped = Math.max(-2, Math.min(2, beta));
    const markerPct = ((clamped + 2) / 4) * 100;

    return (
        <div className="beta-gauge" role="img" aria-label={`Beta ${beta.toFixed(2)} — ${describeBeta(beta)}`}>
            <div className="beta-gauge__head">
                <span className="beta-gauge__label">Beta</span>
                <span className="beta-gauge__value tabular-nums">{beta.toFixed(2)}</span>
            </div>
            <div className="beta-gauge__track">
                <div className="beta-gauge__zone beta-gauge__zone--inverse" style={{ width: "50%" }} />
                <div className="beta-gauge__zone beta-gauge__zone--neutral" style={{ width: "12.5%" }} />
                <div className="beta-gauge__zone beta-gauge__zone--positive" style={{ width: "37.5%" }} />
                <div className="beta-gauge__tick" style={{ left: "50%" }} aria-hidden />
                <div className="beta-gauge__tick beta-gauge__tick--one" style={{ left: "75%" }} aria-hidden />
                <div className="beta-gauge__marker" style={{ left: `${markerPct}%` }} aria-hidden />
            </div>
            <div className="beta-gauge__scale">
                <span>−2</span>
                <span>0</span>
                <span>1</span>
                <span>+2</span>
            </div>
            <p className="beta-gauge__narrative">{describeBeta(beta)}.</p>
        </div>
    );
}
