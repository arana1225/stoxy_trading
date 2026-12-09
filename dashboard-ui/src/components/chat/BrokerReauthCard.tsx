"use client";

/**
 * BrokerReauthCard — P1.8.12
 * Shown when a tool returns {status: "auth_expired"}.
 * Prevents the assistant from hallucinating portfolio values on stale auth.
 */

interface BrokerReauthCardProps {
  expiresAt?: string | null;
  onReconnect?: () => void;
}

export function BrokerReauthCard({ expiresAt, onReconnect }: BrokerReauthCardProps) {
  const expiryLabel = expiresAt ? expiresAt.slice(0, 10) : "recently";

  return (
    <div className="mt-2 rounded-lg border border-amber-700/50 bg-amber-900/20 px-4 py-3 text-sm">
      <div className="flex items-start gap-3">
        <span className="mt-0.5 text-base leading-none text-amber-500">!</span>
        <div className="flex-1">
          <p className="font-medium text-amber-300">Broker session expired</p>
          <p className="mt-1 text-slate-400">
            Your Zerodha access token expired on {expiryLabel}. Portfolio values
            and holdings are unavailable until you reconnect. I&apos;ve paused the
            response to avoid showing stale numbers.
          </p>
          <div className="mt-3">
            {onReconnect ? (
              <button
                onClick={onReconnect}
                className="inline-flex items-center rounded-md bg-amber-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-amber-500 transition-colors"
              >
                Reconnect Zerodha
              </button>
            ) : (
              <a
                href="/settings/broker"
                className="inline-flex items-center rounded-md bg-amber-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-amber-500 transition-colors"
              >
                Reconnect Zerodha
              </a>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
