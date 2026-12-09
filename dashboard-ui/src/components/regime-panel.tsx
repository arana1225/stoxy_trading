import { Panel } from "@/components/panel";
import { StatusBadge } from "@/components/status-badge";
import { formatPercent, formatSignedPercent } from "@/lib/format";
import type { DiagnosisResponse, RegimeResponse } from "@/lib/types";

type RegimePanelProps = {
    regime: RegimeResponse;
    diagnosis: DiagnosisResponse;
};

export function RegimePanel({ regime, diagnosis }: RegimePanelProps) {
    const diagnosisMap = new Map(diagnosis.diagnosis.map((item) => [item.horizon_days, item.signal]));

    return (
        <Panel title="Regime Performance" subtitle="How model behavior shifts across market states.">
            <div className="table-wrap">
                <table>
                    <thead>
                        <tr>
                            <th>Regime</th>
                            <th>Horizon</th>
                            <th>Accuracy</th>
                            <th>Return</th>
                            <th>Error</th>
                            <th>Signal</th>
                        </tr>
                    </thead>
                    <tbody>
                        {regime.regimes.length ? (
                            regime.regimes.map((row) => (
                                <tr key={`${row.regime}-${row.horizon_days}`}>
                                    <td>{row.regime}</td>
                                    <td>t+{row.horizon_days}</td>
                                    <td>{formatPercent(row.accuracy)}</td>
                                    <td>{formatSignedPercent(row.avg_return)}</td>
                                    <td>{formatSignedPercent(row.avg_error)}</td>
                                    <td>
                                        <StatusBadge signal={diagnosisMap.get(row.horizon_days)} />
                                    </td>
                                </tr>
                            ))
                        ) : (
                            <tr>
                                <td colSpan={6} className="empty-row">
                                    No regime breakdown is available for the selected slice.
                                </td>
                            </tr>
                        )}
                    </tbody>
                </table>
            </div>
        </Panel>
    );
}