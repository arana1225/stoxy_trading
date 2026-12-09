import Link from "next/link";

const LINKS = [
    { label: "Pricing", href: "/pricing" },
    { label: "About", href: "/about" },
    { label: "Security", href: "/security" },
    { label: "Login", href: "/login" },
];

export function HomepageFooter() {
    return (
        <footer className="mkt-footer" aria-label="Site footer">
            <div className="mkt-footer-inner">
                <div className="mkt-footer-left">
                    <span className="mkt-footer-logo" aria-label="Stoxy">STOXY</span>
                    <nav className="mkt-footer-links" aria-label="Footer navigation">
                        {LINKS.map((link) => (
                            <Link key={link.href} href={link.href} className="mkt-footer-link">
                                {link.label}
                            </Link>
                        ))}
                    </nav>
                </div>

                <p className="mkt-footer-legal">
                    Stoxy is not a SEBI-registered investment advisor. All signals, scenarios, and information
                    are for educational and informational purposes only. Past signal performance does not
                    guarantee future results. Equity investments are subject to market risks.{" "}
                    <Link href="/security" className="mkt-footer-link">
                        Read our disclosure.
                    </Link>
                </p>
            </div>
        </footer>
    );
}
