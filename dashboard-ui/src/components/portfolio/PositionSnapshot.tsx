"use client";

import type { OverviewHolding } from "@/lib/types";

type Props = {
    holding: OverviewHolding;
    fiftyTwoHigh?: number | null;
    fiftyTwoLow?: number | null;
};

function fmtInr(v: number | null): string {
    if (v == null) return "—";
    if (Math.abs(v) >= 10_000_000) return `₹${(v / 10_000_000).toFixed(2)} Cr`;
    if (Math.abs(v) >= 100_000) return `₹${(v / 100_000).toFixed(2)} L`;
    return `₹${v.toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;
}

function fmtNum(v: number | null, digits = 2): string {
    if (v == null) return "—";
    return v.toFixed(digits);
}

function fmtSignedPct(v: number | null): { text: string; positive: boolean | null } {
    if (v == null) return { text: "—", positive: null };
    const sign = v > 0 ? "+" : "";
    return { text: `${sign}${v.toFixed(2)}%`, positive: v > 0 ? true : v < 0 ? false : null };
}

function FiftyTwoBar({
    ltp,
    low,
    high,
}: {
    ltp: number;
    low: number;
    high: number;
}) {
    if (high <= low) return null;
    const pct = Math.max(0, Math.min(100, ((ltp - low) / (high - low)) * 100));
    return (
        <div className="pos-52w-track" role="presentation" aria-label={`52-week range: ₹${low.toFixed(0)} – ₹${high.toFixed(0)}, current ₹${ltp.toFixed(0)}`}>
            <div className="pos-52w-bar">
                <div className="pos-52w-fill" style={{ width: `${pct}%` }} />
                <div className="pos-52w-marker" style={{ left: `${pct}%` }} aria-hidden="true" />
            </div>
            <div className="pos-52w-labels">
                <span className="tabular-nums">₹{fmtNum(low, 0)}</span>
                <span className="pos-52w-label-center tabular-nums">52W</span>
                <span className="tabular-nums">₹{fmtNum(high, 0)}</span>
            </div>
        </div>
    );
}

export function PositionSnapshot({ holding, fiftyTwoHigh, fiftyTwoLow }: Props) {
    const { ltp, avg_price, qty, pnl, pnl_pct, day_change } = holding;
    const notional = ltp != null && qty != null ? ltp * qty : null;
    const pnlFmt = fmtSignedPct(pnl_pct);
    const dayFmt = fmtSignedPct(
        day_change != null && ltp != null && ltp > 0 ? (day_change / ltp) * 100 : null,
    );
    const canShow52w =
        ltp != null &&
        fiftyTwoHigh != null &&
        fiftyTwoLow != null &&
        fiftyTwoHigh > fiftyTwoLow;

    return (
        <div className="pos-snapshot" aria-label={`Position snapshot for ${holding.symbol}`}>
            <div className="pos-snapshot-row">
                <div className="pos-snapshot-stat">
                    <span className="pos-snapshot-label">LTP</span>
                    <span className="pos-snapshot-value tabular-nums">
                        {ltp != null ? `₹${ltp.toFixed(2)}` : "—"}
                    </span>
                    {dayFmt.text !== "—" && (
                        <span
                            className={`pos-snapshot-delta tabular-nums ${
                                dayFmt.positive === true
                                    ? "pos-delta--up"
                                    : dayFmt.positive === false
                                    ? "pos-delta--down"
                                    : ""
                            }`}
                        >
                            {dayFmt.text} today
                        </span>
                    )}
                </div>
                <div className="pos-snapshot-stat">
                    <span className="pos-snapshot-label">Avg cost</span>
                    <span className="pos-snapshot-value tabular-nums">
                        {avg_price != null ? `₹${avg_price.toFixed(2)}` : "—"}
                    </span>
                </div>
                <div className="pos-snapshot-stat">
                    <span className="pos-snapshot-label">Qty</span>
                    <span className="pos-snapshot-value tabular-nums">
                        {qty != null ? qty.toLocaleString("en-IN") : "—"}
                    </span>
                </div>
                <div className="pos-snapshot-stat">
                    <span className="pos-snapshot-label">Value</span>
                    <span className="pos-snapshot-value tabular-nums">{fmtInr(notional)}</span>
                </div>
                <div className="pos-snapshot-stat">
                    <span className="pos-snapshot-label">P&amp;L</span>
                    <span
                        className={`pos-snapshot-value tabular-nums ${
                            pnlFmt.positive === true
                                ? "pos-delta--up"
                                : pnlFmt.positive === false
                                ? "pos-delta--down"
                                : ""
                        }`}
                    >
                        {pnlFmt.text}
                        {pnl != null && (
                            <span className="pos-snapshot-abs">({fmtInr(pnl)})</span>
                        )}
                    </span>
                </div>
            </div>

            {canShow52w && (
                <FiftyTwoBar
                    ltp={ltp!}
                    low={fiftyTwoLow!}
                    high={fiftyTwoHigh!}
                />
            )}
        </div>
    );
}
