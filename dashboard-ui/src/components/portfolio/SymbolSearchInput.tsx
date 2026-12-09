"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { fetchSymbols } from "@/lib/api";

// Typeahead over the NSE universe: type → filtered dropdown → select adds that stock.
// Prevents adding arbitrary free text. Full combobox a11y (roles, aria-activedescendant,
// arrow/enter/escape keys, click-outside to close). If the universe list fails to load,
// the input surfaces a retry instead of silently showing nothing (the old silent
// dead-end where typing produced no dropdown and no message).

type Props = {
    onSelect: (symbol: string) => void;
    exclude?: string[]; // symbols already on the list — hidden from results
    busy?: boolean;
};

type LoadStatus = "loading" | "ready" | "error";

const MAX_RESULTS = 8;

export function SymbolSearchInput({ onSelect, exclude = [], busy = false }: Props) {
    const [all, setAll] = useState<string[]>([]);
    const [status, setStatus] = useState<LoadStatus>("loading");
    const [query, setQuery] = useState("");
    const [open, setOpen] = useState(false);
    const [active, setActive] = useState(0);
    const wrapRef = useRef<HTMLDivElement>(null);

    const excludeSet = useMemo(() => new Set(exclude.map((s) => s.toUpperCase())), [exclude]);

    const loadSymbols = useCallback(() => {
        let cancelled = false;
        setStatus("loading");
        fetchSymbols()
            .then((s) => {
                if (cancelled) return;
                setAll(s);
                setStatus(s.length > 0 ? "ready" : "error");
            })
            .catch(() => {
                if (!cancelled) setStatus("error");
            });
        return () => {
            cancelled = true;
        };
    }, []);

    useEffect(() => loadSymbols(), [loadSymbols]);

    const matches = useMemo(() => {
        const q = query.trim().toUpperCase();
        if (!q) return [];
        const starts: string[] = [];
        const contains: string[] = [];
        for (const s of all) {
            if (excludeSet.has(s)) continue;
            if (s.startsWith(q)) starts.push(s);
            else if (s.includes(q)) contains.push(s);
        }
        return [...starts, ...contains].slice(0, MAX_RESULTS);
    }, [query, all, excludeSet]);

    useEffect(() => {
        setActive(0);
    }, [query]);

    useEffect(() => {
        const onDown = (e: PointerEvent) => {
            if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
        };
        document.addEventListener("pointerdown", onDown);
        return () => document.removeEventListener("pointerdown", onDown);
    }, []);

    const choose = useCallback(
        (sym: string) => {
            onSelect(sym);
            setQuery("");
            setOpen(false);
        },
        [onSelect],
    );

    const showList = open && matches.length > 0;
    const noMatch = open && status === "ready" && query.trim().length > 0 && matches.length === 0;

    const onKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
        if (e.key === "ArrowDown") {
            e.preventDefault();
            if (!open) setOpen(true);
            else setActive((a) => Math.min(a + 1, matches.length - 1));
        } else if (e.key === "ArrowUp") {
            e.preventDefault();
            setActive((a) => Math.max(a - 1, 0));
        } else if (e.key === "Enter") {
            e.preventDefault();
            if (showList && matches[active]) choose(matches[active]);
        } else if (e.key === "Escape") {
            setOpen(false);
        }
    };

    return (
        <div className="sym-search" ref={wrapRef}>
            <label htmlFor="sym-search-input" className="sym-search__label">
                Add a symbol
            </label>
            <div className="sym-search__field">
                <input
                    id="sym-search-input"
                    className="sym-search__input"
                    value={query}
                    onChange={(e) => {
                        setQuery(e.target.value);
                        setOpen(true);
                    }}
                    onFocus={() => setOpen(true)}
                    onKeyDown={onKeyDown}
                    placeholder={status === "loading" ? "Loading NSE stocks…" : "Search NSE stocks — e.g. RELIANCE"}
                    autoComplete="off"
                    spellCheck={false}
                    maxLength={30}
                    disabled={status === "loading"}
                    role="combobox"
                    aria-expanded={showList}
                    aria-controls="sym-search-list"
                    aria-autocomplete="list"
                    aria-activedescendant={showList ? `sym-opt-${active}` : undefined}
                />
                {busy && (
                    <span className="sym-search__busy" role="status" aria-label="Adding">
                        Adding…
                    </span>
                )}
            </div>

            {status === "loading" && (
                <p className="sym-search__hint" role="status">
                    Loading the NSE stock list…
                </p>
            )}

            {status === "error" && (
                <p className="sym-search__error" role="alert">
                    Couldn&apos;t load the stock list.{" "}
                    <button type="button" className="sym-search__retry" onClick={loadSymbols}>
                        Retry
                    </button>
                </p>
            )}

            {showList && (
                <ul id="sym-search-list" role="listbox" className="sym-search__list" aria-label="Matching NSE stocks">
                    {matches.map((s, i) => (
                        <li
                            key={s}
                            id={`sym-opt-${i}`}
                            role="option"
                            aria-selected={i === active}
                            className={`sym-search__opt${i === active ? " is-active" : ""}`}
                            onMouseEnter={() => setActive(i)}
                            onPointerDown={(e) => {
                                e.preventDefault(); // keep focus; select before blur
                                choose(s);
                            }}
                        >
                            {s}
                        </li>
                    ))}
                </ul>
            )}

            {noMatch && (
                <p className="sym-search__empty" role="status">
                    No NSE stock matches “{query.trim().toUpperCase()}”. Coverage is NSE-500 for now.
                </p>
            )}

            <style>{`
                .sym-search { position: relative; display: flex; flex-direction: column; gap: 8px; }
                .sym-search__label { font-size: 0.82rem; font-weight: 600; color: var(--text); }
                .sym-search__field { display: flex; align-items: center; gap: 10px; }
                .sym-search__input {
                    flex: 1 1 auto; min-height: 44px; padding: 10px 14px;
                    border-radius: 9px; border: 1px solid var(--panel-border);
                    background: var(--bg); color: var(--text);
                    font-family: inherit; font-size: 0.9rem; text-transform: uppercase;
                }
                .sym-search__input::placeholder { text-transform: none; }
                .sym-search__input:focus-visible { outline: 2px solid var(--text); outline-offset: 1px; }
                .sym-search__input:disabled { opacity: 0.6; cursor: wait; }
                .sym-search__busy { font-size: 0.8rem; color: var(--muted); white-space: nowrap; }
                .sym-search__hint { margin: 2px 0 0; font-size: 0.8rem; color: var(--muted); }
                .sym-search__error { margin: 2px 0 0; font-size: 0.8rem; color: var(--critical); }
                .sym-search__retry {
                    font: inherit; font-size: 0.8rem; font-weight: 600; color: var(--text);
                    background: none; border: none; padding: 0; text-decoration: underline; cursor: pointer;
                }
                .sym-search__list {
                    position: absolute; top: 100%; left: 0; right: 0; z-index: 40; margin: 6px 0 0; padding: 4px;
                    list-style: none; background: var(--panel-bg); border: 1px solid var(--panel-border);
                    border-radius: 10px; box-shadow: 0 8px 24px rgba(0,0,0,0.12); max-height: 280px; overflow-y: auto;
                }
                .sym-search__opt {
                    padding: 9px 12px; border-radius: 7px; font-size: 0.88rem; font-weight: 600;
                    color: var(--text); cursor: pointer;
                }
                .sym-search__opt.is-active { background: var(--bg-strong); }
                .sym-search__empty { margin: 2px 0 0; font-size: 0.8rem; color: var(--muted); }
            `}</style>
        </div>
    );
}
