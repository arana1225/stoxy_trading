"use client";

import {
    Bar,
    BarChart,
    CartesianGrid,
    Legend,
    Line,
    LineChart,
    ResponsiveContainer,
    Tooltip,
    XAxis,
    YAxis,
} from "recharts";

import { Panel } from "@/components/panel";
import { formatMetric } from "@/lib/format";
import type { CalibrationResponse, OverviewResponse } from "@/lib/types";

type ChartsSectionProps = {
    overview: OverviewResponse;
    calibration: CalibrationResponse;
};

export function ChartsSection({ overview, calibration }: ChartsSectionProps) {
    const horizonData = overview.horizons.map((row) => ({
        horizon: `t+${row.horizon_days}`,
        accuracy: row.accuracy ? row.accuracy * 100 : 0,
        avg_return: row.avg_return ?? 0,
        avg_confidence: row.avg_confidence ?? 0,
    }));

    const calibrationData = calibration.buckets.map((bucket) => ({
        confidence: bucket.avg_confidence ?? 0,
        accuracy: bucket.accuracy ? bucket.accuracy * 100 : 0,
        bucket: bucket.bucket_label,
    }));

    return (
        <div className="chart-stack">
            <Panel title="Accuracy and Return" subtitle="Performance by prediction horizon.">
                <div className="chart-grid">
                    <div className="chart-card">
                        <h3>Accuracy per horizon</h3>
                        <ResponsiveContainer width="100%" height={280}>
                            <BarChart data={horizonData}>
                                <CartesianGrid strokeDasharray="3 3" vertical={false} />
                                <XAxis dataKey="horizon" />
                                <YAxis tickFormatter={(value) => `${value}%`} />
                                <Tooltip formatter={(value: number) => `${formatMetric(value)}%`} />
                                <Bar dataKey="accuracy" fill="#1f8f61" radius={[10, 10, 0, 0]} />
                            </BarChart>
                        </ResponsiveContainer>
                    </div>

                    <div className="chart-card">
                        <h3>Return per horizon</h3>
                        <ResponsiveContainer width="100%" height={280}>
                            <BarChart data={horizonData}>
                                <CartesianGrid strokeDasharray="3 3" vertical={false} />
                                <XAxis dataKey="horizon" />
                                <YAxis tickFormatter={(value) => `${value}%`} />
                                <Tooltip formatter={(value: number) => `${formatMetric(value)}%`} />
                                <Bar dataKey="avg_return" fill="#db5e2b" radius={[10, 10, 0, 0]} />
                            </BarChart>
                        </ResponsiveContainer>
                    </div>
                </div>
            </Panel>

            <Panel title="Calibration" subtitle="Confidence should track realized accuracy, not outrun it.">
                <div className="chart-card full-width-chart">
                    <h3>Confidence vs accuracy</h3>
                    <ResponsiveContainer width="100%" height={320}>
                        <LineChart data={calibrationData}>
                            <CartesianGrid strokeDasharray="3 3" vertical={false} />
                            <XAxis dataKey="bucket" />
                            <YAxis tickFormatter={(value) => `${value}%`} />
                            <Tooltip formatter={(value: number) => `${formatMetric(value)}%`} />
                            <Legend />
                            <Line type="monotone" dataKey="confidence" stroke="#0f172a" strokeWidth={3} dot={false} />
                            <Line type="monotone" dataKey="accuracy" stroke="#e6b422" strokeWidth={3} dot={false} />
                        </LineChart>
                    </ResponsiveContainer>
                </div>
            </Panel>
        </div>
    );
}