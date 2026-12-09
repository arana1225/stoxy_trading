"use client";

import { useEffect, useState } from "react";

import { GuardianAlertCard, type GuardianEvent } from "@/components/guardian/GuardianAlertCard";
import { fetchGuardianEvents } from "@/lib/api";

type Props = { unreadOnly?: boolean };

export function GuardianFeed({ unreadOnly = false }: Props) {
    const [events, setEvents] = useState<GuardianEvent[]>([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        fetchGuardianEvents(unreadOnly)
            .then((data) => setEvents(data.events ?? []))
            .catch(() => setError("Failed to load Guardian feed."))
            .finally(() => setLoading(false));
    }, [unreadOnly]);

    const handleAck = (id: string) => {
        setEvents((prev) =>
            prev.map((e) => (e.id === id ? { ...e, acknowledged: 1 } : e))
        );
    };

    if (loading) {
        return (
            <div className="panel" style={{ padding: "32px", textAlign: "center" }}>
                <p className="eyebrow">Guardian</p>
                <p style={{ color: "var(--muted)" }}>Loading alerts…</p>
            </div>
        );
    }

    if (error) {
        return (
            <div className="panel error-banner" style={{ padding: "24px" }}>
                {error}
            </div>
        );
    }

    if (events.length === 0) {
        return (
            <div className="panel" style={{ padding: "32px", textAlign: "center" }}>
                <p style={{ color: "var(--muted)", margin: 0 }}>
                    {unreadOnly
                        ? "No unreviewed alerts — all clear."
                        : "No Guardian alerts recorded yet. The Guardian watches your trades in real time."}
                </p>
            </div>
        );
    }

    return (
        <div className="guardian-feed">
            {events.map((event) => (
                <GuardianAlertCard key={event.id} event={event} onAck={handleAck} />
            ))}
        </div>
    );
}
