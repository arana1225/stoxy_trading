import type { Metadata } from "next";
import Link from "next/link";
import { Navbar } from "@/components/marketing/Navbar";
import { HomepageFooter } from "@/components/marketing/HomepageFooter";

export const metadata: Metadata = {
    title: "Pricing — Stoxy",
    description: "Start free. Upgrade to Pro or Pro+ for strategy signals, scenarios, risk tools, and calibrated ML predictions.",
};

type Feature = { text: string; included: boolean };

type Plan = {
    name: string;
    price: string;
    priceNote: string;
    featured: boolean;
    badge?: string;
    description: string;
    features: Feature[];
    cta: string;
    href: string;
};

const PLANS: Plan[] = [
    {
        name: "Free",
        price: "₹0",
        priceNote: "forever",
        featured: false,
        description: "Get started with watchlist intelligence and the Daily Brief.",
        features: [
            { text: "5 watchlist symbols", included: true },
            { text: "Daily Brief digest", included: true },
            { text: "Earnings calendar", included: true },
            { text: "Market regime label", included: true },
            { text: "5 alerts / day", included: true },
            { text: "3 AI chat sessions", included: true },
            { text: "Strategy library signals", included: false },
            { text: "Probabilistic scenarios", included: false },
            { text: "Risk decomposition + sizing", included: false },
            { text: "Calibrated ML predictions", included: false },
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
        description: "Full strategy signals, scenarios, and risk tools for serious investors.",
        features: [
            { text: "20 watchlist symbols", included: true },
            { text: "Daily Brief digest", included: true },
            { text: "Earnings calendar", included: true },
            { text: "Market regime label", included: true },
            { text: "20 alerts / day", included: true },
            { text: "Unlimited AI chat", included: true },
            { text: "Strategy library signals", included: true },
            { text: "Probabilistic scenarios", included: true },
            { text: "Risk decomposition + sizing", included: true },
            { text: "Calibrated ML predictions", included: false },
        ],
        cta: "Upgrade to Pro — ₹299 / mo",
        href: "/upgrade?plan=pro",
    },
    {
        name: "Pro+",
        price: "₹999",
        priceNote: "/ month",
        featured: false,
        description: "Everything in Pro plus calibrated ML predictions and F&O passive info.",
        features: [
            { text: "Unlimited symbols", included: true },
            { text: "Daily Brief digest", included: true },
            { text: "Earnings calendar", included: true },
            { text: "Market regime label", included: true },
            { text: "Unlimited alerts", included: true },
            { text: "Unlimited AI chat", included: true },
            { text: "Strategy library signals", included: true },
            { text: "Probabilistic scenarios", included: true },
            { text: "Risk decomposition + sizing", included: true },
            { text: "Calibrated ML predictions", included: true },
        ],
        cta: "Upgrade to Pro+ — ₹999 / mo",
        href: "/upgrade?plan=pro-plus",
    },
];

function CheckIcon({ included }: { included: boolean }) {
    return included ? (
        <svg width="14" height="14" viewBox="0 0 14 14" fill="none" aria-hidden="true">
            <circle cx="7" cy="7" r="6" fill="rgba(31,143,97,0.15)" />
            <path d="M4.5 7l1.75 1.75L9.5 5.5" stroke="#1f8f61" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
    ) : (
        <svg width="14" height="14" viewBox="0 0 14 14" fill="none" aria-hidden="true">
            <circle cx="7" cy="7" r="6" fill="rgba(246,240,232,0.04)" />
            <path d="M5 5l4 4M9 5l-4 4" stroke="rgba(246,240,232,0.2)" strokeWidth="1.5" strokeLinecap="round" />
        </svg>
    );
}

export default function PricingPage() {
    return (
        <div className="mkt-root">
            <Navbar />

            <section className="mkt-section" style={{ paddingTop: "120px" }} aria-labelledby="pricing-heading">
                <div className="mkt-section-inner">
                    <p className="mkt-section-tag">Pricing</p>
                    <h1 id="pricing-heading" className="mkt-section-title">
                        Start free. Upgrade when you need more.
                    </h1>
                    <p className="mkt-section-sub">
                        No credit card required. Cancel anytime. All tiers include SEBI-compliant signal display.
                    </p>

                    <div className="mkt-plans-grid" style={{ alignItems: "stretch" }}>
                        {PLANS.map((plan) => (
                            <article
                                key={plan.name}
                                className={`mkt-plan${plan.featured ? " mkt-plan--featured" : ""}`}
                                aria-label={`${plan.name} plan`}
                                style={{ display: "flex", flexDirection: "column" }}
                            >
                                {plan.badge && (
                                    <span className="mkt-plan-badge" aria-label="Most popular plan">
                                        {plan.badge}
                                    </span>
                                )}
                                <h2 className="mkt-plan-name">{plan.name}</h2>
                                <div className="mkt-plan-price" aria-label={`${plan.price} ${plan.priceNote}`}>
                                    <span>{plan.price}</span>
                                    <span className="mkt-plan-price-note">{plan.priceNote}</span>
                                </div>
                                <p style={{ fontSize: "0.8rem", color: "rgba(246,240,232,0.45)", margin: "0 0 16px", lineHeight: 1.5 }}>
                                    {plan.description}
                                </p>

                                <hr className="mkt-plan-divider" aria-hidden="true" />

                                <ul className="mkt-plan-features" aria-label={`${plan.name} features`} style={{ flex: 1 }}>
                                    {plan.features.map((f) => (
                                        <li
                                            key={f.text}
                                            className="mkt-plan-feature"
                                            style={{
                                                gap: "10px",
                                                color: f.included ? "rgba(246,240,232,0.8)" : "rgba(246,240,232,0.28)",
                                                textDecoration: f.included ? "none" : "none",
                                            }}
                                        >
                                            <CheckIcon included={f.included} />
                                            {f.text}
                                        </li>
                                    ))}
                                </ul>

                                <Link href={plan.href} className="mkt-plan-cta" style={{ marginTop: "20px" }}>
                                    {plan.cta}
                                </Link>
                            </article>
                        ))}
                    </div>

                    {/* FAQ-style footnotes */}
                    <div style={{ marginTop: "56px", display: "flex", flexDirection: "column", gap: "24px", maxWidth: "600px", marginInline: "auto" }}>
                        <div>
                            <p style={{ fontSize: "0.875rem", fontWeight: 600, color: "rgba(246,240,232,0.8)", marginBottom: "6px" }}>
                                What does &ldquo;calibrated ML prediction&rdquo; mean?
                            </p>
                            <p style={{ fontSize: "0.82rem", color: "rgba(246,240,232,0.45)", lineHeight: 1.65, margin: 0 }}>
                                Probabilistic directional signals that have passed a six-fold walk-forward governance gate — meaning the model
                                was honestly evaluated on out-of-sample data before being shown to you. We only show signals where the gate passes.
                                NO_TRADE is always an honest answer.
                            </p>
                        </div>
                        <div>
                            <p style={{ fontSize: "0.875rem", fontWeight: 600, color: "rgba(246,240,232,0.8)", marginBottom: "6px" }}>
                                Is Stoxy a SEBI-registered investment advisor?
                            </p>
                            <p style={{ fontSize: "0.82rem", color: "rgba(246,240,232,0.45)", lineHeight: 1.65, margin: 0 }}>
                                No. Stoxy is an information and decision-support tool. All signals, scenarios, and AI chat responses are
                                for educational purposes only and do not constitute investment advice. Consult a SEBI-registered IA before acting.
                            </p>
                        </div>
                        <div>
                            <p style={{ fontSize: "0.875rem", fontWeight: 600, color: "rgba(246,240,232,0.8)", marginBottom: "6px" }}>
                                Can I cancel anytime?
                            </p>
                            <p style={{ fontSize: "0.82rem", color: "rgba(246,240,232,0.45)", lineHeight: 1.65, margin: 0 }}>
                                Yes. Cancel from your account settings at any time. You keep access until the end of your billing period.
                            </p>
                        </div>
                    </div>

                    {/* Already have an account? */}
                    <p style={{ marginTop: "40px", fontSize: "13px", color: "rgba(246,240,232,0.3)", textAlign: "center" }}>
                        Already have an account?{" "}
                        <Link href="/login" style={{ color: "rgba(246,240,232,0.55)", textDecoration: "underline" }}>
                            Sign in
                        </Link>
                    </p>
                </div>
            </section>

            <HomepageFooter />
        </div>
    );
}
