"use client";

import { useEffect, useRef, useState } from "react";
import { Check, MoreHorizontal, Pencil, Trash2, X } from "lucide-react";

import type { ChatSessionSummary } from "@/lib/types";

const MAX_TITLE_LEN = 120;

type Props = {
    sessions: ChatSessionSummary[];
    activeSessionId: string | null;
    loading: boolean;
    onNew: () => void;
    onOpen: (id: string) => void;
    /** Persist a rename. Owner does optimistic update + revert; throws on failure. */
    onRename: (id: string, title: string) => Promise<void>;
    /** Delete a conversation. Owner does optimistic remove + revert; throws on failure. */
    onDelete: (id: string) => Promise<void>;
};

function labelFor(s: ChatSessionSummary): string {
    return s.title || s.preview || "Conversation";
}

/**
 * Chat history list with per-conversation Rename + Delete (Claude/ChatGPT-style).
 *
 * The action affordance is an always-present "⋯" button (keyboard-focusable, not
 * hover-only) that discloses an in-flow menu. Rename edits the title inline;
 * Delete requires an explicit confirm step — destructive actions never fire on a
 * single click. Persistence is delegated to the parent so the sessions list stays
 * a single source of truth (optimistic update + revert live there).
 */
export function ChatHistorySidebar({
    sessions,
    activeSessionId,
    loading,
    onNew,
    onOpen,
    onRename,
    onDelete,
}: Props) {
    // Per-row ephemeral UI state — only one row is ever menu-open / editing /
    // confirming at a time.
    const [menuId, setMenuId] = useState<string | null>(null);
    const [editingId, setEditingId] = useState<string | null>(null);
    const [editValue, setEditValue] = useState("");
    const [confirmId, setConfirmId] = useState<string | null>(null);
    const [busyId, setBusyId] = useState<string | null>(null);
    const [errorId, setErrorId] = useState<string | null>(null);
    const editInputRef = useRef<HTMLInputElement>(null);

    const closeAll = () => {
        setMenuId(null);
        setEditingId(null);
        setConfirmId(null);
        setErrorId(null);
    };

    // Close the open menu when clicking anywhere outside a row's action cluster.
    useEffect(() => {
        if (!menuId) return;
        const onDown = (e: MouseEvent) => {
            const el = e.target as HTMLElement | null;
            if (!el?.closest?.(".chat-history__actions")) setMenuId(null);
        };
        document.addEventListener("mousedown", onDown);
        return () => document.removeEventListener("mousedown", onDown);
    }, [menuId]);

    // Focus + select the input when a rename begins.
    useEffect(() => {
        if (editingId) {
            editInputRef.current?.focus();
            editInputRef.current?.select();
        }
    }, [editingId]);

    const startRename = (s: ChatSessionSummary) => {
        closeAll();
        setEditingId(s.session_id);
        setEditValue(s.title || s.preview || "");
    };

    const commitRename = async (id: string) => {
        const title = editValue.trim().slice(0, MAX_TITLE_LEN);
        const current = sessions.find((s) => s.session_id === id);
        // Empty or unchanged → silently exit edit mode, no request.
        if (!title || title === (current?.title ?? "")) {
            setEditingId(null);
            setErrorId(null);
            return;
        }
        setBusyId(id);
        setErrorId(null);
        try {
            await onRename(id, title);
            setEditingId(null);
        } catch {
            setErrorId(id); // stay in edit mode so the user can retry
        } finally {
            setBusyId(null);
        }
    };

    const confirmDelete = async (id: string) => {
        setBusyId(id);
        setErrorId(null);
        try {
            await onDelete(id);
            setConfirmId(null);
        } catch {
            setErrorId(id);
        } finally {
            setBusyId(null);
        }
    };

    return (
        <aside className="chat-history panel" aria-label="Chat history">
            <button type="button" className="chat-history__new" onClick={onNew}>
                + New chat
            </button>
            <p className="chat-history__label">Your conversations</p>

            {loading ? (
                <p className="chat-history__muted">Loading…</p>
            ) : sessions.length === 0 ? (
                <p className="chat-history__muted">
                    No saved conversations yet. Ask something below — it&apos;ll be saved here.
                </p>
            ) : (
                <ul className="chat-history__list">
                    {sessions.map((s) => {
                        const id = s.session_id;
                        const isActive = activeSessionId === id;
                        const isEditing = editingId === id;
                        const isConfirming = confirmId === id;
                        const isBusy = busyId === id;
                        const hasError = errorId === id;
                        const isMenuOpen = menuId === id;

                        return (
                            <li key={id} className="chat-history__row">
                                {isEditing ? (
                                    <div className="chat-history__edit">
                                        <input
                                            ref={editInputRef}
                                            className="chat-history__edit-input"
                                            value={editValue}
                                            maxLength={MAX_TITLE_LEN}
                                            disabled={isBusy}
                                            aria-label="Rename conversation"
                                            onChange={(e) => setEditValue(e.target.value)}
                                            onKeyDown={(e) => {
                                                if (e.key === "Enter") {
                                                    e.preventDefault();
                                                    void commitRename(id);
                                                } else if (e.key === "Escape") {
                                                    e.preventDefault();
                                                    setEditingId(null);
                                                    setErrorId(null);
                                                }
                                            }}
                                            onBlur={() => {
                                                if (!isBusy) void commitRename(id);
                                            }}
                                        />
                                    </div>
                                ) : (
                                    <div className="chat-history__item-wrap">
                                        <button
                                            type="button"
                                            className={`chat-history__item${isActive ? " is-active" : ""}`}
                                            onClick={() => onOpen(id)}
                                            title={labelFor(s)}
                                        >
                                            {labelFor(s)}
                                        </button>
                                        <div className="chat-history__actions">
                                            <button
                                                type="button"
                                                className="chat-history__more"
                                                aria-label={`Actions for ${labelFor(s)}`}
                                                aria-haspopup="menu"
                                                aria-expanded={isMenuOpen}
                                                onClick={() => {
                                                    setConfirmId(null);
                                                    setMenuId(isMenuOpen ? null : id);
                                                }}
                                                onKeyDown={(e) => {
                                                    if (e.key === "Escape") setMenuId(null);
                                                }}
                                            >
                                                <MoreHorizontal size={16} aria-hidden="true" />
                                            </button>
                                        </div>
                                    </div>
                                )}

                                {/* In-flow menu — inside the scroll container, so it never clips. */}
                                {isMenuOpen && !isEditing && !isConfirming && (
                                    <div className="chat-history__menu" role="menu">
                                        <button
                                            type="button"
                                            role="menuitem"
                                            className="chat-history__menu-item"
                                            onClick={() => startRename(s)}
                                        >
                                            <Pencil size={14} aria-hidden="true" />
                                            Rename
                                        </button>
                                        <button
                                            type="button"
                                            role="menuitem"
                                            className="chat-history__menu-item chat-history__menu-item--danger"
                                            onClick={() => {
                                                setMenuId(null);
                                                setConfirmId(id);
                                            }}
                                        >
                                            <Trash2 size={14} aria-hidden="true" />
                                            Delete
                                        </button>
                                    </div>
                                )}

                                {isConfirming && (
                                    <div className="chat-history__confirm" role="group" aria-label="Confirm delete">
                                        <span className="chat-history__confirm-text">Delete this chat?</span>
                                        <div className="chat-history__confirm-actions">
                                            <button
                                                type="button"
                                                className="chat-history__confirm-cancel"
                                                disabled={isBusy}
                                                onClick={() => {
                                                    setConfirmId(null);
                                                    setErrorId(null);
                                                }}
                                            >
                                                <X size={13} aria-hidden="true" />
                                                Cancel
                                            </button>
                                            <button
                                                type="button"
                                                className="chat-history__confirm-delete"
                                                disabled={isBusy}
                                                onClick={() => void confirmDelete(id)}
                                            >
                                                <Check size={13} aria-hidden="true" />
                                                {isBusy ? "Deleting…" : "Delete"}
                                            </button>
                                        </div>
                                    </div>
                                )}

                                {hasError && (
                                    <p className="chat-history__error" role="alert">
                                        Couldn&apos;t save. Please try again.
                                    </p>
                                )}
                            </li>
                        );
                    })}
                </ul>
            )}

            <style>{`
                .chat-history { padding: 14px; display: flex; flex-direction: column; gap: 8px; position: sticky; top: 16px; }
                .chat-history__new {
                    text-align: left; padding: 10px 12px; border-radius: 10px;
                    border: 1px solid var(--panel-border); background: var(--text); color: var(--bg);
                    font-family: inherit; font-weight: 700; font-size: 0.84rem; cursor: pointer; min-height: 40px;
                    transition: opacity 120ms ease;
                }
                .chat-history__new:hover { opacity: 0.9; }
                .chat-history__label { font-size: 0.68rem; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted); margin: 6px 0 2px; }
                .chat-history__muted { font-size: 0.8rem; color: var(--muted); line-height: 1.5; }
                .chat-history__list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 2px; max-height: 52vh; overflow-y: auto; }
                .chat-history__row { display: flex; flex-direction: column; }

                .chat-history__item-wrap { display: flex; align-items: stretch; gap: 2px; border-radius: 9px; }
                .chat-history__item-wrap:hover { background: var(--bg-strong); }
                .chat-history__item {
                    flex: 1; min-width: 0; text-align: left; padding: 8px 4px 8px 10px; border-radius: 9px;
                    border: 1px solid transparent; background: transparent; color: var(--text);
                    font-family: inherit; font-size: 0.82rem; cursor: pointer;
                    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
                }
                .chat-history__item.is-active { background: rgba(102,71,42,0.10); border-color: var(--panel-border); font-weight: 700; }
                .chat-history__item-wrap:has(.is-active) { background: transparent; }

                .chat-history__actions { position: relative; display: flex; align-items: center; }
                .chat-history__more {
                    display: inline-flex; align-items: center; justify-content: center;
                    width: 30px; min-height: 34px; border-radius: 8px;
                    border: 1px solid transparent; background: transparent; color: var(--muted);
                    cursor: pointer; opacity: 0.45; transition: opacity 120ms ease, background 120ms ease;
                }
                .chat-history__item-wrap:hover .chat-history__more,
                .chat-history__more:focus-visible,
                .chat-history__more[aria-expanded="true"] { opacity: 1; }
                .chat-history__more:hover { background: rgba(102,71,42,0.10); color: var(--text); }

                .chat-history__menu {
                    display: flex; flex-direction: column; gap: 1px; margin: 2px 0 4px;
                    padding: 4px; border: 1px solid var(--panel-border); border-radius: 9px;
                    background: var(--bg);
                }
                .chat-history__menu-item {
                    display: flex; align-items: center; gap: 8px; width: 100%; text-align: left;
                    padding: 8px 10px; border: none; border-radius: 6px; background: transparent;
                    color: var(--text); font-family: inherit; font-size: 0.8rem; cursor: pointer; min-height: 36px;
                }
                .chat-history__menu-item:hover { background: var(--bg-strong); }
                .chat-history__menu-item--danger { color: var(--critical); }
                .chat-history__menu-item--danger:hover { background: rgba(186,60,28,0.10); }

                .chat-history__edit { padding: 2px 0; }
                .chat-history__edit-input {
                    width: 100%; padding: 8px 10px; border-radius: 9px;
                    border: 1px solid var(--text); background: var(--bg); color: var(--text);
                    font-family: inherit; font-size: 0.82rem;
                }
                .chat-history__edit-input:focus-visible { outline: 2px solid var(--text); outline-offset: 1px; }

                .chat-history__confirm {
                    display: flex; flex-direction: column; gap: 8px; margin: 2px 0 4px;
                    padding: 10px; border: 1px solid var(--panel-border); border-radius: 9px;
                    background: var(--bg-strong);
                }
                .chat-history__confirm-text { font-size: 0.8rem; color: var(--text); font-weight: 600; }
                .chat-history__confirm-actions { display: flex; gap: 6px; }
                .chat-history__confirm-cancel, .chat-history__confirm-delete {
                    display: inline-flex; align-items: center; gap: 5px; flex: 1; justify-content: center;
                    padding: 7px 10px; border-radius: 7px; font-family: inherit; font-size: 0.78rem;
                    font-weight: 600; cursor: pointer; min-height: 34px;
                }
                .chat-history__confirm-cancel { border: 1px solid var(--panel-border); background: var(--bg); color: var(--text); }
                .chat-history__confirm-cancel:hover:not(:disabled) { background: var(--bg-strong); }
                .chat-history__confirm-delete { border: 1px solid var(--critical); background: var(--critical); color: #fff; }
                .chat-history__confirm-delete:hover:not(:disabled) { opacity: 0.92; }
                .chat-history__confirm-cancel:disabled, .chat-history__confirm-delete:disabled { opacity: 0.6; cursor: default; }

                .chat-history__error { font-size: 0.74rem; color: var(--critical); margin: 2px 4px 4px; }

                .chat-history__item:focus-visible,
                .chat-history__new:focus-visible,
                .chat-history__more:focus-visible,
                .chat-history__menu-item:focus-visible,
                .chat-history__confirm-cancel:focus-visible,
                .chat-history__confirm-delete:focus-visible { outline: 2px solid var(--text); outline-offset: 2px; }

                @media (hover: none) {
                    .chat-history__more { opacity: 0.8; }
                }
                @media (max-width: 768px) {
                    .chat-history { position: static; }
                    .chat-history__list { max-height: 240px; }
                }
                @media (prefers-reduced-motion: reduce) {
                    .chat-history__new, .chat-history__more { transition: none; }
                }
            `}</style>
        </aside>
    );
}
