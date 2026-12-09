"use client";

import { useState } from "react";
import { initiateConnect } from "@/lib/api";

export function ConnectBrokerButton() {
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);

    async function handleConnect() {
        setLoading(true);
        setError(null);
        try {
            const { oauth_url } = await initiateConnect("zerodha");
            // Redirect to Kite login; callback will redirect back to /connect?status=ok
            window.location.href = oauth_url;
        } catch {
            setError("Failed to initiate connection. Please try again.");
            setLoading(false);
        }
    }

    return (
        <div className="cbb-wrap">
            <button
                className="cbb-btn"
                onClick={handleConnect}
                disabled={loading}
                aria-busy={loading}
                aria-label="Connect Zerodha account via OAuth"
            >
                {loading ? (
                    <>
                        <span className="cbb-spinner" aria-hidden="true" />
                        Redirecting to Kite…
                    </>
                ) : (
                    <>
                        <svg width="18" height="18" viewBox="0 0 18 18" fill="none" aria-hidden="true">
                            <rect width="18" height="18" rx="4" fill="#387ED1" />
                            <path d="M4 9.5L7.5 13L14 6" stroke="#fff" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
                        </svg>
                        Connect Zerodha
                    </>
                )}
            </button>
            {error && (
                <p className="cbb-error" role="alert">{error}</p>
            )}

            <style>{`
                .cbb-wrap { display: inline-flex; flex-direction: column; gap: 8px; align-items: flex-start; }
                .cbb-btn {
                    font-family: 'IBM Plex Sans', sans-serif;
                    font-size: 14px;
                    font-weight: 600;
                    display: inline-flex;
                    align-items: center;
                    gap: 8px;
                    padding: 10px 20px;
                    background: #22C55E;
                    color: #020617;
                    border: none;
                    border-radius: 6px;
                    cursor: pointer;
                    min-height: 44px;
                    transition: opacity 150ms ease, transform 100ms ease;
                }
                .cbb-btn:hover:not(:disabled) { opacity: 0.88; }
                .cbb-btn:active:not(:disabled) { transform: scale(0.97); }
                .cbb-btn:disabled { opacity: 0.55; cursor: not-allowed; }
                .cbb-btn:focus-visible {
                    outline: 2px solid #22C55E;
                    outline-offset: 2px;
                }
                .cbb-spinner {
                    width: 16px;
                    height: 16px;
                    border: 2px solid rgba(2,6,23,0.3);
                    border-top-color: #020617;
                    border-radius: 50%;
                    animation: cbb-spin 0.6s linear infinite;
                    display: inline-block;
                    flex-shrink: 0;
                }
                @keyframes cbb-spin { to { transform: rotate(360deg); } }
                .cbb-error {
                    font-family: 'IBM Plex Sans', sans-serif;
                    font-size: 12px;
                    color: #EF4444;
                    margin: 0;
                }
            `}</style>
        </div>
    );
}
