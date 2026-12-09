"use client";

export type XirrData = {
    user_id: string;
    fy_label: string;
    window_label: string;
    since_inception: boolean;
    start_date: string;
    end_date: string;
    user_xirr_pct: number | null;
    benchmark_xirr_pct: number | null;
    alpha_pct: number | null;
    alpha_label: string | null;
    benchmark_name: string;
    trade_count: number;
    holding_value_inr: number;
    method_note: string;
    disclaimer: string;
};

function fmtPct(v: number | null): string {
    if (v === null || v === undefined) return "—";
    return `${v >= 0 ? "+" : ""}${v.toFixed(2)}%`;
}

function fmtInr(v: number): string {
    return `₹${v.toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;
}

type Props = { data: XirrData };

export function XirrVsBenchmark({ data }: Props) {
    const userBetter = data.alpha_pct != null && data.alpha_pct > 0;
    const userWorse = data.alpha_pct != null && data.alpha_pct < 0;

    return (
        <div className="xirr-card">
            <div className="xirr-card__header">
                <p className="xirr-card__label">XIRR vs Benchmark</p>
                <p className="xirr-card__fy">{data.window_label || `FY ${data.fy_label}`}</p>
            </div>

            <div className="xirr-bars">
                <div className="xirr-bar-row">
                    <span className="xirr-bar-row__name">Your Portfolio</span>
                    <div className="xirr-bar-row__track">
                        <div
                            className={`xirr-bar ${userBetter ? "xirr-bar--good" : userWorse ? "xirr-bar--bad" : "xirr-bar--neutral"}`}
                            style={{ width: `${Math.min(Math.abs(data.user_xirr_pct ?? 0) * 2, 100)}%` }}
                        />
                    </div>
                    <span className={`xirr-bar-row__value ${userBetter ? "xirr-val--good" : userWorse ? "xirr-val--bad" : ""}`}>
                        {fmtPct(data.user_xirr_pct)}
                    </span>
                </div>
                <div className="xirr-bar-row">
                    <span className="xirr-bar-row__name">NIFTY 50</span>
                    <div className="xirr-bar-row__track">
                        <div
                            className="xirr-bar xirr-bar--benchmark"
                            style={{ width: `${Math.min(Math.abs(data.benchmark_xirr_pct ?? 0) * 2, 100)}%` }}
                        />
                    </div>
                    <span className="xirr-bar-row__value">{fmtPct(data.benchmark_xirr_pct)}</span>
                </div>
            </div>

            {data.alpha_pct != null && (
                <div className={`xirr-alpha ${userBetter ? "xirr-alpha--good" : userWorse ? "xirr-alpha--bad" : "xirr-alpha--neutral"}`}>
                    <span className="xirr-alpha__label">Alpha</span>
                    <span className="xirr-alpha__value">{fmtPct(data.alpha_pct)}</span>
                    {data.alpha_label && (
                        <span className="xirr-alpha__note">
                            Your portfolio is <strong>{data.alpha_label}</strong> the benchmark
                            {data.since_inception ? " since inception." : " this FY."}
                        </span>
                    )}
                </div>
            )}

            <div className="xirr-meta">
                <span>{data.trade_count} trades</span>
                <span>·</span>
                <span>Holdings: {fmtInr(data.holding_value_inr)}</span>
                <span>·</span>
                <span>{data.benchmark_name}</span>
            </div>

            {data.user_xirr_pct === null && (
                <div className="xirr-empty">
                    {data.trade_count === 0 ? (
                        <>
                            <p>No trade history yet.</p>
                            <p style={{ fontSize: "0.78rem", marginTop: 4 }}>
                                Import your tradebook from Zerodha Console to enable this view.
                            </p>
                        </>
                    ) : (
                        <p>Not enough cashflows in this period to compute XIRR.</p>
                    )}
                </div>
            )}

            <p className="xirr-disclaimer">{data.disclaimer}</p>
        </div>
    );
}
