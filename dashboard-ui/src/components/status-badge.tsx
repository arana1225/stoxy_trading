type StatusBadgeProps = {
    signal?: string | null;
};

export function statusTone(signal?: string | null) {
    if (!signal) {
        return "neutral";
    }
    if (signal.startsWith("GOOD")) {
        return "good";
    }
    if (signal.startsWith("WARNING")) {
        return "warning";
    }
    if (signal.startsWith("CRITICAL")) {
        return "critical";
    }
    return "neutral";
}

export function StatusBadge({ signal }: StatusBadgeProps) {
    return <span className={`status-badge ${statusTone(signal)}`}>{signal || "NO DATA"}</span>;
}