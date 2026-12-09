"use client";

import { useEffect, useState } from "react";
import { fetchBrokerAccounts, initiateReauth } from "@/lib/api";

/**
 * Global banner — mounts in dashboard-shell.tsx.
 * Shows when any broker account is 'expired'; prompts re-auth.
 * Dismissible per-session (localStorage) so it doesn't re-appear after the
 * user manually dismisses without reconnecting (they'll see it again next load).
 */
export function DailyReauthBanner() {
    const [show, setShow] = useState(false);
    const [reauthing, setReauthing] = useState(false);

    useEffect(() => {
        const dismissed = sessionStorage.getItem("reauth-banner-dismissed");
        if (dismissed) return;

        fetchBrokerAccounts()
            .then((accounts) => {
                const hasExpired = accounts.some((a) => a.status === "expired");
                setShow(hasExpired);
            })
            .catch(() => {
                // silent — if the API is down we don't want to block the UI
            });
    }, []);

    async function handleReauth() {
        setReauthing(true);
        try {
            const { oauth_url } = await initiateReauth("zerodha");
            window.location.href = oauth_url;
        } catch {
            setReauthing(false);
        }
    }

    function handleDismiss() {
        sessionStorage.setItem("reauth-banner-dismissed", "1");
        setShow(false);
    }

    if (!show) return null;

    return (
        <div className="drb" role="alert" aria-live="polite">
            <div className="drb__inner">
                <svg className="drb__icon" width="18" height="18" viewBox="0 0 18 18" fill="none" aria-hidden="true">
                    <circle cx="9" cy="9" r="8" stroke="#FBBF24" strokeWidth="1.5" />
                    <path d="M9 5.5V9.5" stroke="#FBBF24" strokeWidth="1.5" strokeLinecap="round" />
                    <circle cx="9" cy="12" r="0.75" fill="#FBBF24" />
                </svg>
                <p className="drb__text">
                    Your Zerodha session has expired.{" "}
                    <span className="drb__sub">Holdings will not update until you reconnect.</span>
                </p>
            </div>
            <div className="drb__actions">
                <button
                    className="drb__btn drb__btn--reauth"
                    onClick={handleReauth}
                    disabled={reauthing}
                    aria-busy={reauthing}
                >
                    {reauthing ? "Redirecting…" : "Reconnect"}
                </button>
                <button
                    className="drb__btn drb__btn--dismiss"
                    onClick={handleDismiss}
                    aria-label="Dismiss reconnect banner"
                >
                    Dismiss
                </button>
            </div>

            <style>{`
                .drb {
                    display: flex;
                    align-items: center;
                    justify-content: space-between;
                    gap: 12px;
                    flex-wrap: wrap;
                    padding: 10px 16px;
                    background: rgba(251,191,36,0.08);
                    border-bottom: 1px solid rgba(251,191,36,0.25);
                    font-family: 'IBM Plex Sans', sans-serif;
                }
                .drb__inner {
                    display: flex;
                    align-items: center;
                    gap: 10px;
                    min-width: 0;
                }
                .drb__icon { flex-shrink: 0; }
                .drb__text {
                    font-size: 13px;
                    font-weight: 500;
                    color: #FBBF24;
                    margin: 0;
                    white-space: nowrap;
                    overflow: hidden;
                    text-overflow: ellipsis;
                }
                .drb__sub {
                    font-weight: 400;
                    color: #D97706;
                }
                .drb__actions { display: flex; gap: 8px; flex-shrink: 0; }
                .drb__btn {
                    font-family: inherit;
                    font-size: 12px;
                    font-weight: 600;
                    padding: 6px 14px;
                    border-radius: 5px;
                    border: none;
                    cursor: pointer;
                    min-height: 32px;
                    transition: opacity 150ms ease;
                }
                .drb__btn:hover { opacity: 0.85; }
                .drb__btn:focus-visible { outline: 2px solid #FBBF24; outline-offset: 2px; }
                .drb__btn:disabled { opacity: 0.55; cursor: not-allowed; }
                .drb__btn--reauth { background: #FBBF24; color: #020617; }
                .drb__btn--dismiss {
                    background: transparent;
                    color: #94A3B8;
                    border: 1px solid #334155;
                }
            `}</style>
        </div>
    );
}
