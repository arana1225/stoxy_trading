"use client";

import { useState } from "react";

import type { CoachDecisionType } from "@/lib/types";

type Props = {
    onStart: (decisionType: CoachDecisionType, symbol: string, quantity: number | null) => void;
    loading: boolean;
};

const DECISION_TYPE_LABELS: Record<CoachDecisionType, string> = {
    buy: "Buy",
    sell: "Sell",
    hold: "Hold / Review",
};

export function DecisionIntentForm({ onStart, loading }: Props) {
    const [decisionType, setDecisionType] = useState<CoachDecisionType>("buy");
    const [symbol, setSymbol] = useState("");
    const [quantity, setQuantity] = useState("");

    const canSubmit = symbol.trim().length > 0 && !loading;

    const handleSubmit = (e: React.FormEvent) => {
        e.preventDefault();
        if (!canSubmit) return;
        const qty = quantity.trim() ? parseInt(quantity, 10) : null;
        onStart(decisionType, symbol.trim().toUpperCase(), qty);
    };

    return (
        <form
            className="coach-intent-form"
            onSubmit={handleSubmit}
            aria-label="Start a coaching session"
        >
            {/* Decision type */}
            <div className="coach-field-group">
                <label htmlFor="coach-decision-type">Decision type</label>
                <select
                    id="coach-decision-type"
                    value={decisionType}
                    onChange={(e) => setDecisionType(e.target.value as CoachDecisionType)}
                    disabled={loading}
                    aria-label="Select your decision type"
                >
                    {(Object.keys(DECISION_TYPE_LABELS) as CoachDecisionType[]).map((dt) => (
                        <option key={dt} value={dt}>
                            {DECISION_TYPE_LABELS[dt]}
                        </option>
                    ))}
                </select>
            </div>

            {/* Symbol + quantity on one row */}
            <div className="coach-row">
                <div className="coach-field-group">
                    <label htmlFor="coach-symbol">
                        NSE symbol <span aria-hidden="true" style={{ color: "#ba3c1c" }}>*</span>
                    </label>
                    <input
                        id="coach-symbol"
                        type="text"
                        placeholder="e.g. RELIANCE"
                        value={symbol}
                        onChange={(e) => setSymbol(e.target.value.toUpperCase())}
                        disabled={loading}
                        required
                        aria-required="true"
                        autoComplete="off"
                        spellCheck={false}
                        maxLength={20}
                    />
                </div>

                <div className="coach-field-group">
                    <label htmlFor="coach-quantity">Quantity (shares)</label>
                    <input
                        id="coach-quantity"
                        type="number"
                        placeholder="Optional"
                        value={quantity}
                        onChange={(e) => setQuantity(e.target.value)}
                        disabled={loading}
                        min={1}
                        max={100000}
                        step={1}
                    />
                </div>
            </div>

            <button
                type="submit"
                className="coach-start-btn"
                disabled={!canSubmit}
                aria-busy={loading}
            >
                {loading ? (
                    <>
                        <span
                            style={{
                                width: 14,
                                height: 14,
                                border: "2px solid rgba(255,248,239,0.3)",
                                borderTopColor: "#fff8ef",
                                borderRadius: "50%",
                                display: "inline-block",
                                animation: "auth-spin 0.7s linear infinite",
                            }}
                            aria-hidden="true"
                        />
                        Starting…
                    </>
                ) : (
                    "Start Session"
                )}
            </button>
        </form>
    );
}
