type Feature = {
    icon: React.ReactNode;
    name: string;
    desc: string;
};

const FEATURES: Feature[] = [
    {
        icon: (
            <svg viewBox="0 0 20 20" fill="none" aria-hidden="true">
                <circle cx="10" cy="10" r="7" stroke="currentColor" strokeWidth="1.5" />
                <path d="M10 7v3.5l2.5 1.5" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
                <path d="M5.5 5.5L3 3M14.5 5.5L17 3" stroke="currentColor" strokeWidth="1.25" strokeLinecap="round" />
            </svg>
        ),
        name: "AI that reads markets so you don't have to",
        desc: "Ask about any NSE stock in plain English (or Hindi). The AI reads annual reports, exchange filings, insider disclosures, and live news — then answers with citations, not assertions.",
    },
    {
        icon: (
            <svg viewBox="0 0 20 20" fill="none" aria-hidden="true">
                <rect x="3" y="13" width="2" height="4" rx="1" fill="currentColor" />
                <rect x="7" y="9" width="2" height="8" rx="1" fill="currentColor" />
                <rect x="11" y="11" width="2" height="6" rx="1" fill="currentColor" />
                <rect x="15" y="6" width="2" height="11" rx="1" fill="currentColor" />
                <path d="M3 7l4-3 4 3 6-5" stroke="currentColor" strokeWidth="1.25" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
        ),
        name: "AI-powered signals across 5 dimensions",
        desc: "Momentum, valuation, quality, sentiment, and insider activity — each scored by AI from real data. You see the evidence behind every score. You make the call, never us.",
    },
    {
        icon: (
            <svg viewBox="0 0 20 20" fill="none" aria-hidden="true">
                <path d="M10 3C6.13 3 3 6.13 3 10s3.13 7 7 7 7-3.13 7-7-3.13-7-7-7z" stroke="currentColor" strokeWidth="1.5" />
                <path d="M7 10l2 2 4-4" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
        ),
        name: "AI-audited portfolio & trading record",
        desc: "Connect your broker in read-only mode. Stoxy's AI runs attribution analysis on your past trades, identifies costly patterns, and surfaces insights — so every future decision is better informed.",
    },
];

export function FeatureStrip() {
    return (
        <section className="mkt-section" aria-labelledby="features-heading">
            <div className="mkt-section-inner">
                <p className="mkt-section-tag">What our AI can do for you</p>
                <h2 id="features-heading" className="mkt-section-title">
                    AI capabilities built for Indian investors
                </h2>
                <p className="mkt-section-sub">
                    Not a generic AI chatbot. Not a tip service. Not a screener.
                    An AI analyst that works for you — grounded in real data, honest about what it doesn&apos;t know.
                </p>

                <div className="mkt-features-grid">
                    {FEATURES.map((f) => (
                        <article key={f.name} className="mkt-feature-card">
                            <div className="mkt-feature-icon" aria-hidden="true">
                                {f.icon}
                            </div>
                            <h3 className="mkt-feature-name">{f.name}</h3>
                            <p className="mkt-feature-desc">{f.desc}</p>
                        </article>
                    ))}
                </div>
            </div>
        </section>
    );
}
