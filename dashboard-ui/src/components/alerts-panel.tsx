import { Panel } from "@/components/panel";
import { formatSignedPercent } from "@/lib/format";
import type { FailuresResponse } from "@/lib/types";

type AlertsPanelProps = {
    failures: FailuresResponse;
};

export function AlertsPanel({ failures }: AlertsPanelProps) {
    return (
        <Panel
            title="High-Confidence Failures"
            subtitle="These are the predictions the model was sure about and still got wrong."
        >
            <div className="table-wrap">
                <table>
                    <thead>
                        <tr>
                            <th>Symbol</th>
                            <th>Horizon</th>
                            <th>Confidence</th>
                            <th>Return</th>
                            <th>Error</th>
                            <th>Regime</th>
                        </tr>
                    </thead>
                    <tbody>
                        {failures.failures.length ? (
                            failures.failures.map((failure, idx) => (
                                <tr key={`${failure.symbol}-${failure.prediction_date}-${failure.horizon_days}-${idx}`}>
                                    <td>{failure.symbol}</td>
                                    <td>t+{failure.horizon_days}</td>
                                    <td>{failure.confidence_pct?.toFixed(1) ?? "n/a"}%</td>
                                    <td>{formatSignedPercent(failure.realized_return_pct)}</td>
                                    <td>{formatSignedPercent(failure.abs_error_pct)}</td>
                                    <td>{failure.regime || "UNKNOWN"}</td>
                                </tr>
                            ))
                        ) : (
                            <tr>
                                <td colSpan={6} className="empty-row">
                                    No high-confidence failure events match the current filters.
                                </td>
                            </tr>
                        )}
                    </tbody>
                </table>
            </div>
        </Panel>
    );
}