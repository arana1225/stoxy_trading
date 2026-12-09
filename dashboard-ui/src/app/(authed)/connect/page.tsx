"use client";

import { Suspense, useEffect, useState, useCallback, useRef } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import {
    fetchBrokerAccounts, disconnectBroker, initiateReauth, initiateConnect,
    fetchSyncStatus, triggerBrokerSync, fetchHoldings, connectGrowwCredentials,
    type AccountSummary, type SyncStatus,
} from "@/lib/api";
import { BrokerStatusCard } from "@/components/connect/BrokerStatusCard";
import { ConsoleUploadWizard } from "@/components/connect/ConsoleUploadWizard";
import { useAuth } from "@/lib/auth-context";

// ── Broker catalogue ──────────────────────────────────────────────────────────

type BrokerDef = {
    id: string;
    name: string;
    tagline: string;
    color: string;
    logo: React.ReactNode;
    live: boolean;
    comingSoon?: string;
};

function ZerodhaLogo() {
    return (
        <svg width="32" height="32" viewBox="0 0 32 32" fill="none" aria-hidden="true">
            <rect width="32" height="32" rx="8" fill="#387ED1" />
            <path d="M8 17L13.5 22.5L24 11" stroke="#fff" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
    );
}
function UpstoxLogo() {
    return (
        <svg width="32" height="32" viewBox="0 0 32 32" fill="none" aria-hidden="true">
            <rect width="32" height="32" rx="8" fill="#7C3AED" />
            <path d="M10 22L16 10L22 22" stroke="#fff" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" />
            <path d="M12.5 18h7" stroke="#fff" strokeWidth="2" strokeLinecap="round" />
        </svg>
    );
}
function AngelLogo() {
    return (
        <svg width="32" height="32" viewBox="0 0 32 32" fill="none" aria-hidden="true">
            <rect width="32" height="32" rx="8" fill="#E35B2A" />
            <text x="50%" y="58%" dominantBaseline="middle" textAnchor="middle" fill="#fff" fontSize="14" fontWeight="700" fontFamily="system-ui">A</text>
        </svg>
    );
}
function FyersLogo() {
    return (
        <svg width="32" height="32" viewBox="0 0 32 32" fill="none" aria-hidden="true">
            <rect width="32" height="32" rx="8" fill="#1B998B" />
            <text x="50%" y="58%" dominantBaseline="middle" textAnchor="middle" fill="#fff" fontSize="14" fontWeight="700" fontFamily="system-ui">F</text>
        </svg>
    );
}
function DhanLogo() {
    return (
        <svg width="32" height="32" viewBox="0 0 32 32" fill="none" aria-hidden="true">
            <rect width="32" height="32" rx="8" fill="#0D6EFD" />
            <text x="50%" y="58%" dominantBaseline="middle" textAnchor="middle" fill="#fff" fontSize="14" fontWeight="700" fontFamily="system-ui">D</text>
        </svg>
    );
}
function GrowwLogo() {
    return (
        <svg width="32" height="32" viewBox="0 0 32 32" fill="none" aria-hidden="true">
            <rect width="32" height="32" rx="8" fill="#00D09C" />
            <text x="50%" y="58%" dominantBaseline="middle" textAnchor="middle" fill="#fff" fontSize="13" fontWeight="700" fontFamily="system-ui">G</text>
        </svg>
    );
}

const BROKERS: BrokerDef[] = [
    {
        id: "zerodha",
        name: "Zerodha",
        tagline: "Kite Connect — most popular",
        color: "#387ED1",
        logo: <ZerodhaLogo />,
        live: true,
    },
    {
        id: "upstox",
        name: "Upstox",
        tagline: "Upstox API v3",
        color: "#7C3AED",
        logo: <UpstoxLogo />,
        live: true,
    },
    {
        id: "angelone",
        name: "Angel One",
        tagline: "SmartAPI",
        color: "#E35B2A",
        logo: <AngelLogo />,
        live: false,
        comingSoon: "Q3 2026",
    },
    {
        id: "fyers",
        name: "Fyers",
        tagline: "Fyers API v3",
        color: "#1B998B",
        logo: <FyersLogo />,
        live: false,
        comingSoon: "Q3 2026",
    },
    {
        id: "dhan",
        name: "Dhan",
        tagline: "Dhan HQ API",
        color: "#0D6EFD",
        logo: <DhanLogo />,
        live: false,
        comingSoon: "Q4 2026",
    },
    {
        id: "groww",
        name: "Groww",
        tagline: "Groww API — key + TOTP",
        color: "#00D09C",
        logo: <GrowwLogo />,
        live: true,
    },
];

// ── Page ─────────────────────────────────────────────────────────────────────

// ── Error reason → user-facing copy ──────────────────────────────────────────

type StatusMsg = {
    type: "success" | "error";
    title: string;
    body?: string;
    retryBrokerId?: string;   // if set, show a "Try again" button
    persistent?: boolean;     // if true, don't auto-dismiss (used for errors)
};

const BROKER_LABELS: Record<string, string> = {
    zerodha: "Zerodha",
    upstox: "Upstox",
    groww: "Groww",
};

