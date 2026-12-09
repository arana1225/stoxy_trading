"use client";

type Props = {
    /** Extra sentence(s) to append after the standard SEBI disclaimer. */
    suffix?: string;
    style?: React.CSSProperties;
};

export function DisclaimerFooter({ suffix, style }: Props) {
    return (
        <p
            className="disclaimer-footer"
            style={style}
        >
            This is informational content only — not investment advice from a SEBI-registered Research
            Analyst or Investment Adviser. Past patterns do not predict future performance. Consult a
            SEBI-registered investment advisor before making financial decisions.
            {suffix && ` ${suffix}`}
        </p>
    );
}
