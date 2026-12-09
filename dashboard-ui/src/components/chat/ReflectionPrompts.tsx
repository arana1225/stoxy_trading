"use client";

/**
 * ReflectionPrompts — P1.8.12
 *
 * Socratic questions derived from factor context.
 * These are NOT signals. They surface data observations as questions.
 *
 * Feature-flagged: only shown when reflection_prompts.length > 0
 * and the factor_scores_beta feature flag is active on the user's account.
 */

interface ReflectionPromptsProps {
  prompts: string[];
}

export function ReflectionPrompts({ prompts }: ReflectionPromptsProps) {
  if (!prompts || prompts.length === 0) return null;

  return (
    <div className="mt-3 rounded-lg border border-slate-700 bg-slate-900/50 px-4 py-3 text-sm">
      <p className="mb-2 text-xs font-medium uppercase tracking-wider text-slate-500">
        Questions to consider
      </p>
      <ul className="space-y-2">
        {prompts.map((prompt, i) => (
          <li key={i} className="flex items-start gap-2 text-slate-300">
            <span className="mt-0.5 text-slate-600">·</span>
            <span className="leading-relaxed">{prompt}</span>
          </li>
        ))}
      </ul>
      <p className="mt-2 text-[11px] text-slate-600">
        These questions are generated from quantitative readings. They do not constitute advice.
      </p>
    </div>
  );
}
