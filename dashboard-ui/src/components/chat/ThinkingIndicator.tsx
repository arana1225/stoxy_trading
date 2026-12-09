"use client";

import { useEffect, useState } from "react";

/**
 * Calm, context-aware loading status for an in-flight chat turn (caveat 4).
 *
 * Web-grounded answers ("why is X falling", "news on Y") run 20–30s; a blank wait
 * reads as broken. When the in-flight query looks news/why-moving (the same intent
 * that triggers Tier-3 web grounding server-side), we surface "Searching the web…"
 * and advance through reassuring stages so the wait feels intentional. Other queries
 * answer from local tools quickly, so they just show "Thinking…".
 *
 * Heuristic, not true SSE streaming — the chat is request/response. Motion is
 * restrained (a 3-dot pulse) and disabled under prefers-reduced-motion.
 */
const WEB_LIKELY = /\b(news|latest|recent|why|happening|happened|fall|fell|falling|drop|dropp|slump|sink|rose|rise|rising|surg|crash|rally|gain|jump|plunge|update|announce|announced|guidance|commentary|concall|earnings call|sector|market|today|moving|move)\b/i;

const WEB_STAGES = ["Searching the web…", "Reading sources…", "Composing answer…"];

export default function ThinkingIndicator({ query }: { query: string }) {
    const webLikely = WEB_LIKELY.test(query || "");
    const [stage, setStage] = useState(0);

    useEffect(() => {
        if (!webLikely) return;
        setStage(0);
        const t1 = setTimeout(() => setStage(1), 7000);
        const t2 = setTimeout(() => setStage(2), 16000);
        return () => {
            clearTimeout(t1);
            clearTimeout(t2);
        };
    }, [query, webLikely]);

    const label = webLikely ? WEB_STAGES[stage] : "Thinking…";

    return (
        <span role="status" aria-live="polite" style={{ display: "inline-flex", alignItems: "center" }}>
            <span>{label}</span>
            <span className="chat-thinking-dots" aria-hidden="true">
                <span className="chat-thinking-dot" />
                <span className="chat-thinking-dot" />
                <span className="chat-thinking-dot" />
            </span>
        </span>
    );
}
