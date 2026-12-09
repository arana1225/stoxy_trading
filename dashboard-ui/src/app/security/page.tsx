import type { Metadata } from "next";
import { Navbar } from "@/components/marketing/Navbar";
import { HomepageFooter } from "@/components/marketing/HomepageFooter";

export const metadata: Metadata = {
    title: "Security & Disclosure — Stoxy",
    description: "How Stoxy handles your data, broker permissions, and our SEBI compliance posture.",
};

export default function SecurityPage() {
    return (
        <div className="mkt-root">
            <Navbar />
            <section className="mkt-section" style={{ paddingTop: "120px" }} aria-labelledby="security-heading">
                <div className="mkt-section-inner" style={{ maxWidth: "680px" }}>
                    <p className="mkt-section-tag">Security & Disclosure</p>
                    <h1 id="security-heading" className="mkt-section-title">
                        What we have access to, and what we don&apos;t
                    </h1>

                    <div style={{ display: "flex", flexDirection: "column", gap: "32px", marginTop: "48px" }}>
                        <div>
                            <h2 style={{ fontSize: "1rem", fontWeight: 600, color: "rgba(246,240,232,0.9)", marginBottom: "12px" }}>
                                Broker access is read-only
                            </h2>
                            <p style={{ fontSize: "0.9375rem", color: "rgba(246,240,232,0.6)", lineHeight: "1.75" }}>
                                When you connect Zerodha, Stoxy is granted a read-only access token via Kite Connect OAuth.
                                This means Stoxy can read your holdings, positions, and trade history. It cannot place,
                                modify, or cancel any order. You can revoke access from your Zerodha account at any time.
                            </p>
                        </div>

                        <div>
                            <h2 style={{ fontSize: "1rem", fontWeight: 600, color: "rgba(246,240,232,0.9)", marginBottom: "12px" }}>
                                Data we store
                            </h2>
                            <p style={{ fontSize: "0.9375rem", color: "rgba(246,240,232,0.6)", lineHeight: "1.75" }}>
                                We store your email (or phone number), account tier, and watchlist preferences.
                                If you connect a broker, we cache your portfolio snapshot to power portfolio queries in the chat.
                                We do not sell your data or share it with third parties for marketing purposes.
                            </p>
                        </div>

                        <div>
                            <h2 style={{ fontSize: "1rem", fontWeight: 600, color: "rgba(246,240,232,0.9)", marginBottom: "12px" }}>
                                SEBI compliance posture
                            </h2>
                            <p style={{ fontSize: "0.9375rem", color: "rgba(246,240,232,0.6)", lineHeight: "1.75" }}>
                                Stoxy is not registered as a SEBI Investment Adviser (IA) under Regulation 2(1)(m) of the
                                SEBI (Investment Advisers) Regulations, 2013. All content on Stoxy — including signals,
                                scenarios, and AI chat responses — is informational and educational in nature. Nothing on
                                Stoxy constitutes investment advice, a recommendation to buy or sell securities, or a
                                solicitation to invest. All equity investments are subject to market risk.
                            </p>
                        </div>

                        <div>
                            <h2 style={{ fontSize: "1rem", fontWeight: 600, color: "rgba(246,240,232,0.9)", marginBottom: "12px" }}>
                                Access token security
                            </h2>
                            <p style={{ fontSize: "0.9375rem", color: "rgba(246,240,232,0.6)", lineHeight: "1.75" }}>
                                Zerodha Kite access tokens expire daily (approximately 6 AM IST). After expiry, Stoxy
                                cannot access your broker data until you re-authenticate. Tokens are stored encrypted
                                and are never logged or surfaced in the UI.
                            </p>
                        </div>
                    </div>
                </div>
            </section>
            <HomepageFooter />
        </div>
    );
}
