"use client";

import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth-context";

type Query = {
    text: string;
    tag: string;
    requiresBroker: boolean;
};

const QUERIES: Query[] = [
    { text: "Why did INFY drop 8% today?",                  tag: "Live data",  requiresBroker: false },
    { text: "RELIANCE ka PE ratio kya hai?",                tag: "Live data",  requiresBroker: false },
    { text: "Compare TCS vs Infosys valuation",             tag: "Live data",  requiresBroker: false },
    { text: "Which NIFTY 50 stocks have insider buying?",   tag: "Signals",    requiresBroker: false },
    { text: "What does EV/EBITDA mean?",                    tag: "Education",  requiresBroker: false },
    { text: "Show my portfolio sector concentration",        tag: "Portfolio",  requiresBroker: true  },
    { text: "How much am I down on HDFCBANK?",              tag: "Portfolio",  requiresBroker: true  },
    { text: "ITC demerger ka mujhpe kya impact hoga?",      tag: "Education",  requiresBroker: false },
];

export function ExampleQueries() {
    const router = useRouter();
    const { session } = useAuth();

    const handleClick = (query: Query) => {
        if (query.requiresBroker && !session) {
            router.push(`/signup?next=connect`);
            return;
        }
        router.push(`/chat?q=${encodeURIComponent(query.text)}`);
    };

    return (
        <section className="mkt-section" aria-labelledby="examples-heading">
            <div className="mkt-section-inner">
                <p className="mkt-section-tag">AI in action</p>
                <h2 id="examples-heading" className="mkt-section-title">
                    Questions the AI answers for investors every day
                </h2>
                <p className="mkt-section-sub">
                    Ask in plain English or Hindi. Get grounded answers backed by real data — not a chatbot&apos;s guess.
                    Click any question to try it now.
                </p>

                <div
                    className="mkt-queries-grid"
                    role="list"
                    aria-label="Example queries — click to try"
                >
                    {QUERIES.map((q) => {
                        const locked = q.requiresBroker && !session;
                        return (
                            <button
                                key={q.text}
                                type="button"
                                role="listitem"
                                className={`mkt-query-chip${locked ? " mkt-query-chip--locked" : ""}`}
                                onClick={() => handleClick(q)}
                                aria-label={
                                    locked
                                        ? `${q.text} — requires Zerodha connection`
                                        : q.text
                                }
                                title={locked ? "Connect Zerodha to unlock portfolio queries" : undefined}
                            >
                                <span className="mkt-query-text">{q.text}</span>
                                <span className="mkt-query-meta" aria-hidden="true">
                                    <span className="mkt-query-tag">{q.tag}</span>
                                    {locked && (
                                        <span className="mkt-query-lock" aria-hidden="true">🔒</span>
                                    )}
                                </span>
                            </button>
                        );
                    })}
                </div>

                {!session && (
                    <p
                        style={{ marginTop: "20px", fontSize: "12px", color: "rgba(246,240,232,0.28)", textAlign: "center" }}
                        aria-live="polite"
                    >
                        🔒 Portfolio queries unlock after connecting your Zerodha account.
                    </p>
                )}
            </div>
        </section>
    );
}
