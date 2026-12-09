"use client";

import { useEffect, useState } from "react";
import {
    fetchFamilyLinks,
    fetchFamilyConsolidated,
    inviteFamilyMember,
    acceptFamilyInvite,
    revokeFamilyLink,
} from "@/lib/api";
import { DisclaimerFooter } from "@/components/shared/DisclaimerFooter";

type FamilyLink = {
    id: number;
    member_user_id?: string;
    owner_user_id?: string;
    display_name: string;
    status: "pending" | "accepted" | "revoked";
    consented_at: string | null;
    created_at: string;
};

type ConsolidatedHolding = {
    symbol: string;
    total_qty: number;
    total_value: number;
    weight_pct: number;
    accounts: string[];
};

type AccountSplit = {
    name: string;
    user_id: string;
    total_value: number;
};

type FamilyRisk = {
    total_value: number;
    account_count: number;
    symbol_count: number;
    top_3_weight_pct: number;
    concentration_warnings: string[];
    sector_exposure: Record<string, number>;
    per_account: AccountSplit[];
};

type ConsolidatedData = {
    holdings: ConsolidatedHolding[];
    risk: FamilyRisk;
    generated_at: string;
    cached: boolean;
};

function fmtInr(v: number): string {
    if (v >= 1e7) return `₹${(v / 1e7).toFixed(2)}Cr`;
    if (v >= 1e5) return `₹${(v / 1e5).toFixed(1)}L`;
    return `₹${v.toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;
}

function StatusBadge({ status }: { status: string }) {
    const cls = status === "accepted" ? "family-badge--accepted"
        : status === "pending" ? "family-badge--pending"
        : "family-badge--revoked";
    return <span className={`family-badge ${cls}`}>{status}</span>;
}

function LinkCard({ link, onRevoke }: { link: FamilyLink; onRevoke: (id: number) => void }) {
    const [revoking, setRevoking] = useState(false);

    async function handleRevoke() {
        setRevoking(true);
        try {
            await revokeFamilyLink(link.id);
            onRevoke(link.id);
        } finally {
            setRevoking(false);
        }
    }

    return (
        <div className="family-link-row">
            <div className="family-link-info">
                <span className="family-link-name">{link.display_name}</span>
                <span className="family-link-id">
                    {link.member_user_id || link.owner_user_id}
                </span>
            </div>
            <div className="family-link-actions">
                <StatusBadge status={link.status} />
                {link.status === "accepted" && (
                    <button className="family-revoke-btn" onClick={handleRevoke} disabled={revoking}>
                        {revoking ? "…" : "Revoke"}
                    </button>
                )}
            </div>
        </div>
    );
}

export default function FamilyPage() {
    const [links, setLinks] = useState<{ owned_links: FamilyLink[]; member_of: FamilyLink[] } | null>(null);
    const [consolidated, setConsolidated] = useState<ConsolidatedData | null>(null);
    const [loadingLinks, setLoadingLinks] = useState(true);
    const [loadingConsolidated, setLoadingConsolidated] = useState(true);

    // Invite form
    const [inviteMemberId, setInviteMemberId] = useState("");
    const [inviteDisplayName, setInviteDisplayName] = useState("");
    const [inviteToken, setInviteToken] = useState<string | null>(null);
    const [inviting, setInviting] = useState(false);

    // Accept form
    const [acceptToken, setAcceptToken] = useState("");
    const [accepting, setAccepting] = useState(false);
    const [acceptResult, setAcceptResult] = useState<string | null>(null);

    useEffect(() => {
        setLoadingLinks(true);
        fetchFamilyLinks()
            .then(d => setLinks(d))
            .catch(() => {})
            .finally(() => setLoadingLinks(false));

        setLoadingConsolidated(true);
        fetchFamilyConsolidated()
            .then(d => setConsolidated(d as ConsolidatedData))
            .catch(() => {})
            .finally(() => setLoadingConsolidated(false));
    }, []);

    async function handleInvite() {
        if (!inviteMemberId.trim()) return;
        setInviting(true);
        setInviteToken(null);
        try {
            const res = await inviteFamilyMember(inviteMemberId.trim(), inviteDisplayName.trim() || "Family Member");
            setInviteToken(res.consent_token);
            setInviteMemberId("");
            setInviteDisplayName("");
            fetchFamilyLinks().then(d => setLinks(d)).catch(() => {});
        } finally {
            setInviting(false);
        }
    }

    async function handleAccept() {
        if (!acceptToken.trim()) return;
        setAccepting(true);
        setAcceptResult(null);
        try {
            const res = await acceptFamilyInvite(acceptToken.trim());
            setAcceptResult(res.accepted ? "Linked successfully." : `Failed: ${res.reason}`);
            setAcceptToken("");
            if (res.accepted) {
                fetchFamilyLinks().then(d => setLinks(d)).catch(() => {});
                fetchFamilyConsolidated(true).then(d => setConsolidated(d as ConsolidatedData)).catch(() => {});
            }
        } finally {
            setAccepting(false);
        }
    }

    function handleRevoke(id: number) {
        setLinks(prev => prev ? {
            owned_links: prev.owned_links.map(l => l.id === id ? { ...l, status: "revoked" as const } : l),
            member_of: prev.member_of.map(l => l.id === id ? { ...l, status: "revoked" as const } : l),
        } : prev);
    }

    const hasAcceptedLinks = links && (
        links.owned_links.some(l => l.status === "accepted") ||
        links.member_of.some(l => l.status === "accepted")
    );

    return (
        <main className="page-shell">
            <div className="hero">
                <p className="eyebrow">Family Portfolio</p>
                <h1>Multi-Account View</h1>
                <p className="hero-copy">
                    Link family accounts (with explicit consent) to see a consolidated
                    holdings and risk view across the household.
                </p>
            </div>

            {/* Consolidated view */}
            {loadingConsolidated ? (
                <div className="panel" style={{ padding: 24, textAlign: "center" }}>
                    <p style={{ color: "var(--muted)" }}>Loading consolidated view…</p>
                </div>
            ) : consolidated && (
                <>
                    {/* Summary stats */}
                    <div className="panel" style={{ maxWidth: 600 }}>
                        <div className="family-stats-row">
                            <div className="family-stat">
                                <p className="tax-summary-card__label">Total Portfolio</p>
                                <p className="family-stat__value">{fmtInr(consolidated.risk.total_value)}</p>
                            </div>
                            <div className="family-stat">
                                <p className="tax-summary-card__label">Accounts</p>
                                <p className="family-stat__value">{consolidated.risk.account_count}</p>
                            </div>
                            <div className="family-stat">
                                <p className="tax-summary-card__label">Symbols</p>
                                <p className="family-stat__value">{consolidated.risk.symbol_count}</p>
                            </div>
                            <div className="family-stat">
                                <p className="tax-summary-card__label">Top-3 Weight</p>
                                <p className="family-stat__value">{consolidated.risk.top_3_weight_pct.toFixed(1)}%</p>
                            </div>
                        </div>
                    </div>

                    {/* Concentration warnings */}
                    {consolidated.risk.concentration_warnings.length > 0 && (
                        <div className="panel" style={{ padding: 16, borderLeft: "3px solid var(--warning)" }}>
                            {consolidated.risk.concentration_warnings.map((w, i) => (
                                <p key={i} style={{ fontSize: "0.83rem", color: "var(--warning)", margin: i === 0 ? 0 : "6px 0 0" }}>{w}</p>
                            ))}
                        </div>
                    )}

                    {/* Per-account split */}
                    {consolidated.risk.per_account.length > 1 && (
                        <section className="panel">
                            <div className="panel-header">
                                <h2 style={{ margin: 0 }}>Account Breakdown</h2>
                            </div>
                            <div className="family-account-list">
                                {consolidated.risk.per_account.map((acc, i) => (
                                    <div key={i} className="family-account-row">
                                        <span className="family-account-name">{acc.name}</span>
                                        <span className="family-account-value">{fmtInr(acc.total_value)}</span>
                                        <span className="family-account-pct">
                                            {consolidated.risk.total_value > 0
                                                ? ((acc.total_value / consolidated.risk.total_value) * 100).toFixed(1) + "%"
                                                : "—"}
                                        </span>
                                    </div>
                                ))}
                            </div>
                        </section>
                    )}

                    {/* Sector exposure */}
                    {Object.keys(consolidated.risk.sector_exposure).length > 0 && (
                        <section className="panel">
                            <div className="panel-header">
                                <h2 style={{ margin: 0 }}>Sector Exposure</h2>
                            </div>
                            <div className="family-sector-list">
                                {Object.entries(consolidated.risk.sector_exposure).map(([sector, val]) => (
                                    <div key={sector} className="family-sector-row">
                                        <span className="family-sector-name">{sector}</span>
                                        <div className="family-sector-bar-wrap">
                                            <div
                                                className="family-sector-bar"
                                                style={{ width: `${Math.min(100, (val / consolidated.risk.total_value) * 100).toFixed(1)}%` }}
                                            />
                                        </div>
                                        <span className="family-sector-pct">
                                            {consolidated.risk.total_value > 0
                                                ? ((val / consolidated.risk.total_value) * 100).toFixed(1) + "%"
                                                : "—"}
                                        </span>
                                    </div>
                                ))}
                            </div>
                        </section>
                    )}

                    {/* Consolidated holdings table */}
                    {consolidated.holdings.length > 0 && (
                        <section className="panel">
                            <div className="panel-header">
                                <h2 style={{ margin: 0 }}>Consolidated Holdings</h2>
                                <button className="drift-refresh-btn" onClick={() =>
                                    fetchFamilyConsolidated(true).then(d => setConsolidated(d as ConsolidatedData)).catch(() => {})
                                }>Refresh</button>
                            </div>
                            <table className="family-holdings-table">
                                <thead>
                                    <tr>
                                        <th>Symbol</th>
                                        <th style={{ textAlign: "right" }}>Qty</th>
                                        <th style={{ textAlign: "right" }}>Value</th>
                                        <th style={{ textAlign: "right" }}>Weight</th>
                                        <th>Accounts</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {consolidated.holdings.map((h, i) => (
                                        <tr key={i}>
                                            <td className="family-holdings-symbol">{h.symbol}</td>
                                            <td style={{ textAlign: "right", fontSize: "0.83rem" }}>{h.total_qty}</td>
                                            <td style={{ textAlign: "right", fontSize: "0.83rem" }}>{fmtInr(h.total_value)}</td>
                                            <td style={{ textAlign: "right", fontSize: "0.83rem" }}>{h.weight_pct.toFixed(1)}%</td>
                                            <td style={{ fontSize: "0.75rem", color: "var(--muted)" }}>{h.accounts.join(", ")}</td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </section>
                    )}
                </>
            )}

            {/* Link management */}
            <section className="panel">
                <div className="panel-header">
                    <h2 style={{ margin: 0 }}>Linked Accounts</h2>
                </div>

                {loadingLinks ? (
                    <p style={{ color: "var(--muted)", fontSize: "0.85rem" }}>Loading…</p>
                ) : links && (
                    <>
                        {links.owned_links.filter(l => l.status !== "revoked").length > 0 && (
                            <div className="family-links-section">
                                <p className="family-links-section__title">Accounts you linked</p>
                                {links.owned_links.filter(l => l.status !== "revoked").map(l => (
                                    <LinkCard key={l.id} link={l} onRevoke={handleRevoke} />
                                ))}
                            </div>
                        )}
                        {links.member_of.filter(l => l.status !== "revoked").length > 0 && (
                            <div className="family-links-section">
                                <p className="family-links-section__title">You are linked to</p>
                                {links.member_of.filter(l => l.status !== "revoked").map(l => (
                                    <LinkCard key={l.id} link={l} onRevoke={handleRevoke} />
                                ))}
                            </div>
                        )}
                        {!hasAcceptedLinks && links.owned_links.length === 0 && links.member_of.length === 0 && (
                            <p style={{ color: "var(--muted)", fontSize: "0.85rem" }}>No linked accounts yet.</p>
                        )}
                    </>
                )}

                {/* Invite form */}
                <div className="family-invite-form">
                    <p className="family-form-title">Invite a family member</p>
                    <div className="family-form-row">
                        <input
                            className="family-input"
                            placeholder="Their Stoxy user ID"
                            value={inviteMemberId}
                            onChange={e => setInviteMemberId(e.target.value)}
                        />
                        <input
                            className="family-input"
                            placeholder="Display name (e.g. Spouse)"
                            value={inviteDisplayName}
                            onChange={e => setInviteDisplayName(e.target.value)}
                        />
                        <button className="family-invite-btn" onClick={handleInvite} disabled={inviting || !inviteMemberId.trim()}>
                            {inviting ? "Sending…" : "Send Invite"}
                        </button>
                    </div>
                    {inviteToken && (
                        <div className="family-token-box">
                            <p style={{ fontSize: "0.78rem", color: "var(--muted)", margin: "0 0 4px" }}>
                                Share this token with the invitee — they paste it under &ldquo;Accept invite&rdquo; below.
                            </p>
                            <code className="family-token">{inviteToken}</code>
                        </div>
                    )}
                </div>

                {/* Accept form */}
                <div className="family-invite-form" style={{ marginTop: 20 }}>
                    <p className="family-form-title">Accept an invite</p>
                    <div className="family-form-row">
                        <input
                            className="family-input"
                            placeholder="Paste consent token"
                            value={acceptToken}
                            onChange={e => setAcceptToken(e.target.value)}
                        />
                        <button className="family-invite-btn" onClick={handleAccept} disabled={accepting || !acceptToken.trim()}>
                            {accepting ? "Accepting…" : "Accept"}
                        </button>
                    </div>
                    {acceptResult && (
                        <p style={{ fontSize: "0.82rem", marginTop: 8, color: acceptResult.startsWith("Linked") ? "var(--good)" : "var(--critical)" }}>
                            {acceptResult}
                        </p>
                    )}
                </div>
            </section>

            <DisclaimerFooter suffix="Account linking requires explicit consent from each linked member. Either party can revoke access at any time. Consolidated data is for informational purposes only." />
        </main>
    );
}
