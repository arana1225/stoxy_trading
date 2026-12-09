"use client";

/**
 * FactorScores — P1.8.12
 *
 * SEBI-safety rules (non-negotiable):
 *   - Bars use neutral blue (#3B5BDB) ONLY — no green/yellow/red
 *   - NO aggregate / composite score shown
 *   - Labels describe data readings, not direction
 *   - Disclaimer note always visible
 *
 * Feature-flagged: render only when factor_scores is present in the API response.
 */

import type { FactorScores as FactorScoresType } from "@/lib/types";

interface FactorScoresProps {
  data: FactorScoresType;
}

function ScoreBar({ score }: { score: number }) {
  const pct = Math.round((score / 10) * 100);
  return (
    <div className="relative h-1.5 w-full overflow-hidden rounded-full bg-slate-700">
      <div
        className="absolute left-0 top-0 h-full rounded-full transition-all duration-300"
        style={{
          width: `${pct}%`,
          backgroundColor: "#3B5BDB", // indigo-700 — neutral, no signal color
        }}
      />
    </div>
  );
}

export function FactorScores({ data }: FactorScoresProps) {
  if (!data || !data.factors || data.factors.length === 0) return null;

  return (
    <div className="mt-3 rounded-lg border border-slate-700 bg-slate-800/60 p-3 text-sm">
      <div className="mb-2 flex items-baseline justify-between">
        <span className="text-xs font-medium text-slate-400 uppercase tracking-wider">
          Factor readings · {data.symbol}
        </span>
        {data.as_of && (
          <span className="text-xs text-slate-500">as of {data.as_of}</span>
        )}
      </div>

      <div className="space-y-2">
        {data.factors.map((f) => (
          <div key={f.name}>
            <div className="mb-1 flex items-center justify-between">
              <span className="text-xs text-slate-300">{f.label}</span>
              <span className="font-mono text-xs text-slate-400">
                {f.score}<span className="text-slate-600">/10</span>
              </span>
            </div>
            <ScoreBar score={f.score} />
            <p className="mt-0.5 text-[11px] leading-relaxed text-slate-500">
              {f.description}
            </p>
          </div>
        ))}
      </div>

      <p className="mt-2 border-t border-slate-700 pt-2 text-[11px] text-slate-500">
        {data.note}
      </p>
    </div>
  );
}