function errorForReason(reason: string, brokerId: string): StatusMsg {
    const brokerName = BROKER_LABELS[brokerId] ?? brokerId;
    switch (reason) {
        case "session_expired":
            return {
                type: "error",
                title: "Login session expired",
                body: `The ${brokerName} login page was open too long and the session timed out. This is normal — click below to try again.`,
                retryBrokerId: brokerId,
                persistent: true,
            };
        case "invalid_state":
            return {
                type: "error",
                title: "Connection could not be verified",
                body: "The link may have expired or was opened in a different browser tab. Please start a fresh connection.",
                retryBrokerId: brokerId,
                persistent: true,
            };
        case "invalid_api_key":
            return {
                type: "error",
                title: "Invalid API key",
                body: `The ${brokerName} API key configured on the server is invalid. Please contact support or check your .env configuration.`,
                persistent: true,
            };
        default:
            return {
                type: "error",
                title: "Connection failed",
                body: "Something went wrong during the broker handshake. Please try again.",
                retryBrokerId: brokerId,
                persistent: true,
            };
    }
}

// ── Page ─────────────────────────────────────────────────────────────────────

function ConnectPageInner() {
    const router = useRouter();
    const searchParams = useSearchParams();
    const { refreshBrokerStatus } = useAuth();
    const [accounts, setAccounts] = useState<AccountSummary[]>([]);
    const [loading, setLoading] = useState(true);
    const [connecting, setConnecting] = useState<string | null>(null);
    const [importDone, setImportDone] = useState(false);
    const [importRows, setImportRows] = useState(0);
    const [statusMsg, setStatusMsg] = useState<StatusMsg | null>(null);
    const [syncStatus, setSyncStatus] = useState<SyncStatus | null>(null);
    const [syncing, setSyncing] = useState(false);
    const [holdings, setHoldings] = useState<{ symbol: string; qty: number; avg_price: number; ltp: number; pnl: number }[]>([]);
    const [showBrokerPicker, setShowBrokerPicker] = useState(false);
    // Groww credential-connect (not a redirect broker)
    const [growwOpen, setGrowwOpen] = useState(false);
    const [growwApiKey, setGrowwApiKey] = useState("");
    const [growwSeed, setGrowwSeed] = useState("");
    const [growwBusy, setGrowwBusy] = useState(false);
    const [growwErr, setGrowwErr] = useState<string | null>(null);
    const pollRef = useRef<ReturnType<typeof setTimeout> | null>(null);

    const loadAccounts = useCallback(async () => {
        setLoading(true);
        try {
            const data = await fetchBrokerAccounts();
            setAccounts(data);
        } catch {
            // silent — empty state handles it
        } finally {
            setLoading(false);
        }
    }, []);

    const loadSyncStatus = useCallback(async (broker = "zerodha") => {
        try {
            const s = await fetchSyncStatus(broker);
            setSyncStatus(s);
            if (s.holdings_count > 0) {
                setSyncing(false);
                const h = await fetchHoldings();
                setHoldings(h.holdings.map(x => ({
                    symbol: x.symbol,
                    qty: x.qty,
                    avg_price: x.avg_price,
                    ltp: x.ltp,
                    pnl: x.pnl,
                })));
            }
        } catch {
            // silent
        }
    }, []);

    // Poll sync status until holdings appear (up to ~30 s after connect)
    const startSyncPoll = useCallback((broker = "zerodha") => {
        setSyncing(true);
        let attempts = 0;
        const poll = async () => {
            attempts++;
            const s = await fetchSyncStatus(broker).catch(() => null);
            if (s && s.holdings_count > 0) {
                setSyncing(false);
                setSyncStatus(s);
                const h = await fetchHoldings().catch(() => null);
                if (h) setHoldings(h.holdings.map(x => ({
                    symbol: x.symbol,
                    qty: x.qty,
                    avg_price: x.avg_price,
                    ltp: x.ltp,
                    pnl: x.pnl,
                })));
                return;
            }
            if (attempts < 10) {
                pollRef.current = setTimeout(poll, 3000);
            } else {
                setSyncing(false);
            }
        };
        pollRef.current = setTimeout(poll, 2000);
    }, []);

    useEffect(() => () => { if (pollRef.current) clearTimeout(pollRef.current); }, []);

    useEffect(() => {
        const status = searchParams.get("status");
        const brokerId = searchParams.get("broker") ?? "zerodha";
        const brokerName = BROKER_LABELS[brokerId] ?? brokerId;
        if (status === "ok") {
            setStatusMsg({ type: "success", title: `${brokerName} connected — syncing your portfolio…` });
            router.replace("/connect");
            loadAccounts();
            refreshBrokerStatus();
            startSyncPoll(brokerId);
        } else if (status === "error") {
            const reason = searchParams.get("reason") ?? "unknown";
            setStatusMsg(errorForReason(reason, brokerId));
            router.replace("/connect");
        } else if (status === "cancelled") {
            setStatusMsg({
                type: "error",
                title: `${brokerName} login was cancelled.`,
                body: "You can try again whenever you're ready.",
                retryBrokerId: brokerId,
                persistent: true,
            });
            router.replace("/connect");
        }
    }, [searchParams, router, loadAccounts, startSyncPoll, refreshBrokerStatus]);

    useEffect(() => {
        loadAccounts().then(() => {
            // On initial page load, if already connected load current sync state + holdings
            loadSyncStatus("zerodha");
        });
    }, [loadAccounts, loadSyncStatus]);

    // Only auto-dismiss success toasts; errors stay until dismissed or retried.
    useEffect(() => {
        if (!statusMsg || statusMsg.persistent) return;
        const t = setTimeout(() => setStatusMsg(null), 5000);
        return () => clearTimeout(t);
    }, [statusMsg]);

    async function handleConnect(brokerId: string) {
        setConnecting(brokerId);
        try {
            const { oauth_url } = await initiateConnect(brokerId);
            window.location.href = oauth_url;
        } catch (err: unknown) {
            const msg = err instanceof Error ? err.message : "Connection failed";
            setStatusMsg({
                type: "error",
                title: "Could not start connection",
                body: `${msg}. Make sure the backend is running and the broker API keys are configured.`,
                persistent: true,
            });
            setConnecting(null);
        }
    }

    async function handleGrowwConnect(e?: React.FormEvent) {
        e?.preventDefault();
        const apiKey = growwApiKey.trim();
        const seed = growwSeed.trim();
        if (!apiKey || !seed) {
            setGrowwErr("Enter both your Groww API key and TOTP secret.");
            return;
        }
        setGrowwBusy(true);
        setGrowwErr(null);
        try {
            await connectGrowwCredentials(apiKey, seed);
            setGrowwOpen(false);
            setGrowwApiKey("");
            setGrowwSeed("");
            setStatusMsg({ type: "success", title: "Groww connected — syncing your portfolio…" });
            await loadAccounts();
            refreshBrokerStatus();
            startSyncPoll("groww");
        } catch (err: unknown) {
            // Prefer the backend's friendly detail message over axios's generic text.
            let msg = "Could not connect to Groww. Check your API key and TOTP secret.";
            const anyErr = err as { response?: { data?: { detail?: { message?: string } | string } } };
            const detail = anyErr?.response?.data?.detail;
            if (typeof detail === "string") msg = detail;
            else if (detail?.message) msg = detail.message;
            setGrowwErr(msg);
        } finally {
            setGrowwBusy(false);
        }
    }

    async function handleReauth(brokerId: string) {
        setConnecting(brokerId);
        try {
            const { oauth_url } = await initiateReauth(brokerId);
            window.location.href = oauth_url;
        } catch {
            setStatusMsg({
                type: "error",
                title: "Re-authentication failed",
                body: "Could not start the re-auth flow. Please try again.",
                retryBrokerId: brokerId,
                persistent: true,
            });
            setConnecting(null);
        }
    }

    async function handleDisconnect(brokerId: string, brokerName: string) {
        if (!confirm(`Disconnect ${brokerName}? This will delete your tokens and holdings snapshots.`)) return;
        try {
            await disconnectBroker(brokerId);
            setAccounts((prev) => prev.filter((a) => a.broker !== brokerId));
            refreshBrokerStatus();
            setStatusMsg({ type: "success", title: `${brokerName} disconnected.` });
        } catch {
            setStatusMsg({ type: "error", title: "Disconnect failed. Please try again.", persistent: true });
        }
    }

    const zerodhaAccount = accounts.find((a) => a.broker === "zerodha") ?? null;
    const upstoxAccount = accounts.find((a) => a.broker === "upstox") ?? null;
    const zerodhaConnected = zerodhaAccount !== null;
    const anyConnected = accounts.length > 0;

    // A row exists but its token is dead (expired daily / revoked) with none live. The
    // portfolio can't be analysed until re-auth (/portfolio bounces back here with a
    // stale-data banner), so we must lead with Reconnect — NOT the "portfolio is live"
    // hub + a Portfolio Intelligence button that just loops back here.
    const anyActive = accounts.some((a) => a.status === "active");
    const needsReauth = anyConnected && !anyActive;
    const reconnectAccount = accounts.find((a) => a.status === "expired") ?? accounts[0] ?? null;
    const reconnectBroker = reconnectAccount?.broker ?? "zerodha";
    const reconnectBrokerName = BROKER_LABELS[reconnectBroker] ?? reconnectBroker;

    const holdingsValue = holdings.reduce((sum, h) => sum + h.ltp * h.qty, 0);
    const fmtValue = (v: number) =>
        v >= 10_000_000 ? `₹${(v / 10_000_000).toFixed(2)} Cr`
        : v >= 100_000 ? `₹${(v / 100_000).toFixed(2)} L`
        : `₹${v.toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;

    // Broker chooser grid — primary onboarding when disconnected, collapsed
    // behind "Connect another broker" once at least one account is live.
    const brokerGrid = (
        <div style={styles.grid}>
            {BROKERS.map((broker) => {
                const account = accounts.find((a) => a.broker === broker.id) ?? null;
                const isConnected = account !== null;
                const isBusy = connecting === broker.id;

                return (
                    <div
                        key={broker.id}
                        style={{
                            ...styles.card,
                            opacity: broker.live ? 1 : 0.6,
                            borderColor: isConnected ? broker.color + "66" : "rgba(255,255,255,0.06)",
                        }}
                        aria-label={`${broker.name} — ${isConnected ? "connected" : broker.live ? "not connected" : "coming soon"}`}
                    >
                        <div style={styles.cardHead}>
                            <div style={styles.cardLogo}>{broker.logo}</div>
                            <div style={{ flex: 1, minWidth: 0 }}>
                                <p style={styles.cardName}>{broker.name}</p>
                                <p style={styles.cardTagline}>{broker.tagline}</p>
                            </div>
                            {isConnected && (
                                <span style={{ ...styles.badge, background: "rgba(34,197,94,0.12)", color: "#22C55E" }}>
                                    Connected
                                </span>
                            )}
                            {!broker.live && !isConnected && (
                                <span style={{ ...styles.badge, background: "rgba(255,255,255,0.05)", color: "rgba(255,255,255,0.3)" }}>
                                    {broker.comingSoon}
                                </span>
                            )}
                        </div>

                        {broker.live && (
                            <div style={styles.cardActions}>
                                {isConnected ? (
                                    <>
                                        <button
                                            style={{ ...styles.btnGhost, color: "#94A3B8" }}
                                            onClick={() => handleReauth(broker.id)}
                                            disabled={isBusy}
                                            aria-label={`Re-authenticate ${broker.name}`}
                                        >
                                            Re-auth
                                        </button>
                                        <button
                                            style={{ ...styles.btnGhost, color: "#EF4444", borderColor: "rgba(239,68,68,0.25)" }}
                                            onClick={() => handleDisconnect(broker.id, broker.name)}
                                            disabled={isBusy}
                                            aria-label={`Disconnect ${broker.name}`}
                                        >
                                            Disconnect
                                        </button>
                                    </>
                                ) : (
                                    <button
                                        style={{ ...styles.btnPrimary, background: broker.color, opacity: isBusy ? 0.6 : 1 }}
                                        onClick={() => broker.id === "groww" ? setGrowwOpen(true) : handleConnect(broker.id)}
                                        disabled={isBusy}
                                        aria-busy={isBusy}
                                        aria-label={`Connect ${broker.name}`}
                                    >
                                        {isBusy ? "Redirecting…" : `Connect ${broker.name} →`}
                                    </button>
                                )}
                            </div>
                        )}

                        {!broker.live && (
                            <p style={styles.soonNote}>Notify me when available</p>
                        )}
                    </div>
                );
            })}
        </div>
    );

    return (
        <main style={styles.page}>
            {/* Status banner */}
            {statusMsg && (
                <div
                    style={{
                        ...styles.toast,
                        background: statusMsg.type === "success" ? "rgba(34,197,94,0.10)" : "rgba(239,68,68,0.10)",
                        borderBottom: `1px solid ${statusMsg.type === "success" ? "rgba(34,197,94,0.2)" : "rgba(239,68,68,0.2)"}`,
                        flexDirection: "column",
                        alignItems: "flex-start",
                        gap: "6px",
                        padding: statusMsg.body ? "14px 20px" : "12px 20px",
                    }}
                    role="alert"
                    aria-live="assertive"
                >
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", width: "100%", gap: 12 }}>
                        <span style={{
                            fontSize: "0.85rem",
                            fontWeight: 600,
                            color: statusMsg.type === "success" ? "#22C55E" : "#EF4444",
                            fontFamily: "var(--font-body), sans-serif",
                        }}>
                            {statusMsg.type === "error" ? "⚠ " : "✓ "}{statusMsg.title}
                        </span>
                        <button
                            onClick={() => setStatusMsg(null)}
                            style={{ background: "none", border: "none", cursor: "pointer", color: "rgba(255,255,255,0.3)", fontSize: "1.1rem", lineHeight: 1, padding: "0 4px", flexShrink: 0 }}
                            aria-label="Dismiss"
                        >
                            ×
                        </button>
                    </div>
                    {statusMsg.body && (
                        <p style={{ margin: 0, fontSize: "0.8rem", color: "rgba(248,250,252,0.55)", lineHeight: 1.5, fontFamily: "var(--font-body), sans-serif" }}>
                            {statusMsg.body}
                        </p>
                    )}
                    {statusMsg.retryBrokerId && (
                        <button
                            style={{
                                marginTop: 6,
                                padding: "8px 16px",
                                background: "rgba(239,68,68,0.15)",
                                border: "1px solid rgba(239,68,68,0.3)",
                                borderRadius: "8px",
                                color: "#EF4444",
                                fontSize: "0.8rem",
                                fontWeight: 600,
                                cursor: "pointer",
                                fontFamily: "var(--font-body), sans-serif",
                            }}
                            onClick={() => {
                                setStatusMsg(null);
                                handleConnect(statusMsg.retryBrokerId!);
                            }}
                        >
                            Try connecting {BROKER_LABELS[statusMsg.retryBrokerId] ?? statusMsg.retryBrokerId} again →
                        </button>
                    )}
                </div>
            )}

            <div style={styles.inner}>
                {anyConnected ? (
                    needsReauth ? (
                        <header style={styles.header}>
                            <p style={{ ...styles.eyebrow, color: "#EF4444" }}>Session expired</p>
                            <h1 style={styles.title}>Reconnect your broker</h1>
                            <p style={styles.subtitle}>
                                Your {reconnectBrokerName} session expired — broker tokens refresh
                                once a day, which is normal and keeps your account secure. Reconnect
                                to sync today&apos;s holdings and prices before Stoxy analyses them.
                            </p>
                        </header>
                    ) : (
                        <header style={styles.header}>
                            <p style={styles.eyebrow}>Your Brokerage</p>
                            <h1 style={styles.title}>You&apos;re connected</h1>
                            <p style={styles.subtitle}>
                                Your holdings sync automatically — and Stoxy analyses them for you.
                                Open your Intelligence Hub for concentration risk, sector tilt, and
                                benchmark-relative returns.
                            </p>
                        </header>
                    )
                ) : (
                    <header style={styles.header}>
                        <p style={styles.eyebrow}>Broker Connection</p>
                        <h1 style={styles.title}>Connect your broker</h1>
                        <p style={styles.subtitle}>
                            Stoxy reads your holdings and trade history in <strong>read-only mode</strong>.
                            No orders can be placed. Tokens are encrypted at rest. Data stays in India.
                        </p>
                    </header>
                )}

                {/* Add-another-broker action — surfaced near the top so it's easy to notice */}
                {anyConnected && (
                    <div style={{ marginBottom: 24 }}>
                        <button
                            style={styles.addBrokerBtn}
                            onClick={() => setShowBrokerPicker((v) => !v)}
                            aria-expanded={showBrokerPicker}
                            aria-controls="broker-picker"
                        >
                            {showBrokerPicker ? "− Hide broker list" : "+ Connect another broker"}
                        </button>
                        {showBrokerPicker && (
                            <section id="broker-picker" style={{ ...styles.hubCard, marginTop: 14 }} aria-label="Connect another broker">
                                <p style={{ ...styles.eyebrow, color: "#94A3B8", margin: "0 0 12px" }}>Add a brokerage</p>
                                {brokerGrid}
                            </section>
                        )}
                    </div>
                )}

                {anyConnected ? (
                    <div style={{ display: "flex", flexDirection: "column", gap: 24 }}>
                        {/* PRIMARY: reconnect when the token is dead, else the intelligence hub */}
                        {needsReauth ? (
                            <section style={styles.hubCard} aria-label="Reconnect broker">
                                <p style={{ ...styles.eyebrow, color: "#EF4444", margin: "0 0 6px" }}>Action needed</p>
                                <p style={{ margin: 0, fontSize: 20, fontWeight: 700, color: "#F8FAFC" }}>
                                    Reconnect {reconnectBrokerName} to see your portfolio
                                </p>
                                <p style={{ margin: "10px 0 0", fontSize: 13, color: "#94A3B8", lineHeight: 1.6, maxWidth: 460 }}>
                                    Broker tokens expire once a day (around 6&nbsp;AM IST) to keep your account
                                    secure. Reconnect to pull today&apos;s holdings and prices — it takes a few seconds.
                                </p>
                                <div style={{ marginTop: 18 }}>
                                    <button
                                        style={{ ...styles.btnPrimary, background: "#22C55E", fontSize: 14, padding: "12px 20px" }}
                                        onClick={() => handleReauth(reconnectBroker)}
                                        disabled={connecting === reconnectBroker}
                                        aria-busy={connecting === reconnectBroker}
                                    >
                                        {connecting === reconnectBroker ? "Redirecting…" : `Reconnect ${reconnectBrokerName} →`}
                                    </button>
                                </div>
                            </section>
                        ) : (
                        <section style={styles.hubCard} aria-label="Portfolio intelligence">
                            <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: 20 }}>
                                <div style={{ minWidth: 0, flex: 1 }}>
                                    <p style={{ ...styles.eyebrow, color: "#22C55E", margin: "0 0 6px" }}>Your portfolio is live</p>
                                    <p style={{ margin: 0, fontSize: 24, fontWeight: 700, color: "#F8FAFC", fontVariantNumeric: "tabular-nums" }}>
                                        {holdings.length > 0 ? fmtValue(holdingsValue) : syncing ? "Syncing…" : "—"}
                                        {holdings.length > 0 && (
                                            <span style={{ fontSize: 13, fontWeight: 500, color: "#64748B", marginLeft: 10 }}>
                                                across {holdings.length} holding{holdings.length !== 1 ? "s" : ""}
                                            </span>
                                        )}
                                    </p>
                                    <p style={{ margin: "10px 0 0", fontSize: 13, color: "#94A3B8", lineHeight: 1.6, maxWidth: 440 }}>
                                        We don&apos;t just mirror your broker — we analyse it. Concentration risk,
                                        NIFTY beta, sector tilt, factor sensitivities, and returns vs benchmark.
                                    </p>
                                </div>
                                <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                                    <button
                                        style={{ ...styles.btnPrimary, background: "#22C55E", fontSize: 14, padding: "12px 20px" }}
                                        onClick={() => router.push("/portfolio")}
                                    >
                                        View Portfolio Intelligence →
                                    </button>
                                    <button style={styles.btnGhost} onClick={() => router.push("/mirror")}>
                                        Open Mirror (trade analysis)
                                    </button>
                                </div>
                            </div>
                        </section>
                        )}

                        {/* Zerodha account status + sync + holdings preview */}
                        {zerodhaConnected && !loading && (
                            <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
                                <BrokerStatusCard
                                    account={zerodhaAccount}
                                    loading={false}
                                    onReauth={() => handleReauth("zerodha")}
                                    onDisconnect={() => handleDisconnect("zerodha", "Zerodha")}
                                />

                                {/* Auto-sync status bar */}
                                <div style={styles.syncBar} aria-live="polite">
                                    {syncing ? (
                                        <span style={{ color: "#EAB308", fontSize: 13 }}>
                                            ⟳ Syncing your portfolio from Zerodha…
                                        </span>
                                    ) : syncStatus && syncStatus.holdings_count > 0 ? (
                                        <span style={{ color: "#22C55E", fontSize: 13, display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                                            ✓ {syncStatus.holdings_count} holdings synced
                                            {syncStatus.trade_rows_today > 0 && ` · ${syncStatus.trade_rows_today} trades today`}
                                            {syncStatus.last_synced_at && (
                                                <span style={{ color: "#64748B", fontSize: 11 }}>
                                                    as of {new Date(syncStatus.last_synced_at + "Z").toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })}
                                                </span>
                                            )}
                                            <button
                                                style={{ ...styles.btnGhost, fontSize: 11, padding: "4px 10px", minHeight: 0 }}
                                                onClick={async () => {
                                                    setSyncing(true);
                                                    await triggerBrokerSync("zerodha").catch(() => null);
                                                    startSyncPoll("zerodha");
                                                }}
                                                aria-label="Refresh portfolio data"
                                            >
                                                Refresh
                                            </button>
                                        </span>
                                    ) : (
                                        <span style={{ color: "#64748B", fontSize: 13 }}>
                                            Portfolio data not yet synced.{" "}
                                            <button
                                                style={{ background: "none", border: "none", color: "#22C55E", cursor: "pointer", fontSize: 13, padding: 0 }}
                                                onClick={async () => {
                                                    setSyncing(true);
                                                    await triggerBrokerSync("zerodha").catch(() => null);
                                                    startSyncPoll("zerodha");
                                                }}
                                            >
                                                Sync now
                                            </button>
                                        </span>
                                    )}
                                </div>
                            </div>
                        )}

                        {/* Optional: import history to unlock full Mirror */}
                        <section style={styles.hubCard} aria-label="Import trade history">
                            {!importDone ? (
                                <>
                                    <p style={{ ...styles.eyebrow, margin: "0 0 6px", color: "#94A3B8" }}>Optional · Unlock Mirror</p>
                                    <p style={{ margin: "0 0 14px", fontSize: 13, color: "#64748B", lineHeight: 1.6 }}>
                                        Your holdings already power the analysis above. To unlock{" "}
                                        <strong style={{ color: "#94A3B8" }}>Mirror</strong> — return attribution,
                                        behavioural patterns, and hidden edges — import your Zerodha Console trade
                                        history once. New trades sync automatically afterwards, no repeat uploads.
                                    </p>
                                    <ConsoleUploadWizard
                                        onComplete={(rows) => {
                                            setImportDone(true);
                                            setImportRows(rows);
                                            setStatusMsg({ type: "success", title: `${rows.toLocaleString("en-IN")} historical trades imported — Mirror is ready.` });
                                        }}
                                    />
                                </>
                            ) : (
                                <>
                                    <p style={{ ...styles.eyebrow, color: "#22C55E", margin: "0 0 8px" }}>Mirror is ready</p>
                                    <h3 style={{ fontSize: 20, fontWeight: 700, color: "#F8FAFC", margin: "0 0 10px" }}>
                                        {importRows.toLocaleString("en-IN")} trades analysed
                                    </h3>
                                    <p style={{ fontSize: 13, color: "#94A3B8", margin: "0 0 18px", lineHeight: 1.6 }}>
                                        FIFO attribution, behavioural pattern classification, and edge-finder complete.
                                    </p>
                                    <button style={styles.btnPrimary} onClick={() => router.push("/mirror")}>
                                        Open Mirror →
                                    </button>
                                </>
                            )}
                        </section>

                        {/* Broker picker moved up to the header action (see "+ Connect another broker") */}
                    </div>
                ) : (
                    <section aria-label="Available brokers">
                        {brokerGrid}
                    </section>
                )}

                {/* Privacy note */}
                <p style={styles.privacyNote}>
                    Read-only scope &nbsp;·&nbsp; No order placement &nbsp;·&nbsp; Encrypted tokens &nbsp;·&nbsp; Data hosted in India (ap-south-1)
                </p>

                {/* Upstox detail section */}
                {upstoxAccount && !loading && (
                    <section style={{ marginTop: 32 }} aria-label="Upstox connection details">
                        <h2 style={{ ...styles.title, fontSize: 20, marginBottom: 16 }}>Upstox account</h2>
                        <div style={styles.accountRow}>
                            <div>
                                <p style={{ margin: 0, fontSize: 13, fontWeight: 600, color: "#F8FAFC" }}>
                                    Upstox · {upstoxAccount.broker_user_id}
                                </p>
                                <p style={{ margin: "2px 0 0", fontSize: 11, color: "#64748B" }}>
                                    {upstoxAccount.status}
                                </p>
                            </div>
                            <button
                                style={{ ...styles.btnGhost, color: "#EF4444", borderColor: "rgba(239,68,68,0.3)", fontSize: 12 }}
                                onClick={() => handleDisconnect("upstox", "Upstox")}
                            >
                                Disconnect
                            </button>
                        </div>
                    </section>
                )}
            </div>

            {/* Groww credential-entry modal (Groww is not a redirect broker) */}
            {growwOpen && (
                <div
                    style={styles.modalOverlay}
                    role="dialog"
                    aria-modal="true"
                    aria-labelledby="groww-modal-title"
                    onClick={() => !growwBusy && setGrowwOpen(false)}
                >
                    <form style={styles.modalCard} onClick={(e) => e.stopPropagation()} onSubmit={handleGrowwConnect}>
                        <div style={{ display: "flex", alignItems: "center", gap: 12, marginBottom: 10 }}>
                            <GrowwLogo />
                            <h2 id="groww-modal-title" style={{ margin: 0, fontSize: 18, fontWeight: 700, color: "#F8FAFC" }}>
                                Connect Groww
                            </h2>
                        </div>
                        <p style={{ margin: "0 0 18px", fontSize: 13, color: "#94A3B8", lineHeight: 1.6 }}>
                            Groww connects with an API key — there&apos;s no login redirect. Create one on your{" "}
                            <a href="https://groww.in/trade-api" target="_blank" rel="noopener noreferrer" style={{ color: "#00D09C" }}>
                                Groww API keys page
                            </a>{" "}
                            (choose <strong style={{ color: "#CBD5E1" }}>TOTP mode</strong>), then paste the API key and TOTP
                            secret below. Stoxy stores them encrypted and uses them <strong style={{ color: "#CBD5E1" }}>read-only</strong> to
                            sync your holdings — never to place orders — and refreshes the daily token for you.
                        </p>

                        <label htmlFor="groww-api-key" style={styles.fieldLabel}>API key</label>
                        <input
                            id="groww-api-key"
                            type="text"
                            autoComplete="off"
                            spellCheck={false}
                            value={growwApiKey}
                            onChange={(e) => setGrowwApiKey(e.target.value)}
                            placeholder="Your Groww API key"
                            style={styles.field}
                            disabled={growwBusy}
                        />

                        <label htmlFor="groww-totp" style={{ ...styles.fieldLabel, marginTop: 12 }}>TOTP secret</label>
                        <input
                            id="groww-totp"
                            type="password"
                            autoComplete="off"
                            spellCheck={false}
                            value={growwSeed}
                            onChange={(e) => setGrowwSeed(e.target.value)}
                            placeholder="Base32 TOTP seed"
                            style={styles.field}
                            disabled={growwBusy}
                        />

                        {growwErr && (
                            <p role="alert" style={{ margin: "12px 0 0", fontSize: 12.5, color: "#EF4444", lineHeight: 1.5 }}>
                                {growwErr}
                            </p>
                        )}

                        <div style={{ display: "flex", gap: 10, marginTop: 20, justifyContent: "flex-end" }}>
                            <button type="button" style={styles.btnGhost} onClick={() => setGrowwOpen(false)} disabled={growwBusy}>
                                Cancel
                            </button>
                            <button
                                type="submit"
                                style={{ ...styles.btnPrimary, background: "#00D09C", opacity: growwBusy ? 0.6 : 1 }}
                                disabled={growwBusy}
                                aria-busy={growwBusy}
                            >
                                {growwBusy ? "Connecting…" : "Connect Groww →"}
                            </button>
                        </div>
                    </form>
                </div>
            )}
        </main>
    );
}

// ── Styles ────────────────────────────────────────────────────────────────────

const styles: Record<string, React.CSSProperties> = {
    page: {
        minHeight: "100vh",
        background: "#020617",
        color: "#F8FAFC",
        fontFamily: "'IBM Plex Sans', system-ui, sans-serif",
        padding: "0 0 64px",
    },
    toast: {
        padding: "10px 16px",
        fontSize: 13,
        fontWeight: 500,
        textAlign: "center",
    },
    inner: {
        maxWidth: 760,
        margin: "0 auto",
        padding: "48px 24px 0",
    },
    header: {
        marginBottom: 40,
    },
    eyebrow: {
        fontSize: 11,
        fontWeight: 600,
        letterSpacing: "1.2px",
        textTransform: "uppercase" as const,
        color: "#22C55E",
        margin: "0 0 8px",
    },
    title: {
        fontSize: 28,
        fontWeight: 700,
        margin: "0 0 12px",
        lineHeight: 1.2,
        color: "#F8FAFC",
    },
    subtitle: {
        fontSize: 14,
        color: "#64748B",
        margin: 0,
        lineHeight: 1.6,
    },
    grid: {
        display: "grid",
        gridTemplateColumns: "repeat(auto-fill, minmax(220px, 1fr))",
        gap: 12,
    },
    card: {
        background: "#0F172A",
        border: "1px solid rgba(255,255,255,0.06)",
        borderRadius: 12,
        padding: 16,
        display: "flex",
        flexDirection: "column" as const,
        gap: 14,
        transition: "border-color 150ms ease",
    },
    cardHead: {
        display: "flex",
        alignItems: "center",
        gap: 12,
    },
    cardLogo: {
        flexShrink: 0,
    },
    cardName: {
        margin: 0,
        fontSize: 14,
        fontWeight: 600,
        color: "#F8FAFC",
    },
    cardTagline: {
        margin: "2px 0 0",
        fontSize: 11,
        color: "#64748B",
    },
    badge: {
        flexShrink: 0,
        fontSize: 10,
        fontWeight: 700,
        letterSpacing: "0.5px",
        textTransform: "uppercase" as const,
        padding: "2px 8px",
        borderRadius: 4,
        whiteSpace: "nowrap" as const,
    },
    cardActions: {
        display: "flex",
        gap: 8,
        flexWrap: "wrap" as const,
    },
    btnPrimary: {
        fontFamily: "inherit",
        fontSize: 13,
        fontWeight: 600,
        padding: "9px 16px",
        borderRadius: 8,
        border: "none",
        cursor: "pointer",
        color: "#fff",
        minHeight: 38,
        transition: "opacity 150ms ease",
        whiteSpace: "nowrap" as const,
    },
    btnGhost: {
        fontFamily: "inherit",
        fontSize: 12,
        fontWeight: 500,
        padding: "8px 14px",
        borderRadius: 8,
        background: "transparent",
        border: "1px solid rgba(255,255,255,0.1)",
        color: "#94A3B8",
        cursor: "pointer",
        minHeight: 36,
        transition: "background 120ms ease",
        whiteSpace: "nowrap" as const,
    },
    soonNote: {
        margin: 0,
        fontSize: 11,
        color: "rgba(255,255,255,0.18)",
        cursor: "default",
        textAlign: "center" as const,
    },
    privacyNote: {
        marginTop: 16,
        fontSize: 11,
        color: "#334155",
        textAlign: "center" as const,
        lineHeight: 1.5,
    },
    steps: {
        display: "flex",
        flexDirection: "column" as const,
    },
    mirrorTeaser: {
        background: "#0F172A",
        border: "1px solid #1E293B",
        borderRadius: 12,
        padding: 24,
    },
    hubCard: {
        background: "#0F172A",
        border: "1px solid #1E293B",
        borderRadius: 14,
        padding: 24,
    },
    addBrokerBtn: {
        fontFamily: "inherit",
        fontSize: 13,
        fontWeight: 600,
        padding: "10px 18px",
        borderRadius: 10,
        background: "rgba(34,197,94,0.08)",
        border: "1px solid rgba(34,197,94,0.35)",
        color: "#22C55E",
        cursor: "pointer",
        minHeight: 44,
        transition: "background 120ms ease",
    },
    syncBar: {
        padding: "10px 14px",
        background: "#0F172A",
        border: "1px solid #1E293B",
        borderRadius: 8,
        display: "flex",
        alignItems: "center",
        gap: 10,
    },
    holdingsTable: {
        background: "#0F172A",
        border: "1px solid #1E293B",
        borderRadius: 10,
        padding: "14px 16px",
    },
    holdingRow: {
        display: "flex",
        alignItems: "center",
        gap: 12,
        padding: "8px 0",
        borderBottom: "1px solid #1E293B",
    },
    accountRow: {
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        padding: "14px 16px",
        background: "#0F172A",
        border: "1px solid #1E293B",
        borderRadius: 10,
    },
    modalOverlay: {
        position: "fixed",
        inset: 0,
        background: "rgba(2,6,23,0.72)",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: 20,
        zIndex: 1000,
    },
    modalCard: {
        width: "100%",
        maxWidth: 460,
        background: "#0F172A",
        border: "1px solid #1E293B",
        borderRadius: 16,
        padding: 24,
    },
    fieldLabel: {
        display: "block",
        fontSize: 12,
        fontWeight: 600,
        color: "#94A3B8",
        margin: "0 0 6px",
    },
    field: {
        width: "100%",
        boxSizing: "border-box",
        padding: "10px 12px",
        borderRadius: 9,
        border: "1px solid #1E293B",
        background: "#020617",
        color: "#F8FAFC",
        fontSize: 14,
        fontFamily: "inherit",
        minHeight: 44,
    },
};

export default function ConnectPage() {
    return (
        <Suspense fallback={
            <main style={{ minHeight: "100vh", background: "#020617", display: "flex", alignItems: "center", justifyContent: "center" }}>
                <p style={{ color: "#64748B", fontFamily: "system-ui", fontSize: 14 }}>Loading…</p>
            </main>
        }>
            <ConnectPageInner />
        </Suspense>
    );
}
