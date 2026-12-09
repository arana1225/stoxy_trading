"use client";

/**
 * RefusalWithOptions — P1.8.12
 * Shown when tier_required=true (user needs to upgrade).
 * Presents a clear upgrade path without being pushy.
 */

interface RefusalWithOptionsProps {
  message: string;
  requiredTier?: string | null;
  onDismiss?: () => void;
}

export function RefusalWithOptions({
  message,
  requiredTier,
  onDismiss,
}: RefusalWithOptionsProps) {
  const tierLabel =
    requiredTier === "pro_plus"
      ? "Pro+"
      : requiredTier === "pro"
      ? "Pro"
      : "Pro";

  return (
    <div className="mt-2 rounded-lg border border-slate-600 bg-slate-800 px-4 py-3 text-sm">
      <div className="flex items-start justify-between gap-3">
        <div className="flex-1">
          <p className="text-slate-200">{message}</p>
          <div className="mt-3 flex flex-wrap gap-2">
            <a
              href="/upgrade"
              className="inline-flex items-center rounded-md bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-500 transition-colors"
            >
              Upgrade to {tierLabel}
            </a>
            {onDismiss && (
              <button
                onClick={onDismiss}
                className="inline-flex items-center rounded-md border border-slate-600 px-3 py-1.5 text-xs text-slate-400 hover:text-slate-200 transition-colors"
              >
                Maybe later
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
