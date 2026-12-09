import type { Metadata } from "next";
import { Navbar } from "@/components/marketing/Navbar";
import { SearchBar } from "@/components/marketing/SearchBar";
import { PersonalisedHero } from "@/components/marketing/PersonalisedHero";
import { FeatureStrip } from "@/components/marketing/FeatureStrip";
import { ExampleQueries } from "@/components/marketing/ExampleQueries";
import { TrustRail } from "@/components/marketing/TrustRail";
import { PricingOverview } from "@/components/marketing/PricingOverview";
import { HomepageFooter } from "@/components/marketing/HomepageFooter";

export const metadata: Metadata = {
    title: "Stoxy — AI-assisted Indian equity decisions",
    description:
        "Grounded answers, calibrated signals, and portfolio intelligence for Indian retail investors. Every number sourced. No tips. No hype.",
};

export default function HomePage() {
    return (
        <div className="mkt-root">
            <Navbar />

            {/* Hero */}
            <section className="mkt-hero" aria-labelledby="hero-heading">
                <div className="mkt-hero-inner">
                    <p className="mkt-section-tag" style={{ marginBottom: "24px" }}>
                        AI-powered investing intelligence
                    </p>
                    <h1 id="hero-heading" className="mkt-headline">
                        Your AI analyst<br />for Indian markets.
                    </h1>
                    <p className="mkt-subheadline">
                        Ask about any NSE stock. Understand your portfolio.
                        Get calibrated signals backed by real data —
                        not tips, not hype, not guesses.
                    </p>

                    {/* AI capability pills */}
                    <div className="mkt-ai-pills" aria-label="AI capabilities">
                        <span className="mkt-ai-pill">
                            <svg width="13" height="13" viewBox="0 0 14 14" fill="none" aria-hidden="true">
                                <circle cx="7" cy="7" r="5.5" stroke="#1f8f61" strokeWidth="1.25"/>
                                <path d="M7 4.5v2.75l1.5 1" stroke="#1f8f61" strokeWidth="1.25" strokeLinecap="round"/>
                            </svg>
                            Reads NSE filings &amp; live news
                        </span>
                        <span className="mkt-ai-pill">
                            <svg width="13" height="13" viewBox="0 0 14 14" fill="none" aria-hidden="true">
                                <rect x="2.5" y="8.5" width="2" height="3" rx="0.5" fill="#1f8f61"/>
                                <rect x="6" y="5.5" width="2" height="6" rx="0.5" fill="#1f8f61"/>
                                <rect x="9.5" y="3" width="2" height="8.5" rx="0.5" fill="#1f8f61"/>
                            </svg>
                            Analyzes your portfolio
                        </span>
                        <span className="mkt-ai-pill">
                            <svg width="13" height="13" viewBox="0 0 14 14" fill="none" aria-hidden="true">
                                <path d="M2 10l3.5-4L8 8l4-5" stroke="#1f8f61" strokeWidth="1.25" strokeLinecap="round" strokeLinejoin="round"/>
                            </svg>
                            Calibrated ML signals
                        </span>
                        <span className="mkt-ai-pill">
                            <svg width="13" height="13" viewBox="0 0 14 14" fill="none" aria-hidden="true">
                                <path d="M2 4.5C2 3.67 2.67 3 3.5 3h7c.83 0 1.5.67 1.5 1.5v4c0 .83-.67 1.5-1.5 1.5H8.5L6 11.5V9H3.5C2.67 9 2 8.33 2 7.5v-3z" stroke="#1f8f61" strokeWidth="1.25" strokeLinejoin="round"/>
                            </svg>
                            Plain-language answers
                        </span>
                    </div>

                    <SearchBar />
                    <PersonalisedHero />

                    <p className="mkt-trust-micro" aria-label="Trust indicators">
                        Every number sourced&nbsp;&nbsp;·&nbsp;&nbsp;SEBI-aware signals&nbsp;&nbsp;·&nbsp;&nbsp;Read-only broker access
                    </p>
                </div>
            </section>

            {/* Features */}
            <FeatureStrip />

            {/* Example queries */}
            <ExampleQueries />

            {/* Trust rail */}
            <TrustRail />

            {/* Pricing */}
            <PricingOverview />

            {/* Footer */}
            <HomepageFooter />
        </div>
    );
}
