"use client";

export type Factor = { label: string; score: number | null; note?: string };

export function SignalBars({ factors }: { factors: Factor[] }) {
    return (
        <div className="signal-bars" aria-label="Factor scores">
            {factors.map((f) => (
                <div key={f.label} className="signal-bar-row" title={f.note}>
                    <span className="signal-bar-label">{f.label}</span>
                    <span className="signal-bar-track" aria-hidden="true">
                        <span
                            className="signal-bar-fill"
                            style={{ width: `${f.score == null ? 0 : Math.max(0, Math.min(10, f.score)) * 10}%` }}
                        />
                    </span>
                    <span className="signal-bar-value">{f.score == null ? "—" : f.score.toFixed(1)}</span>
                </div>
            ))}
            <style>{`
                .signal-bars { display: flex; flex-direction: column; gap: 8px; }
                .signal-bar-row { display: flex; align-items: center; gap: 10px; }
                .signal-bar-label { width: 140px; flex-shrink: 0; font-size: 0.82rem; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
                .signal-bar-track { flex: 1; height: 6px; border-radius: 3px; background: var(--panel-border); overflow: hidden; }
                .signal-bar-fill { display: block; height: 100%; border-radius: 3px; background: var(--text); transition: width 400ms ease; }
                .signal-bar-value { width: 32px; text-align: right; font-size: 0.78rem; font-weight: 600; color: var(--text); font-variant-numeric: tabular-nums; }
            `}</style>
        </div>
    );
}
