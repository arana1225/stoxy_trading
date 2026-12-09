"use client";

/**
 * WebSearchUpgradeCTA — P1.8.9
 * Shown when a user without Pro+ asks a question that would benefit from live web search,
 * or when a Pro+ user's monthly quota (20/month) is exhausted.
 */

interface WebSearchUpgradeCTAProps {
  reason: "requires_upgrade" | "quota_exhausted";
  remainingQuota?: number;
  usedThisMonth?: number;
}

export function WebSearchUpgradeCTA({
  reason,
  remainingQuota = 0,
  usedThisMonth = 0,
}: WebSearchUpgradeCTAProps) {
  const isUpgrade = reason === "requires_upgrade";

  return (
    <div className="mt-3 rounded-lg border border-slate-700 bg-slate-800/60 px-4 py-3 text-sm">
      <div className="flex items-start gap-3">
        <span className="mt-0.5 text-base leading-none text-blue-400">
          {isUpgrade ? "⬆" : "○"}
        </span>
        <div className="flex-1">
          {isUpgrade ? (
            <>
              <p className="font-medium text-slate-200">
                Live web search is a Pro+ feature
              </p>
              <p className="mt-1 text-slate-400">
                My answer above is based on Stoxy&apos;s internal database (updated daily).
                For real-time breaking news and intraday announcements, upgrade to Pro+
                to enable live web search (20 searches/month).
              </p>
            </>
          ) : (
            <>
              <p className="font-medium text-slate-200">
                Monthly web search quota used ({usedThisMonth}/20)
              </p>
              <p className="mt-1 text-slate-400">
                You&apos;ve used all 20 live web searches for this month.
                The quota resets on the 1st. Until then, answers draw from
                Stoxy&apos;s daily-updated database.
              </p>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
