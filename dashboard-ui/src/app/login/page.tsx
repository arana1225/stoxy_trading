"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { getSupabaseClient } from "@/lib/supabase";
import { useAuth } from "@/lib/auth-context";

export default function LoginPage() {
    const { session, loading } = useAuth();
    const router = useRouter();

    const [email, setEmail] = useState("");
    const [password, setPassword] = useState("");
    const [showPassword, setShowPassword] = useState(false);
    const [submitting, setSubmitting] = useState(false);
    const [error, setError] = useState<string | null>(null);

    // Already signed in → go to dashboard
    useEffect(() => {
        if (!loading && session) router.replace("/");
    }, [loading, session, router]);

    async function handleSubmit(e: React.FormEvent) {
        e.preventDefault();
        setError(null);
        setSubmitting(true);
        try {
            const { error: authError } = await getSupabaseClient().auth.signInWithPassword({
                email,
                password,
            });
            if (authError) throw authError;
            router.replace("/");
        } catch (err: unknown) {
            setError(err instanceof Error ? err.message : "Sign-in failed");
        } finally {
            setSubmitting(false);
        }
    }

    return (
        <main className="auth-page">
            <div className="auth-card">
                <header className="auth-card__header">
                    <span className="auth-logo">STOXY</span>
                    <h1 className="auth-title">Sign in</h1>
                    <p className="auth-subtitle">AI-assisted Indian equity decisions</p>
                </header>

                <form onSubmit={handleSubmit} className="auth-form" noValidate>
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
                        />
                    </div>

                    <div className="auth-field">
                        <label htmlFor="password" className="auth-label">Password</label>
                        <div className="auth-input-group">
                            <input
                                id="password"
                                type={showPassword ? "text" : "password"}
                                autoComplete="current-password"
                                required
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
                        <p className="auth-error" role="alert">
                            {error}
                        </p>
                    )}

                    <button
                        type="submit"
                        className="auth-btn"
                        disabled={submitting}
                        aria-busy={submitting}
                    >
                        {submitting ? "Signing in…" : "Sign in"}
                    </button>
                </form>

                <footer className="auth-card__footer">
                    <span className="auth-footer-text">
                        No account?{" "}
                        <Link href="/signup" className="auth-link">
                            Create one
                        </Link>
                    </span>
                </footer>
            </div>
        </main>
    );
}
