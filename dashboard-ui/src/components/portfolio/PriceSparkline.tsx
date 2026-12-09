"use client";

import {
    Area,
    AreaChart,
    ReferenceLine,
    ResponsiveContainer,
    Tooltip,
    XAxis,
    YAxis,
} from "recharts";

type PricePoint = { date: string; close: number };

type Props = {
    data: PricePoint[];
    avgCost?: number | null;
    fiftyTwoHigh?: number | null;
    fiftyTwoLow?: number | null;
    height?: number;
};

function monthTickFormatter(dateStr: string): string {
    const d = new Date(dateStr);
    if (Number.isNaN(d.getTime())) return "";
    // Show "Jan", "Feb", … and prepend year on January or first tick of year
    const month = d.toLocaleDateString("en-IN", { month: "short" });
    return month;
}

export function PriceSparkline({ data, avgCost, fiftyTwoHigh, fiftyTwoLow, height = 110 }: Props) {
    if (!data || data.length < 5) return null;

    return (
        <div className="price-sparkline" aria-label="1-year price trend">
            <ResponsiveContainer width="100%" height={height}>
                <AreaChart data={data} margin={{ top: 6, right: 10, bottom: 4, left: 0 }}>
                    <defs>
                        <linearGradient id="priceFill" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="0%" stopColor="rgba(59, 91, 219, 0.25)" />
                            <stop offset="100%" stopColor="rgba(59, 91, 219, 0)" />
                        </linearGradient>
                    </defs>
                    <XAxis
                        dataKey="date"
                        tick={{ fontSize: 10, fill: "#888" }}
                        tickFormatter={monthTickFormatter}
                        interval="preserveStartEnd"
                        minTickGap={28}
                        tickLine={false}
                        axisLine={{ stroke: "#e8e8ee" }}
                        height={20}
                    />
                    <YAxis
                        domain={["auto", "auto"]}
                        tick={{ fontSize: 10, fill: "#888" }}
                        tickFormatter={(v: number) => `₹${v.toFixed(0)}`}
                        width={44}
                        tickLine={false}
                        axisLine={false}
                    />
                    <Area
                        type="monotone"
                        dataKey="close"
                        stroke="#3B5BDB"
                        strokeWidth={1.5}
                        fill="url(#priceFill)"
                        isAnimationActive={false}
                    />
                    {avgCost != null && (
                        <ReferenceLine
                            y={avgCost}
                            stroke="#666"
                            strokeDasharray="4 4"
                            strokeWidth={1}
                            label={{
                                value: `Avg cost ₹${avgCost.toFixed(0)}`,
                                position: "insideLeft",
                                fill: "#666",
                                fontSize: 10,
                                offset: 6,
                            }}
                        />
                    )}
                    {fiftyTwoHigh != null && (
                        <ReferenceLine
                            y={fiftyTwoHigh}
                            stroke="#aaa"
                            strokeDasharray="2 4"
                            strokeWidth={0.8}
                            label={{
                                value: `52W high ₹${fiftyTwoHigh.toFixed(0)}`,
                                position: "insideRight",
                                fill: "#888",
                                fontSize: 9,
                                offset: 4,
                            }}
                        />
                    )}
                    {fiftyTwoLow != null && (
                        <ReferenceLine
                            y={fiftyTwoLow}
                            stroke="#aaa"
                            strokeDasharray="2 4"
                            strokeWidth={0.8}
                            label={{
                                value: `52W low ₹${fiftyTwoLow.toFixed(0)}`,
                                position: "insideRight",
                                fill: "#888",
                                fontSize: 9,
                                offset: 4,
                            }}
                        />
                    )}
                    <Tooltip
                        cursor={{ stroke: "#999", strokeWidth: 1 }}
                        contentStyle={{
                            background: "var(--surface-1, #fff)",
                            border: "1px solid var(--border-subtle, #ddd)",
                            borderRadius: 6,
                            fontSize: 12,
                            padding: "6px 10px",
                        }}
                        formatter={(value: number) => [`₹${value.toFixed(2)}`, "Close"]}
                        labelFormatter={(label: string) => {
                            const d = new Date(label);
                            return Number.isNaN(d.getTime())
                                ? label
                                : d.toLocaleDateString("en-IN", {
                                      day: "numeric",
                                      month: "short",
                                      year: "numeric",
                                  });
                        }}
                    />
                </AreaChart>
            </ResponsiveContainer>
        </div>
    );
}
