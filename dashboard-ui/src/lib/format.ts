export function formatPercent(value: number | null | undefined, digits = 1): string {
    if (value === null || value === undefined || Number.isNaN(value)) {
        return "n/a";
    }
    return `${(value * (Math.abs(value) <= 1 ? 100 : 1)).toFixed(digits)}%`;
}

export function formatMetric(value: number | null | undefined, digits = 2): string {
    if (value === null || value === undefined || Number.isNaN(value)) {
        return "n/a";
    }
    return value.toFixed(digits);
}

export function formatSignedPercent(value: number | null | undefined, digits = 2): string {
    if (value === null || value === undefined || Number.isNaN(value)) {
        return "n/a";
    }
    const sign = value > 0 ? "+" : "";
    return `${sign}${value.toFixed(digits)}%`;
}