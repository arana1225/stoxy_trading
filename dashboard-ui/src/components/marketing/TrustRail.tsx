const TRUST_ITEMS = [
    {
        title: "Every number is sourced",
        body: "Every price, ratio, and signal shows where it came from — NSE filing, exchange data, or screener calculation. Nothing is asserted without evidence.",
    },
    {
        title: "SEBI-aware by design",
        body: "Stoxy provides information and signals, not investment advice. We never say BUY or SELL. The line between analysis and advice is respected, not blurred.",
    },
    {
        title: "Live data, not stale cache",
        body: "Market prices refresh every 5 minutes during session hours. Freshness timestamps are always visible — you always know how old a number is.",
    },
    {
        title: "Read-only broker access",
        body: "Zerodha is connected in read-only mode. Stoxy can see your portfolio and trades. It cannot place, modify, or cancel any order.",
    },
];

function CheckIcon() {
    return (
        <svg viewBox="0 0 14 14" fill="none" aria-hidden="true">
            <circle cx="7" cy="7" r="6" stroke="currentColor" strokeWidth="1.25" />
            <path d="M4.5 7l1.75 1.75L9.5 5.5" stroke="currentColor" strokeWidth="1.25" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
    );
}

export function TrustRail() {
    return (
        <section className="mkt-section" aria-labelledby="trust-heading">
            <div className="mkt-section-inner">
                <p className="mkt-section-tag">Why trust Stoxy</p>
                <h2 id="trust-heading" className="mkt-section-title">
                    Honesty is the only feature that matters
                </h2>
                <p className="mkt-section-sub">
                    Indian retail investors have been burned by tips, predictions, and platforms that promised certainty.
                    Stoxy is built on the opposite premise.
                </p>

                <div className="mkt-trust-grid" role="list">
                    {TRUST_ITEMS.map((item) => (
                        <article key={item.title} className="mkt-trust-item" role="listitem">
                            <div className="mkt-trust-check" aria-hidden="true">
                                <CheckIcon />
                            </div>
                            <div>
                                <p className="mkt-trust-title">{item.title}</p>
                                <p className="mkt-trust-body">{item.body}</p>
                            </div>
                        </article>
                    ))}
                </div>
            </div>
        </section>
    );
}
