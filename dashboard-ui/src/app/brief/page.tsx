"use client";

import { useEffect, useState } from "react";

import { DailyBrief } from "@/components/brief/DailyBrief";
import type { DailyBriefData } from "@/components/brief/DailyBrief";
import { DisclaimerFooter } from "@/components/shared/DisclaimerFooter";
import { fetchDailyBrief } from "@/lib/api";

export default function BriefPage() {
    const [data, setData] = useState<DailyBriefData | null>(null);
    const [loading, setLoading] = useState(true);
    const [refreshing, setRefreshing] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const load = async (forceRefresh = false) => {
        try {
            const result = await fetchDailyBrief(forceRefresh);
            setData(result as DailyBriefData);
            setError(null);
        } catch {
            setError("Failed to load daily brief.");
        }
    };

    useEffect(() => {
        setLoading(true);
        load().finally(() => setLoading(false));
    }, []);

    const handleRefresh = async () => {
        setRefreshing(true);
        await load(true);
        setRefreshing(false);
    };

    return (
        <main className="page-shell">
            <div className="hero">
                <p className="eyebrow">Daily Brief</p>
                <h1>Holdings-Aware Morning Brief</h1>
                <p className="hero-copy">
                    Personalized to your live portfolio — market context, upcoming events, model signals, and Socratic questions.
                    Generated at 08:30 IST daily.
                </p>
            </div>

            {loading ? (
                <div className="panel" style={{ padding: 32, textAlign: "center" }}>
                    <p style={{ color: "var(--muted)" }}>Generating your brief…</p>
                </div>
            ) : error ? (
                <div className="panel error-banner" style={{ padding: 24 }}>{error}</div>
            ) : data ? (
                <section className="panel" style={{ maxWidth: 780 }}>
                    <DailyBrief
                        data={data}
                        tier="pro"
                        onRefresh={handleRefresh}
                        refreshing={refreshing}
                    />
                </section>
            ) : null}

            <DisclaimerFooter suffix="Daily briefs are AI-generated summaries for informational purposes only. Not investment advice. Stoxy is not a SEBI-registered Research Analyst." />
        </main>
    );
}
