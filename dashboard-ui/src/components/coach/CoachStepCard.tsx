"use client";

import type { CoachMessage } from "@/lib/types";

type Props = {
    message: CoachMessage;
};

export function CoachStepCard({ message }: Props) {
    const isAssistant = message.role === "assistant";
    return (
        <div
            className={
                isAssistant
                    ? "coach-step-card coach-step-card--assistant"
                    : "coach-step-card coach-step-card--user"
            }
            role="article"
            aria-label={isAssistant ? "Coach response" : "Your message"}
        >
            <span className="coach-step-card__label" aria-hidden="true">
                {isAssistant ? "Decision Coach" : "You"}
            </span>
            {/* Render multi-line content preserving newlines */}
            <p style={{ margin: 0, whiteSpace: "pre-wrap" }}>{message.content}</p>
        </div>
    );
}
