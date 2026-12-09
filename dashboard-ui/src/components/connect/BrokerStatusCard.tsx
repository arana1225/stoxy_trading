"use client";

import type { AccountSummary } from "@/lib/api";

interface Props {
    account: AccountSummary | null;
    loading: boolean;
    onReauth: () => void;
    onDisconnect: () => void;
}

function fmt(iso: string | null): string {
    if (!iso) return "—";
    try {
        return new Intl.DateTimeFormat("en-IN", {
            dateStyle: "medium",
            timeStyle: "short",
            timeZone: "Asia/Kolkata",
        }).format(new Date(iso));
    } catch {
        return iso;
    }
}

export function BrokerStatusCard({ account, loading, onReauth, onDisconnect }: Props) {
    if (loading) {
        return (
            <div className="bsc-card bsc-loading" aria-busy="true" aria-label="Loading broker status">
                <div className="bsc-skeleton bsc-skeleton--title" />
                <div className="bsc-skeleton bsc-skeleton--row" />
                <div className="bsc-skeleton bsc-skeleton--row" />
            </div>
        );
    }

    if (!account) {
        return (
            <div className="bsc-card bsc-empty">
                <p className="bsc-empty__label">No broker connected</p>
                <p className="bsc-empty__hint">Connect Zerodha to sync your portfolio.</p>
            </div>
        );
    }

    const isExpired = account.status === "expired";
    const isActive = account.status === "active";

    return (
        <div className={`bsc-card ${isExpired ? "bsc-card--expired" : ""}`}>
            <div className="bsc-header">
                <div className="bsc-broker-name">
                    <svg width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden="true">
                        <rect width="20" height="20" rx="4" fill="#387ED1" />
                        <path d="M5 10.5L8.5 14L15 7" stroke="#fff" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
                    </svg>
                    <span>Zerodha · {account.broker_user_id}</span>
                </div>
                <span className={`bsc-status ${isActive ? "bsc-status--active" : "bsc-status--expired"}`}>
                    {isActive ? "Active" : "Expired"}
                </span>
            </div>

            <dl className="bsc-meta">
                <div className="bsc-meta__row">
                    <dt>Token expires</dt>
                    <dd className={isExpired ? "bsc-meta__expired-value" : ""}>
                        {fmt(account.token_expires_at)}
                    </dd>
                </div>
                <div className="bsc-meta__row">
                    <dt>Last synced</dt>
                    <dd>{fmt(account.last_synced_at)}</dd>
                </div>
            </dl>

            <div className="bsc-actions">
                {isExpired ? (
                    <button
                        className="bsc-btn bsc-btn--primary"
                        onClick={onReauth}
                        aria-label="Reconnect Zerodha broker account"
                    >
                        Reconnect
                    </button>
                ) : (
                    <button
                        className="bsc-btn bsc-btn--ghost"
                        onClick={onReauth}
                        aria-label="Re-authenticate Zerodha broker account"
                    >
                        Re-auth
                    </button>
                )}
                <button
                    className="bsc-btn bsc-btn--danger"
                    onClick={onDisconnect}
                    aria-label="Disconnect Zerodha broker account"
                >
                    Disconnect
                </button>
            </div>

            <style>{`
                .bsc-card {
                    background: #0F172A;
                    border: 1px solid #334155;
                    border-radius: 8px;
                    padding: 20px;
                    min-width: 280px;
                    font-family: 'IBM Plex Sans', sans-serif;
                    color: #F8FAFC;
                }
                .bsc-card--expired {
                    border-color: #EF4444;
                }
                .bsc-loading { display: flex; flex-direction: column; gap: 12px; }
                .bsc-skeleton {
                    background: #1E293B;
                    border-radius: 4px;
                    animation: bsc-shimmer 1.2s ease-in-out infinite;
                }
                .bsc-skeleton--title { height: 20px; width: 60%; }
                .bsc-skeleton--row { height: 14px; width: 80%; }
                @keyframes bsc-shimmer {
                    0%, 100% { opacity: 1; }
                    50% { opacity: 0.5; }
                }
                .bsc-empty { display: flex; flex-direction: column; gap: 6px; }
                .bsc-empty__label { font-size: 14px; font-weight: 500; color: #94A3B8; margin: 0; }
                .bsc-empty__hint { font-size: 12px; color: #64748B; margin: 0; }
                .bsc-header {
                    display: flex;
                    align-items: center;
                    justify-content: space-between;
                    margin-bottom: 16px;
                }
                .bsc-broker-name {
                    display: flex;
                    align-items: center;
                    gap: 8px;
                    font-size: 14px;
                    font-weight: 600;
                    color: #F8FAFC;
                }
                .bsc-status {
                    font-size: 11px;
                    font-weight: 600;
                    letter-spacing: 0.5px;
                    text-transform: uppercase;
                    padding: 2px 8px;
                    border-radius: 4px;
                }
                .bsc-status--active { background: rgba(34,197,94,0.15); color: #22C55E; }
                .bsc-status--expired { background: rgba(239,68,68,0.15); color: #EF4444; }
                .bsc-meta { margin: 0 0 16px; display: flex; flex-direction: column; gap: 8px; }
                .bsc-meta__row {
                    display: flex;
                    justify-content: space-between;
                    font-size: 12px;
                }
                .bsc-meta__row dt { color: #64748B; }
                .bsc-meta__row dd { color: #CBD5E1; margin: 0; font-variant-numeric: tabular-nums; }
                .bsc-meta__expired-value { color: #EF4444 !important; }
                .bsc-actions { display: flex; gap: 8px; flex-wrap: wrap; }
                .bsc-btn {
                    font-family: inherit;
                    font-size: 13px;
                    font-weight: 500;
                    padding: 8px 16px;
                    border-radius: 6px;
                    border: none;
                    cursor: pointer;
                    transition: opacity 150ms ease, background 150ms ease;
                    min-height: 36px;
                }
                .bsc-btn:hover { opacity: 0.85; }
                .bsc-btn:focus-visible {
                    outline: 2px solid #22C55E;
                    outline-offset: 2px;
                }
                .bsc-btn--primary { background: #22C55E; color: #020617; }
                .bsc-btn--ghost {
                    background: transparent;
                    color: #94A3B8;
                    border: 1px solid #334155;
                }
                .bsc-btn--danger {
                    background: transparent;
                    color: #EF4444;
                    border: 1px solid rgba(239,68,68,0.3);
                }
                .bsc-btn--danger:hover { background: rgba(239,68,68,0.1); opacity: 1; }
            `}</style>
        </div>
    );
}
