"use client";

import type { UserTier } from "@/lib/auth-context";

type Props = {
    /** The minimum tier required to see `children`. */
    requiredTier: "pro" | "pro+";
    /** The user's current tier (from useAuth()). */
    currentTier: UserTier;
    /** Content shown when the gate is open. */
    children: React.ReactNode;
    /** Optional custom upgrade CTA. Defaults to a standard prompt. */
    upgradeCta?: React.ReactNode;
};

function tierLevel(tier: UserTier): number {
    if (tier === "pro+") return 2;
    if (tier === "pro") return 1;
    return 0;
}

function tierLabel(tier: "pro" | "pro+"): string {
    return tier === "pro+" ? "Pro+" : "Pro";
}

export function TierGate({ requiredTier, currentTier, children, upgradeCta }: Props) {
    const hasAccess = tierLevel(currentTier) >= tierLevel(requiredTier);
    if (hasAccess) return <>{children}</>;

    return (
        <div className="tier-gate">
            <span className="tier-gate__badge">{tierLabel(requiredTier)}</span>
            {upgradeCta ?? (
                <p className="tier-gate__copy">
                    Upgrade to {tierLabel(requiredTier)} to unlock this feature.
                </p>
            )}
        </div>
    );
}
