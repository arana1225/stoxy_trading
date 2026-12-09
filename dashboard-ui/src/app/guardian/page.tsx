"use client";

import { useState } from "react";

import { GuardianFeed } from "@/components/guardian/GuardianFeed";
import { DisclaimerFooter } from "@/components/shared/DisclaimerFooter";

export default function GuardianPage() {
    const [unreadOnly, setUnreadOnly] = useState(false);

    return (
        <main className="page-shell">
            <div className="hero">
                <p className="eyebrow">Guardian</p>
                <h1>Real-Time Trade Watcher</h1>
                <p className="hero-copy">
                    The Guardian watches every completed trade and surfaces patterns — revenge entries,
                    oversized positions, and sector concentration spikes. It never tells you what
                    to do; it asks one Socratic question.
                </p>
            </div>

            <section className="panel">
                <div className="panel-header">
                    <div>
                        <h2 style={{ margin: 0 }}>Alerts</h2>
                        <p className="panel-subtitle">Triggered automatically on every completed trade.</p>
                    </div>
                    <label className="guardian-filter-toggle">
                        <input
                            type="checkbox"
                            checked={unreadOnly}
                            onChange={(e) => setUnreadOnly(e.target.checked)}
                            aria-label="Show unreviewed only"
                        />
                        <span>Unreviewed only</span>
                    </label>
                </div>

                <GuardianFeed unreadOnly={unreadOnly} />
            </section>

            <DisclaimerFooter suffix="Guardian alerts are observational — not trading advice. The Guardian cannot see your Zerodha GTT orders." />
        </main>
    );
}
