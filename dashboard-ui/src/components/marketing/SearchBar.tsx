"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";

import { fetchSuggestions } from "@/lib/api";

// Evergreen fallback shown until fresh, news-driven suggestions load (or if the
// suggestions endpoint is unavailable).
const FALLBACK_SUGGESTIONS = [
    "Why did INFY drop 8% today?",
    "RELIANCE ka PE ratio kya hai?",
    "Is HDFC Bank being acquired?",
    "Compare TCS vs Infosys valuation",
    "Which NIFTY 50 stocks have insider buying?",
];

export function SearchBar() {
    const router = useRouter();
    const [value, setValue] = useState("");
    const [showDropdown, setShowDropdown] = useState(false);
    const wrapRef = useRef<HTMLFormElement>(null);
    const inputRef = useRef<HTMLInputElement>(null);
    const [suggestions, setSuggestions] = useState<string[]>(FALLBACK_SUGGESTIONS);

    // Load fresh, news-driven suggestions (falls back to the evergreen list on error).
    useEffect(() => {
        let cancelled = false;
        fetchSuggestions(6)
            .then((items) => {
                if (!cancelled && items.length) setSuggestions(items.map((s) => s.text));
            })
            .catch(() => { /* keep the fallback list */ });
        return () => { cancelled = true; };
    }, []);

    // Close the dropdown when clicking outside.
    useEffect(() => {
        const onPointerDown = (e: PointerEvent) => {
            if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
                setShowDropdown(false);
            }
        };
        document.addEventListener("pointerdown", onPointerDown);
        return () => document.removeEventListener("pointerdown", onPointerDown);
    }, []);

    const submit = useCallback((query: string) => {
        const q = query.trim();
        if (!q) return;
        router.push(`/chat?q=${encodeURIComponent(q)}`);
    }, [router]);

    // Fires ONLY on form submission — pressing Enter or clicking the submit
    // button. Typing (onChange) never navigates.
    const handleSubmit = (e: React.FormEvent) => {
        e.preventDefault();
        setShowDropdown(false);
        submit(value);
    };

    // Clicking a suggestion only FILLS the box (and focuses it) — it never
    // navigates. Nothing fires until the user presses Enter or the submit button.
    const handleChipClick = (query: string) => {
        setValue(query);
        setShowDropdown(false);
        inputRef.current?.focus();
    };

    return (
        <form ref={wrapRef} className="mkt-search-wrap" role="search" onSubmit={handleSubmit}>
            <label htmlFor="hero-search" className="sr-only">
                Ask about Indian markets
            </label>
            <input
                ref={inputRef}
                id="hero-search"
                type="search"
                autoComplete="off"
                className="mkt-search"
                value={value}
                placeholder="Ask about any NSE stock, your portfolio, or the markets…"
                onChange={(e) => setValue(e.target.value)}
                onFocus={() => setShowDropdown(true)}
                onKeyDown={(e) => { if (e.key === "Escape") setShowDropdown(false); }}
                aria-label="Ask about Indian markets"
                aria-autocomplete="list"
                aria-controls="mkt-search-listbox"
            />

            <button
                type="submit"
                className="mkt-search-submit"
                aria-label="Ask Stoxy"
                disabled={!value.trim()}
            >
                <svg viewBox="0 0 18 18" fill="none" aria-hidden="true">
                    <path d="M9 2L16 9M16 9L9 16M16 9H2" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
            </button>

            {showDropdown && (
                <div
                    id="mkt-search-listbox"
                    className="mkt-search-dropdown"
                    role="listbox"
                    aria-label="Example queries"
                >
                    <p className="mkt-quick-label" aria-hidden="true">Try asking</p>
                    {suggestions.map((q) => (
                        <button
                            key={q}
                            type="button"
                            role="option"
                            aria-selected={false}
                            className="mkt-quick-item"
                            onMouseDown={(e) => e.preventDefault()} // keep focus (prevent blur before click)
                            onClick={() => handleChipClick(q)}
                        >
                            {q}
                        </button>
                    ))}
                </div>
            )}

            {/* Visually hidden helper for screen readers */}
            <style>{`.sr-only{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border-width:0}`}</style>
        </form>
    );
}
