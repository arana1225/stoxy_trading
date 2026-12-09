import type { Metadata } from "next";
import { Navbar } from "@/components/marketing/Navbar";
import { HomepageFooter } from "@/components/marketing/HomepageFooter";

export const metadata: Metadata = {
    title: "About — Stoxy",
    description: "What Stoxy is, why we built it, and what we believe about honest financial tooling.",
};

export default function AboutPage() {
    return (
        <div className="mkt-root">
            <Navbar />
            <section className="mkt-section" style={{ paddingTop: "120px" }} aria-labelledby="about-heading">
                <div className="mkt-section-inner" style={{ maxWidth: "680px" }}>
                    <p className="mkt-section-tag">Our story</p>
                    <h1 id="about-heading" className="mkt-section-title">
                        Built for investors who want to think, not just react
                    </h1>

                    <div style={{ display: "flex", flexDirection: "column", gap: "20px", marginTop: "40px" }}>
                        <p style={{ fontSize: "1rem", color: "rgba(246,240,232,0.7)", lineHeight: "1.75" }}>
                            Indian retail investors have more market access than ever before. They also have more noise —
                            tips on Telegram, analysts on YouTube, screeners that return hundreds of results without context.
                        </p>
                        <p style={{ fontSize: "1rem", color: "rgba(246,240,232,0.7)", lineHeight: "1.75" }}>
                            Stoxy was built to help you cut through that. Not by predicting the future — no one can do that
                            reliably — but by giving you grounded context: what actually happened, why it might matter, and
                            what the data honestly suggests.
                        </p>
                        <p style={{ fontSize: "1rem", color: "rgba(246,240,232,0.7)", lineHeight: "1.75" }}>
                            Every number you see on Stoxy has a source. Every signal shows its evidence. Every answer
                            tells you what it doesn&apos;t know. That discipline — radical transparency about data provenance
                            and uncertainty — is the only thing we&apos;re willing to trade on.
                        </p>
                        <p style={{ fontSize: "1rem", color: "rgba(246,240,232,0.7)", lineHeight: "1.75" }}>
                            We are not a SEBI-registered investment advisor. We are a tool that helps you think more
                            clearly about your own decisions.
                        </p>
                    </div>
                </div>
            </section>
            <HomepageFooter />
        </div>
    );
}
