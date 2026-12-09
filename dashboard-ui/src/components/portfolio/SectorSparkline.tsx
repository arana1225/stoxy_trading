"use client";

import { Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

type Point = { date: string; stock: number; sector: number | null };

type Props = {
    data: Point[];
    sectorName?: string | null;
    height?: number;
};

export function SectorSparkline({ data, sectorName, height = 120 }: Props) {
    if (!data || data.length < 10) return null;

    return (
        <div className="sector-spark" aria-label="3-month stock vs sector comparison">
            <ResponsiveContainer width="100%" height={height}>
                <LineChart data={data} margin={{ top: 8, right: 12, bottom: 4, left: 0 }}>
                    <XAxis
                        dataKey="date"
                        tick={{ fontSize: 10, fill: "#888" }}
                        tickFormatter={(d: string) => d.slice(5)}
                        interval="preserveStartEnd"
                        minTickGap={40}
                        stroke="#ddd"
                    />
                    <YAxis
                        tick={{ fontSize: 10, fill: "#888" }}
                        domain={["auto", "auto"]}
                        width={36}
                        tickFormatter={(v: number) => `${v.toFixed(0)}`}
                        stroke="#ddd"
                    />
                    <Tooltip
                        contentStyle={{
                            background: "var(--surface-1, #fff)",
                            border: "1px solid var(--border-subtle, #ddd)",
                            borderRadius: 6,
                            fontSize: 12,
                            padding: "6px 10px",
                        }}
                        formatter={(value: number, name: string) => [
                            `${value.toFixed(2)}`,
                            name === "stock" ? "Stock" : sectorName ?? "Sector",
                        ]}
                    />
                    <Line
                        type="monotone"
                        dataKey="stock"
                        stroke="#3B5BDB"
                        strokeWidth={2}
                        dot={false}
                        isAnimationActive={false}
                    />
                    <Line
                        type="monotone"
                        dataKey="sector"
                        stroke="#888"
                        strokeWidth={1.5}
                        strokeDasharray="3 3"
                        dot={false}
                        isAnimationActive={false}
                    />
                </LineChart>
            </ResponsiveContainer>
            <div className="sector-spark__legend">
                <span className="sector-spark__legend-item">
                    <span className="sector-spark__swatch sector-spark__swatch--stock" /> Stock
                </span>
                <span className="sector-spark__legend-item">
                    <span className="sector-spark__swatch sector-spark__swatch--sector" /> {sectorName ?? "Sector"} peers
                </span>
                <span className="sector-spark__hint">Both normalized to 100 at start</span>
            </div>
        </div>
    );
}
