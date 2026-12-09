"use client";

export type SellContext = {
    original_thesis: string | null;
    original_buy_date: string | null;
    ltcg_days_held: number | null;
    ltcg_days_to_eligibility: number | null;
    ltcg_status: "eligible" | "waiting" | "unknown";
    disposition_nudge: boolean;
    disposition_score: number | null;
};

type Props = { sellContext: SellContext; symbol: string };

export function SellTaxHint({ sellContext, symbol }: Props) {
    const { original_thesis, original_buy_date, ltcg_status, ltcg_days_held, ltcg_days_to_eligibility, disposition_nudge } = sellContext;

    return (
        <div className="sell-context-block">
            {/* Original thesis card */}
            {original_thesis && (
                <div className="sell-thesis-card">
                    <p className="sell-thesis-card__label">
                        Original buy thesis — {symbol}
                        {original_buy_date && (
                            <span className="sell-thesis-card__date">
                                {" "}· {original_buy_date.slice(0, 10)}
                            </span>
                        )}
                    </p>
                    <p className="sell-thesis-card__body">{original_thesis}</p>
                </div>
            )}

            {/* LTCG hint */}
            {ltcg_status !== "unknown" && (
                <div
                    className={`sell-ltcg-hint sell-ltcg-hint--${ltcg_status}`}
                    aria-label="LTCG tax context"
                >
                    {ltcg_status === "eligible" ? (
                        <>
                            <span className="sell-ltcg-hint__icon" aria-hidden="true">✓</span>
                            <span>
                                Oldest lot held <strong>{ltcg_days_held}d</strong> — qualifies for
                                LTCG treatment. Gains up to ₹1.25L/FY are tax-free.
                            </span>
                        </>
                    ) : (
                        <>
                            <span className="sell-ltcg-hint__icon" aria-hidden="true">⏱</span>
                            <span>
                                Oldest lot held <strong>{ltcg_days_held}d</strong> —{" "}
                                <strong>{ltcg_days_to_eligibility} days</strong> to LTCG eligibility.
                                Selling now attracts STCG (15% flat). Informational only — consult a CA.
                            </span>
                        </>
                    )}
                </div>
            )}

            {/* Disposition nudge */}
            {disposition_nudge && (
                <div className="sell-disposition-nudge" role="note">
                    <span aria-hidden="true">◈</span>
                    Your trade history shows a disposition-effect pattern — a tendency to exit
                    winners earlier than losers. The Coach will surface this for you to reflect on.
                </div>
            )}
        </div>
    );
}
