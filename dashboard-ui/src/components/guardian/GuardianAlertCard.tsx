"use client";

import { useState } from "react";

import { ackGuardianEvent } from "@/lib/api";

export type GuardianEvent = {
    id: string;
    rule_name: string;
    severity: "warning" | "critical";
    intervention_message: string | null;
    acknowledged: number;
    push_sent: number;
    created_at: string;
};

const RULE_LABELS: Record<string, string> = {
    revenge_trade: "Pattern: Recent loss, new entry",
    oversizing: "Concentration: Single-stock oversize",
    concentration_spike: "Concentration: Sector spike",
};

type Props = { event: GuardianEvent; onAck: (id: string) => void };

export function GuardianAlertCard({ event, onAck }: Props) {
    const [acking, setAcking] = useState(false);

    const handleAck = async () => {
        if (acking || event.acknowledged) return;
        setAcking(true);
        try {
            await ackGuardianEvent(event.id);
            onAck(event.id);
        } finally {
            setAcking(false);
        }
    };

    const label = RULE_LABELS[event.rule_name] ?? event.rule_name;
    const ts = new Date(event.created_at).toLocaleString("en-IN", {
        dateStyle: "short",
        timeStyle: "short",
    });

    return (
        <div
            className={`guardian-card guardian-card--${event.severity} ${event.acknowledged ? "guardian-card--acked" : ""}`}
            aria-label={`Guardian alert: ${label}`}
        >
            <div className="guardian-card__header">
                <div>
                    <span className={`guardian-card__badge guardian-card__badge--${event.severity}`}>
                        {event.severity === "critical" ? "Critical" : "Notice"}
                    </span>
                    <span className="guardian-card__rule">{label}</span>
                </div>
                <span className="guardian-card__ts">{ts}</span>
            </div>

            {event.intervention_message && (
                <p className="guardian-card__message">{event.intervention_message}</p>
            )}

            {!event.acknowledged && (
                <button
                    className="guardian-card__ack-btn"
                    onClick={handleAck}
                    disabled={acking}
                    aria-label="Mark as reviewed"
                >
                    {acking ? "Marking…" : "Mark reviewed"}
                </button>
            )}
        </div>
    );
}
