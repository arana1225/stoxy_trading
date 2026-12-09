"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useAuth } from "@/lib/auth-context";

export function Navbar() {
    const [scrolled, setScrolled] = useState(false);
    const [drawerOpen, setDrawerOpen] = useState(false);
    const [profileOpen, setProfileOpen] = useState(false);
    const { session, loading, brokerConnected, signOut } = useAuth();
    const drawerRef = useRef<HTMLDivElement>(null);
    const hamburgerRef = useRef<HTMLButtonElement>(null);
    const profileRef = useRef<HTMLDivElement>(null);

    useEffect(() => {
        const onScroll = () => setScrolled(window.scrollY > 60);
        window.addEventListener("scroll", onScroll, { passive: true });
        return () => window.removeEventListener("scroll", onScroll);
    }, []);

    useEffect(() => {
        document.body.style.overflow = drawerOpen ? "hidden" : "";
        return () => { document.body.style.overflow = ""; };
    }, [drawerOpen]);

    useEffect(() => {
        if (!drawerOpen) return;
        const onKey = (e: KeyboardEvent) => {
            if (e.key === "Escape") { setDrawerOpen(false); hamburgerRef.current?.focus(); }
        };
        document.addEventListener("keydown", onKey);
        return () => document.removeEventListener("keydown", onKey);
    }, [drawerOpen]);

    // Close profile dropdown when clicking outside
    useEffect(() => {
        if (!profileOpen) return;
        const onPointer = (e: PointerEvent) => {
            if (profileRef.current && !profileRef.current.contains(e.target as Node)) {
                setProfileOpen(false);
            }
        };
        document.addEventListener("pointerdown", onPointer);
        return () => document.removeEventListener("pointerdown", onPointer);
    }, [profileOpen]);

    const closeDrawer = () => { setDrawerOpen(false); hamburgerRef.current?.focus(); };

    const email = session?.user?.email ?? "";
    const name = session?.user?.user_metadata?.full_name ?? email.split("@")[0] ?? "";
    const initial = (name[0] ?? "?").toUpperCase();

    return (
        <>
            <nav
                className={`mkt-nav${scrolled ? " mkt-nav--scrolled" : ""}`}
                aria-label="Site navigation"
            >
                <Link href="/" className="mkt-nav-logo" aria-label="Stoxy — home">
                    STOXY
                </Link>

                <div className="mkt-nav-links" role="list">
                    <Link href="/pricing" className="mkt-nav-link" role="listitem">Pricing</Link>
                    <Link href="/about" className="mkt-nav-link" role="listitem">About</Link>
                    <Link href="/security" className="mkt-nav-link" role="listitem">Security</Link>
                </div>

                <div className="mkt-nav-right" aria-label="Account actions">
                    {!loading && (
                        session ? (
                            <>
                                {/* Connection-aware CTA: chooser when not connected, hub when connected */}
                                {brokerConnected ? (
                                    <Link
                                        href="/portfolio"
                                        className="mkt-nav-connect"
                                        aria-label="Open your portfolio intelligence hub"
                                    >
                                        Portfolio Intelligence
                                    </Link>
                                ) : (
                                    <div className="mkt-connect-wrap">
                                        <Link
                                            href="/connect"
                                            className="mkt-nav-connect"
                                            aria-label="Connect your broker account"
                                        >
                                            Connect Broker
                                        </Link>
                                        <span className="mkt-connect-tip" role="tooltip">
                                            See your portfolio P&amp;L, sector exposure &amp; trade patterns inside Stoxy
                                        </span>
                                    </div>
                                )}

                                {/* Profile avatar + dropdown */}
                                <div ref={profileRef} className="mkt-profile-wrap">
                                    <button
                                        type="button"
                                        className="mkt-profile-avatar"
                                        aria-label="Open profile menu"
                                        aria-expanded={profileOpen}
                                        aria-haspopup="menu"
                                        onClick={() => setProfileOpen((v) => !v)}
                                    >
                                        {initial}
                                    </button>

                                    {profileOpen && (
                                        <div className="mkt-profile-dropdown" role="menu" aria-label="Profile menu">
                                            <div className="mkt-profile-info">
                                                <span className="mkt-profile-name">{name || email}</span>
                                                {email && name !== email && (
                                                    <span className="mkt-profile-email">{email}</span>
                                                )}
                                            </div>
                                            <hr className="mkt-profile-divider" aria-hidden="true" />
                                            <Link
                                                href="/chat"
                                                className="mkt-profile-item"
                                                role="menuitem"
                                                onClick={() => setProfileOpen(false)}
                                            >
                                                Open app
                                            </Link>
                                            <Link
                                                href="/dashboard"
                                                className="mkt-profile-item"
                                                role="menuitem"
                                                onClick={() => setProfileOpen(false)}
                                            >
                                                Dashboard
                                            </Link>
                                            <hr className="mkt-profile-divider" aria-hidden="true" />
                                            <button
                                                type="button"
                                                className="mkt-profile-item mkt-profile-item--danger"
                                                role="menuitem"
                                                onClick={() => { setProfileOpen(false); signOut(); }}
                                            >
                                                Sign out
                                            </button>
                                        </div>
                                    )}
                                </div>
                            </>
                        ) : (
                            <>
                                <Link href="/login" className="mkt-nav-ghost">Login</Link>
                                <Link href="/signup" className="mkt-nav-cta">Get started →</Link>
                            </>
                        )
                    )}
                </div>

                <button
                    ref={hamburgerRef}
                    className="mkt-hamburger"
                    aria-label="Open navigation menu"
                    aria-expanded={drawerOpen}
                    aria-controls="mkt-mobile-drawer"
                    onClick={() => setDrawerOpen(true)}
                >
                    <svg width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden="true">
                        <rect y="4" width="20" height="1.5" rx="0.75" fill="currentColor" />
                        <rect y="9.25" width="20" height="1.5" rx="0.75" fill="currentColor" />
                        <rect y="14.5" width="20" height="1.5" rx="0.75" fill="currentColor" />
                    </svg>
                </button>
            </nav>

            {/* Mobile drawer */}
            <div
                ref={drawerRef}
                id="mkt-mobile-drawer"
                role="dialog"
                aria-modal="true"
                aria-label="Navigation menu"
                className={`mkt-drawer${drawerOpen ? " mkt-drawer--open" : ""}`}
            >
                <div className="mkt-drawer-head">
                    <Link href="/" className="mkt-nav-logo" onClick={closeDrawer}>STOXY</Link>
                    <button
                        className="mkt-drawer-close"
                        aria-label="Close navigation menu"
                        onClick={closeDrawer}
                    >
                        ✕
                    </button>
                </div>

                <nav className="mkt-drawer-links" aria-label="Mobile navigation">
                    <Link href="/pricing" className="mkt-drawer-link" onClick={closeDrawer}>Pricing</Link>
                    <Link href="/about" className="mkt-drawer-link" onClick={closeDrawer}>About</Link>
                    <Link href="/security" className="mkt-drawer-link" onClick={closeDrawer}>Security</Link>
                </nav>

                <div className="mkt-drawer-ctas">
                    {!loading && (
                        session ? (
                            <>
                                {brokerConnected ? (
                                    <Link
                                        href="/portfolio"
                                        className="mkt-drawer-btn mkt-drawer-btn--primary"
                                        onClick={closeDrawer}
                                    >
                                        Portfolio Intelligence
                                    </Link>
                                ) : (
                                    <Link
                                        href="/connect"
                                        className="mkt-drawer-btn mkt-drawer-btn--primary"
                                        onClick={closeDrawer}
                                    >
                                        Connect Broker
                                    </Link>
                                )}
                                <Link
                                    href="/chat"
                                    className="mkt-drawer-btn mkt-drawer-btn--ghost"
                                    onClick={closeDrawer}
                                >
                                    Open app
                                </Link>
                                <button
                                    type="button"
                                    className="mkt-drawer-btn mkt-drawer-btn--ghost"
                                    style={{ color: "rgba(246,240,232,0.45)" }}
                                    onClick={() => { closeDrawer(); signOut(); }}
                                >
                                    Sign out
                                </button>
                            </>
                        ) : (
                            <>
                                <Link href="/signup" className="mkt-drawer-btn mkt-drawer-btn--primary" onClick={closeDrawer}>
                                    Get started — it&apos;s free
                                </Link>
                                <Link href="/login" className="mkt-drawer-btn mkt-drawer-btn--ghost" onClick={closeDrawer}>
                                    Log in
                                </Link>
                            </>
                        )
                    )}
                </div>
            </div>
        </>
    );
}
