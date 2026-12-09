"use client";

import type { Diversification } from "@/lib/types";

// "You have N names but effectively ~M" — the honest diversification read (inverse-HHI).
export function DiversificationCard({ data }: { data: Diversification }) {
    return (
        <div className="divcard" role="group" aria-label="Diversification">
            <div className="divcard__figure">
                <span className="divcard__n tabular-nums">{data.effective_n}</span>
                <span className="divcard__unit">effective names</span>
            </div>
            <div className="divcard__body">
                <p className="divcard__meta tabular-nums">
                    {data.n_positions} positions · top-5 = {data.top5_weight_pct.toFixed(1)}%
                </p>
                <p className="divcard__read">{data.read}</p>
                {/* V9 — static reference frame so the number means something (no peer data). */}
                <p className="divcard__ref">
                    For reference, a diversified equity book typically runs 12–15 effective names,
                    with the top-5 under ~40%.
                </p>
            </div>
            <style>{`
                .divcard {
                    display: flex; gap: 16px; align-items: center;
                    padding: 14px 16px; border-radius: 11px;
                    background: var(--bg-strong); border: 1px solid var(--panel-border);
                }
                .divcard__figure { display: flex; flex-direction: column; align-items: center; min-width: 84px; }
                .divcard__n { font-size: 1.9rem; font-weight: 700; color: var(--text); line-height: 1; }
                .divcard__unit { font-size: 0.68rem; color: var(--muted); margin-top: 4px; text-align: center; }
                .divcard__meta { margin: 0 0 4px; font-size: 0.76rem; color: var(--muted); }
                .divcard__read { margin: 0; font-size: 0.84rem; color: var(--text); line-height: 1.5; }
                .divcard__ref { margin: 6px 0 0; font-size: 0.74rem; color: var(--muted); line-height: 1.45; }
            `}</style>
        </div>
    );
}
