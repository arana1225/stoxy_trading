import { Panel } from "@/components/panel";
import { StatusBadge } from "@/components/status-badge";
import type { LogsResponse } from "@/lib/types";

type LogsPanelProps = {
    logs: LogsResponse;
};

export function LogsPanel({ logs }: LogsPanelProps) {
    return (
        <Panel
            title="Decision Logs"
            subtitle="Compressed horizon-level guidance for operations and retraining decisions."
            action={
                <div className={`retrain-flag ${logs.retrain_recommended ? "critical" : "good"}`}>
                    {logs.retrain_recommended ? "Retrain recommended" : "No retrain trigger"}
                </div>
            }
        >
            <div className="logs-list">
                {logs.logs.length ? (
                    logs.logs.map((entry) => (
                        <article key={entry.horizon_days} className="log-item">
                            <div className="log-head">
                                <strong>t+{entry.horizon_days}</strong>
                                <StatusBadge signal={entry.signal} />
                            </div>
                            <p>{entry.message}</p>
                            <span>{entry.recommended_action || "WAIT_FOR_DATA"}</span>
                        </article>
                    ))
                ) : (
                    <div className="empty-state">No diagnostic logs available for the selected filters.</div>
                )}
            </div>
        </Panel>
    );
}