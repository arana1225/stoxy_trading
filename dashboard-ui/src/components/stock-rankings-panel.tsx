import { Panel } from "@/components/panel";
import { StatusBadge } from "@/components/status-badge";
import { formatMetric, formatPercent, formatSignedPercent } from "@/lib/format";
import type { StockRankingsResponse } from "@/lib/types";

type StockRankingsPanelProps = {
    rankings: StockRankingsResponse;
};

type RankingTableProps = {
    title: string;
    rows: StockRankingsResponse["top_performers"];
};

function RankingTable({ title, rows }: RankingTableProps) {
    return (
        <div className="ranking-card">
            <div className="ranking-header">
                <h3>{title}</h3>
                <span>{rows.length} stocks</span>
            </div>
            <div className="table-wrap">
                <table>
                    <thead>
                        <tr>
                            <th>Stock</th>
                            <th>Score</th>
                            <th>Accuracy</th>
                            <th>Return</th>
                            <th>Error</th>
                            <th>Signal</th>
                        </tr>
                    </thead>
                    <tbody>
                        {rows.length ? (
                            rows.map((row) => (
                                <tr key={row.symbol}>
                                    <td>
                                        <strong>{row.symbol}</strong>
                                        <div className="table-meta">{row.sample_size} evaluated predictions</div>
                                    </td>
                                    <td>{formatMetric(row.composite_score)}</td>
                                    <td>{formatPercent(row.accuracy)}</td>
                                    <td>{formatSignedPercent(row.avg_return)}</td>
                                    <td>{formatSignedPercent(row.avg_error)}</td>
                                    <td>
                                        <StatusBadge signal={row.signal} />
                                    </td>
                                </tr>
                            ))
                        ) : (
                            <tr>
                                <td colSpan={6} className="empty-row">
                                    No ranked stocks available for the current filters.
                                </td>
                            </tr>
                        )}
                    </tbody>
                </table>
            </div>
        </div>
    );
}

export function StockRankingsPanel({ rankings }: StockRankingsPanelProps) {
    return (
        <Panel
            title="Stock Rankings"
            subtitle="Composite ranking of model prediction power across the tracked universe."
        >
            <div className="ranking-grid">
                <RankingTable title="Top Performing Stocks" rows={rankings.top_performers} />
                <RankingTable title="Worst Performing Stocks" rows={rankings.worst_performers} />
            </div>
        </Panel>
    );
}