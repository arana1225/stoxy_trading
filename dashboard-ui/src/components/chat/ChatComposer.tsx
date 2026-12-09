"use client";

import { useRef, useState, KeyboardEvent } from "react";

type Props = {
    onSend: (message: string) => void;
    disabled?: boolean;
    placeholder?: string;
};

export function ChatComposer({ onSend, disabled = false, placeholder }: Props) {
    const [value, setValue] = useState("");
    const textareaRef = useRef<HTMLTextAreaElement>(null);

    const submit = () => {
        const trimmed = value.trim();
        if (!trimmed || disabled) return;
        onSend(trimmed);
        setValue("");
        if (textareaRef.current) {
            textareaRef.current.style.height = "auto";
        }
    };

    const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
        if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            submit();
        }
    };

    const handleInput = () => {
        const ta = textareaRef.current;
        if (!ta) return;
        ta.style.height = "auto";
        ta.style.height = `${Math.min(ta.scrollHeight, 160)}px`;
    };

    return (
        <div
            style={{
                display: "flex",
                gap: "10px",
                alignItems: "flex-end",
                padding: "12px 16px",
                borderTop: "1px solid var(--panel-border)",
                background: "rgba(255, 250, 244, 0.9)",
                backdropFilter: "blur(8px)",
            }}
        >
            <textarea
                ref={textareaRef}
                value={value}
                onChange={(e) => setValue(e.target.value)}
                onKeyDown={handleKeyDown}
                onInput={handleInput}
                disabled={disabled}
                placeholder={placeholder ?? "Ask about your portfolio, a stock, or your trading patterns…"}
                rows={1}
                style={{
                    flex: 1,
                    resize: "none",
                    border: "1px solid var(--panel-border)",
                    borderRadius: "12px",
                    padding: "10px 14px",
                    fontSize: "0.9rem",
                    fontFamily: "var(--font-body), sans-serif",
                    color: "var(--text)",
                    background: "rgba(255,255,255,0.7)",
                    outline: "none",
                    lineHeight: 1.5,
                    overflow: "hidden",
                    minHeight: "44px",
                }}
            />
            <button
                onClick={submit}
                disabled={disabled || !value.trim()}
                aria-label="Send message"
                style={{
                    padding: "10px 18px",
                    borderRadius: "999px",
                    border: "none",
                    background: disabled || !value.trim() ? "rgba(102,71,42,0.15)" : "var(--text)",
                    color: disabled || !value.trim() ? "var(--muted)" : "var(--bg)",
                    fontWeight: 700,
                    fontSize: "0.85rem",
                    cursor: disabled || !value.trim() ? "not-allowed" : "pointer",
                    minHeight: "44px",
                    transition: "background 0.15s, color 0.15s",
                    whiteSpace: "nowrap",
                    flexShrink: 0,
                }}
            >
                {disabled ? "…" : "Send"}
            </button>
        </div>
    );
}
