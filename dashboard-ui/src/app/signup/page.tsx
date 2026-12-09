"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { getSupabaseClient } from "@/lib/supabase";
import { useAuth } from "@/lib/auth-context";

type Tab = "email" | "phone";

function SignupForm() {
    const { session, loading } = useAuth();
    const router = useRouter();
    const searchParams = useSearchParams();
    const nextParam = searchParams.get("next");

    const [tab, setTab] = useState<Tab>("phone");

    // Email/password state
    const [email, setEmail] = useState("");
    const [password, setPassword] = useState("");
    const [showPassword, setShowPassword] = useState(false);
    const [emailDone, setEmailDone] = useState(false);

    // Phone/OTP state
    const [phone, setPhone] = useState("");
    const [otp, setOtp] = useState("");
    const [otpSent, setOtpSent] = useState(false);
    const [resendCooldown, setResendCooldown] = useState(0);

    // Shared state
    const [submitting, setSubmitting] = useState(false);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        if (!loading && session) {
            if (nextParam === "connect") router.replace("/connect");
            else if (nextParam?.startsWith("plan:")) router.replace(`/upgrade?plan=${nextParam.slice(5)}`);
            else router.replace("/chat");
        }
    }, [loading, session, router, nextParam]);

    useEffect(() => {
        if (resendCooldown <= 0) return;
        const t = setTimeout(() => setResendCooldown((c) => c - 1), 1000);
        return () => clearTimeout(t);
    }, [resendCooldown]);

    const resetErrors = () => setError(null);

    async function handleEmailSubmit(e: React.FormEvent) {
        e.preventDefault();
        resetErrors();
        setSubmitting(true);
        try {
            const { error: authError } = await getSupabaseClient().auth.signUp({
                email,
                password,
                options: { emailRedirectTo: `${window.location.origin}/` },
            });
            if (authError) throw authError;
            setEmailDone(true);
        } catch (err: unknown) {
            setError(err instanceof Error ? err.message : "Sign-up failed");
        } finally {
            setSubmitting(false);
        }
    }

    async function handleSendOtp(e: React.FormEvent) {
        e.preventDefault();
        resetErrors();
        const fullPhone = phone.startsWith("+") ? phone : `+91${phone}`;
        if (!/^\+\d{10,15}$/.test(fullPhone)) {
            setError("Enter a valid 10-digit mobile number");
            return;
        }
        setSubmitting(true);
        try {
            const { error: authError } = await getSupabaseClient().auth.signInWithOtp({ phone: fullPhone });
            if (authError) throw authError;
            setOtpSent(true);
            setResendCooldown(30);
        } catch (err: unknown) {
            setError(err instanceof Error ? err.message : "Failed to send OTP");
        } finally {
            setSubmitting(false);
        }
    }

    async function handleVerifyOtp(e: React.FormEvent) {
        e.preventDefault();
        resetErrors();
        const fullPhone = phone.startsWith("+") ? phone : `+91${phone}`;
        setSubmitting(true);
        try {
            const { error: authError } = await getSupabaseClient().auth.verifyOtp({
                phone: fullPhone,
                token: otp.trim(),
                type: "sms",
            });
            if (authError) throw authError;
        } catch (err: unknown) {
            setError(err instanceof Error ? err.message : "Invalid OTP");
        } finally {
            setSubmitting(false);
        }
    }

    async function handleResendOtp() {
        resetErrors();
        const fullPhone = phone.startsWith("+") ? phone : `+91${phone}`;
        setSubmitting(true);
        try {
            const { error: authError } = await getSupabaseClient().auth.signInWithOtp({ phone: fullPhone });
            if (authError) throw authError;
            setResendCooldown(30);
        } catch (err: unknown) {
            setError(err instanceof Error ? err.message : "Failed to resend OTP");
        } finally {
            setSubmitting(false);
        }
    }

    if (emailDone) {
        return (
            <main className="auth-page">
                <div className="auth-card">
                    <header className="auth-card__header">
                        <span className="auth-logo">STOXY</span>
                        <h1 className="auth-title">Check your email</h1>
                        <p className="auth-subtitle">
                            We sent a confirmation link to <strong>{email}</strong>.
                            Click it to activate your account.
                        </p>
                    </header>
                    <footer className="auth-card__footer">
                        <Link href="/login" className="auth-link">Back to sign in</Link>
                    </footer>
                </div>
            </main>
        );
    }

    return (
        <main className="auth-page">
            <div className="auth-card">
                <header className="auth-card__header">
                    <span className="auth-logo">STOXY</span>
                    <h1 className="auth-title">Create account</h1>
                    <p className="auth-subtitle">AI-assisted Indian equity decisions</p>
                </header>

                <div className="auth-tabs" role="tablist" aria-label="Sign-up method">
                    <button
                        type="button"
                        role="tab"
                        aria-selected={tab === "phone"}
                        aria-controls="tab-phone"
                        className={`auth-tab${tab === "phone" ? " auth-tab--active" : ""}`}
                        onClick={() => { setTab("phone"); resetErrors(); setOtpSent(false); setOtp(""); }}
                    >
                        Mobile OTP
                    </button>
                    <button
                        type="button"
                        role="tab"
                        aria-selected={tab === "email"}
                        aria-controls="tab-email"
                        className={`auth-tab${tab === "email" ? " auth-tab--active" : ""}`}
                        onClick={() => { setTab("email"); resetErrors(); }}
                    >
                        Email
                    </button>
                </div>

                {tab === "phone" && (
                    <div id="tab-phone" role="tabpanel">
                        {!otpSent ? (
                            <form onSubmit={handleSendOtp} className="auth-form" noValidate>
                                <div className="auth-field">
                                    <label htmlFor="phone" className="auth-label">Mobile number</label>
                                    <div className="auth-input-group">
                                        <span className="auth-phone-prefix" aria-hidden="true">+91</span>
                                        <input
                                            id="phone"
                                            type="tel"
                                            inputMode="numeric"
                                            autoComplete="tel-national"
                                            required
                                            maxLength={10}
                                            className="auth-input"
                                            style={{ paddingLeft: "52px" }}
                                            value={phone}
                                            onChange={(e) => setPhone(e.target.value.replace(/\D/g, ""))}
                                            placeholder="98765 43210"
                                            aria-describedby={error ? "auth-error-phone" : undefined}
                                        />
                                    </div>
                                </div>

                                {error && (
                                    <p id="auth-error-phone" className="auth-error" role="alert">{error}</p>
                                )}

                                <button
                                    type="submit"
                                    className="auth-btn"
                                    disabled={submitting || phone.replace(/\D/g, "").length < 10}
                                    aria-busy={submitting}
                                >
                                    {submitting ? "Sending OTP…" : "Send OTP →"}
                                </button>
                            </form>
                        ) : (
                            <form onSubmit={handleVerifyOtp} className="auth-form" noValidate>
                                <div className="auth-otp-sent" aria-live="polite">
                                    OTP sent to +91 {phone}
                                </div>

                                <div className="auth-field">
                                    <label htmlFor="otp" className="auth-label">Enter 6-digit OTP</label>
                                    <input
                                        id="otp"
                                        type="text"
                                        inputMode="numeric"
                                        autoComplete="one-time-code"
                                        required
                                        maxLength={6}
                                        className="auth-input"
                                        value={otp}
                                        onChange={(e) => setOtp(e.target.value.replace(/\D/g, ""))}
                                        placeholder="000000"
                                        aria-describedby={error ? "auth-error-otp" : undefined}
                                    />
                                </div>

                                {error && (
                                    <p id="auth-error-otp" className="auth-error" role="alert">{error}</p>
                                )}

                                <button
                                    type="submit"
                                    className="auth-btn"
                                    disabled={submitting || otp.length < 6}
                                    aria-busy={submitting}
                                >
                                    {submitting ? "Verifying…" : "Verify OTP →"}
                                </button>

                                <button
                                    type="button"
                                    className="auth-resend-btn"
                                    onClick={handleResendOtp}
                                    disabled={submitting || resendCooldown > 0}
                                >
                                    {resendCooldown > 0 ? `Resend in ${resendCooldown}s` : "Resend OTP"}
                                </button>
                            </form>
                        )}
                    </div>
                )}

                {tab === "email" && (
                    <div id="tab-email" role="tabpanel">
                        <form onSubmit={handleEmailSubmit} className="auth-form" noValidate>
                            <div className="auth-field">
                                <label htmlFor="email" className="auth-label">Email</label>
                                <input
                                    id="email"
                                    type="email"
                                    autoComplete="email"
                                    required
                                    className="auth-input"
                                    value={email}
                                    onChange={(e) => setEmail(e.target.value)}
                                    placeholder="you@example.com"
                                    aria-describedby={error ? "auth-error-email" : undefined}
                                />
                            </div>

                            <div className="auth-field">
                                <label htmlFor="password" className="auth-label">
                                    Password
                                    <span className="auth-helper"> (min 8 characters)</span>
                                </label>
                                <div className="auth-input-group">
                                    <input
                                        id="password"
                                        type={showPassword ? "text" : "password"}
                                        autoComplete="new-password"
                                        required
                                        minLength={8}
                                        className="auth-input auth-input--with-toggle"
                                        value={password}
                                        onChange={(e) => setPassword(e.target.value)}
                                        placeholder="••••••••"
                                    />
                                    <button
                                        type="button"
                                        className="auth-pw-toggle"
                                        aria-label={showPassword ? "Hide password" : "Show password"}
                                        onClick={() => setShowPassword((v) => !v)}
                                    >
                                        {showPassword ? "Hide" : "Show"}
                                    </button>
                                </div>
                            </div>

                            {error && (
                                <p id="auth-error-email" className="auth-error" role="alert">{error}</p>
                            )}

                            <button
                                type="submit"
                                className="auth-btn"
                                disabled={submitting}
                                aria-busy={submitting}
                            >
                                {submitting ? "Creating account…" : "Create account →"}
                            </button>
                        </form>
                    </div>
                )}

                <footer className="auth-card__footer">
                    <span className="auth-footer-text">
                        Already have an account?{" "}
                        <Link href="/login" className="auth-link">Sign in</Link>
                    </span>
                </footer>
            </div>
        </main>
    );
}

export default function SignupPage() {
    return (
        <Suspense fallback={
            <main className="auth-page">
                <div className="auth-card">
                    <header className="auth-card__header">
                        <span className="auth-logo">STOXY</span>
                        <h1 className="auth-title">Create account</h1>
                    </header>
                </div>
            </main>
        }>
            <SignupForm />
        </Suspense>
    );
}
