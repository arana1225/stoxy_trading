"use client";

import { useState } from "react";

type Props = {
    onSend: (message: string, tags: string[]) => void;
    loading: boolean;
    complete: boolean;
};

const REASON_TAGS = [
    "Fundamental thesis",
    "Technical setup",
    "Value play",
    "Momentum",
    "Diversification",
    "Sector rotation",
    "News catalyst",
    "Long-term hold",
];

export function ReasonCapture({ onSend, loading, complete }: Props) {
    const [text, setText] = useState("");
    const [selectedTags, setSelectedTags] = useState<string[]>([]);

    if (complete) return null;

    const toggleTag = (tag: string) => {
        setSelectedTags((prev) =>
            prev.includes(tag) ? prev.filter((t) => t !== tag) : [...prev, tag],
        );
    };

    const handleSend = () => {
        const msg = text.trim();
        if (!msg && selectedTags.length === 0) return;
        // Combine tags into message if text is empty
        const finalMsg = msg || selectedTags.join(", ");
        onSend(finalMsg, selectedTags);
        setText("");
        setSelectedTags([]);
    };

    const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
        if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            handleSend();
        }
    };

    const canSend = (text.trim().length > 0 || selectedTags.length > 0) && !loading;

    return (
        <div className="reason-capture" role="region" aria-label="Share your reasoning">
            {/* Tag chips */}
            <div
                className="reason-tags-grid"
                role="group"
                aria-label="Quick reason tags"
            >
                {REASON_TAGS.map((tag) => (
                    <button
                        key={tag}
                        type="button"
                        className={`reason-tag${selectedTags.includes(tag) ? " reason-tag--selected" : ""}`}
                        onClick={() => toggleTag(tag)}
                        aria-pressed={selectedTags.includes(tag)}
                        disabled={loading}
                    >
                        {tag}
                    </button>
                ))}
            </div>

            {/* Free-text input */}
            <textarea
                className="reason-capture__textarea"
                placeholder="Share your reasoning… (Enter to send, Shift+Enter for newline)"
                value={text}
                onChange={(e) => setText(e.target.value)}
                onKeyDown={handleKeyDown}
                disabled={loading}
                aria-label="Type your reason"
                rows={3}
            />

            <button
                type="button"
                className="reason-capture__send-btn"
                onClick={handleSend}
                disabled={!canSend}
                aria-busy={loading}
                aria-label="Send your response"
            >
                {loading ? "Sending…" : "Send"}
            </button>
        </div>
    );
}
