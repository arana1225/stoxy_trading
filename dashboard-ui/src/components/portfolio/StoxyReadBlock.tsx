"use client";

type Props = {
    text: string | null | undefined;
    asOfDate?: string | null;
};

export function StoxyReadBlock({ text, asOfDate }: Props) {
    if (!text || typeof text !== "string" || text.trim().length === 0) {
        return (
            <div className="stoxy-read stoxy-read--empty" aria-label="Stoxy read unavailable">
                <div className="stoxy-read__head">
                    <span className="stoxy-read__badge">Stoxy read</span>
                </div>
                <p className="stoxy-read__skel">
                    The synthesis layer needs an LLM key (Gemini or Anthropic) to be configured.
                    Once enabled, this block summarises everything below into 3–4 plain-English sentences.
                </p>
            </div>
        );
    }

    return (
        <div className="stoxy-read" aria-label="Stoxy read narrative">
            <div className="stoxy-read__head">
                <span className="stoxy-read__badge">Stoxy read</span>
                {asOfDate && <span className="stoxy-read__asof">as of {asOfDate}</span>}
            </div>
            <p className="stoxy-read__body">{text}</p>
            <p className="stoxy-read__disclaimer">
                Decision support, not investment advice. All numbers sourced from the blocks below.
            </p>
        </div>
    );
}
