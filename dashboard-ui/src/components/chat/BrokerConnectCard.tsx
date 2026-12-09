"use client";

/**
 * BrokerConnectCard — P1.8.12
 * Shown when no broker account is connected at all (distinct from BrokerReauthCard,
 * which handles an expired token on an already-connected account).
 */

interface BrokerConnectCardProps {
  onConnect?: () => void;
}

export function BrokerConnectCard({ onConnect }: BrokerConnectCardProps) {
  return (
    <div className="mt-2 rounded-lg border border-blue-700/50 bg-blue-900/20 px-4 py-3 text-sm">
      <div className="flex items-start gap-3">
        <span className="mt-0.5 text-base leading-none text-blue-400">i</span>
        <div className="flex-1">
          <p className="font-medium text-blue-300">Connect your broker to continue</p>
          <p className="mt-1 text-slate-400">
            Portfolio questions need access to your holdings and trade history.
            Connect Zerodha to unlock portfolio-aware answers.
          </p>
          <div className="mt-3">
            {onConnect ? (
              <button
                onClick={onConnect}
                className="inline-flex items-center rounded-md bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-500 transition-colors"
              >
                Connect Zerodha
              </button>
            ) : (
              <a
                href="/settings/broker"
                className="inline-flex items-center rounded-md bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-500 transition-colors"
              >
                Connect Zerodha
              </a>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
