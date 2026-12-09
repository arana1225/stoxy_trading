"use client";

type Props = {
    /**
     * When true, the banner is shown. When false, renders nothing.
     */
    visible: boolean;
    /**
     * "broker" — Kite 5xx or token-expired; shows reconnect hint.
     * "data"   — holdings snapshot is older than the freshness window.
     */
    reason?: "broker" | "data";
    reconnectHref?: string;
};

export function StaleDataBanner({ visible, reason = "data", reconnectHref = "/connect" }: Props) {
    if (!visible) return null;

    const isBroker = reason === "broker";

    return (
        <div className="stale-banner" role="alert" aria-live="polite">
            <span className="stale-banner__icon" aria-hidden="true">⚠</span>
            {isBroker ? (
                <>
                    Zerodha connection unavailable — live data paused.{" "}
                    <a href={reconnectHref} className="stale-banner__link">
                        Reconnect →
                    </a>
                </>
            ) : (
                "Holdings data may be up to 35 min old — live prices may differ."
            )}
        </div>
    );
}
