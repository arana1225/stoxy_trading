"use client";

import type { DashboardFilters, FiltersResponse } from "@/lib/types";

type FiltersBarProps = {
    options: FiltersResponse;
    value: DashboardFilters;
    onChange: (filters: DashboardFilters) => void;
};

export function FiltersBar({ options, value, onChange }: FiltersBarProps) {
    return (
        <div className="filters-grid">
            <label>
                <span>Symbol</span>
                <select
                    value={value.symbol || ""}
                    onChange={(event) =>
                        onChange({
                            ...value,
                            symbol: event.target.value || undefined,
                        })
                    }
                >
                    <option value="">All symbols</option>
                    {options.symbols.map((symbol) => (
                        <option key={symbol} value={symbol}>
                            {symbol}
                        </option>
                    ))}
                </select>
            </label>

            <label>
                <span>Horizon</span>
                <select
                    value={value.horizon ?? ""}
                    onChange={(event) =>
                        onChange({
                            ...value,
                            horizon: event.target.value ? Number(event.target.value) : undefined,
                        })
                    }
                >
                    <option value="">All horizons</option>
                    {options.horizons.map((horizon) => (
                        <option key={horizon} value={horizon}>
                            t+{horizon}
                        </option>
                    ))}
                </select>
            </label>

            <label>
                <span>Start date</span>
                <input
                    type="date"
                    min={options.date_bounds.min_prediction_date ?? undefined}
                    max={options.date_bounds.max_prediction_date ?? undefined}
                    value={value.start_date || ""}
                    onChange={(event) =>
                        onChange({
                            ...value,
                            start_date: event.target.value || undefined,
                        })
                    }
                />
            </label>

            <label>
                <span>End date</span>
                <input
                    type="date"
                    min={options.date_bounds.min_prediction_date ?? undefined}
                    max={options.date_bounds.max_prediction_date ?? undefined}
                    value={value.end_date || ""}
                    onChange={(event) =>
                        onChange({
                            ...value,
                            end_date: event.target.value || undefined,
                        })
                    }
                />
            </label>
        </div>
    );
}