"use client";

type Props = {
    warnings: string[];
    isPro?: boolean;
};

function parseWarning(raw: string): { badge: string; detail: string } {
    const colonIdx = raw.indexOf(":");
    if (colonIdx === -1) return { badge: "WARN", detail: raw };
    return {
        badge: raw.slice(0, colonIdx).replace(/_/g, " "),
        detail: raw.slice(colonIdx + 1).trim(),
    };
}

export function ConcentrationWarnings({ warnings = [], isPro = false }: Props) {
    // `warnings = []` is a crash-guard: the page's health gate should already ensure a
    // complete payload, but a shared warnings component must never throw on an absent
    // list — an undefined `warnings` here previously white-screened the whole page.
    if (warnings.length === 0) {
        return (
            <p className="health-no-warnings" role="status">
                <span aria-hidden="true">✓</span>
                No concentration warnings — portfolio looks well-distributed.
            </p>
        );
    }

    const visible = isPro ? warnings : warnings.slice(0, 1);
    const locked = isPro ? 0 : warnings.length - 1;

    return (
        <div>
            <ul className="health-warnings-list" aria-label="Concentration warnings">
                {visible.map((w, i) => {
                    const { badge, detail } = parseWarning(w);
                    return (
                        <li key={i} className="health-warning-item">
                            <span className="health-warning-badge" aria-label={badge}>
                                {badge}
                            </span>
                            <p className="health-warning-text">{detail}</p>
                        </li>
                    );
                })}
            </ul>

            {locked > 0 && (
                <p className="health-warnings-gate" aria-live="polite">
                    +{locked} more warning{locked !== 1 ? "s" : ""} — upgrade to Pro to see all.
                </p>
            )}
        </div>
    );
}
