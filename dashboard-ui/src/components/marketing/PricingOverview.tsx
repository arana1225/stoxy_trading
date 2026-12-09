import Link from "next/link";

type Plan = {
    name: string;
    price: string;
    priceNote: string;
    featured: boolean;
    badge?: string;
    features: string[];
    cta: string;
    href: string;
};

const PLANS: Plan[] = [
    {
        name: "Free",
        price: "₹0",
        priceNote: "forever",
        featured: false,
        features: [
            "5 watchlist symbols",
            "Daily Brief digest",
            "Earnings calendar",
            "Market regime label",
            "5 alerts / day",
        ],
        cta: "Get started free",
        href: "/signup",
    },
    {
        name: "Pro",
        price: "₹299",
        priceNote: "/ month",
        featured: true,
        badge: "Most popular",
        features: [
            "20 watchlist symbols",
            "Strategy library signals",
            "Probabilistic scenarios",
            "Risk decomposition + sizing",
            "20 alerts / day",
            "Everything in Free",
        ],
        cta: "Upgrade to Pro →",
        href: "/upgrade?plan=pro",
    },
    {
        name: "Pro+",
        price: "₹999",
        priceNote: "/ month",
        featured: false,
        features: [
            "Unlimited symbols",
            "Calibrated ML predictions",
            "F&O passive info panel",
            "Unlimited alerts",
            "Priority support",
            "Everything in Pro",
        ],
        cta: "Upgrade to Pro+ →",
        href: "/upgrade?plan=pro-plus",
    },
];

export function PricingOverview() {
    return (
        <section className="mkt-section" aria-labelledby="pricing-heading">
            <div className="mkt-section-inner">
                <p className="mkt-section-tag">Pricing</p>
                <h2 id="pricing-heading" className="mkt-section-title">
                    Start free. Upgrade when you need more.
                </h2>
                <p className="mkt-section-sub">
                    No credit card required to start. Cancel anytime.
                </p>

                <div className="mkt-plans-grid">
                    {PLANS.map((plan) => (
                        <article
                            key={plan.name}
                            className={`mkt-plan${plan.featured ? " mkt-plan--featured" : ""}`}
                            aria-label={`${plan.name} plan`}
                        >
                            {plan.badge && (
                                <span className="mkt-plan-badge" aria-label="Most popular plan">
                                    {plan.badge}
                                </span>
                            )}
                            <h3 className="mkt-plan-name">{plan.name}</h3>
                            <div className="mkt-plan-price" aria-label={`${plan.price} ${plan.priceNote}`}>
                                <span>{plan.price}</span>
                                <span className="mkt-plan-price-note">{plan.priceNote}</span>
                            </div>

                            <hr className="mkt-plan-divider" aria-hidden="true" />

                            <ul className="mkt-plan-features" aria-label={`${plan.name} features`}>
                                {plan.features.map((f) => (
                                    <li key={f} className="mkt-plan-feature">
                                        <span className="mkt-plan-feature-dot" aria-hidden="true" />
                                        {f}
                                    </li>
                                ))}
                            </ul>

                            <Link href={plan.href} className="mkt-plan-cta">
                                {plan.cta}
                            </Link>
                        </article>
                    ))}
                </div>

                <p style={{ marginTop: "32px", fontSize: "12px", color: "rgba(246,240,232,0.28)", textAlign: "center" }}>
                    All plans include SEBI-compliant signal display. Stoxy is not a registered investment advisor.
                    Signals and scenarios are for informational purposes only.
                </p>
            </div>
        </section>
    );
}
