"use client";

/**
 * CitationPanel — P1.8.12
 * Renders [src:chunk_id] citations found in an assistant message.
 * Shows source ID and a brief note about data provenance.
 */

interface CitationPanelProps {
  citations: string[];
}

export function CitationPanel({ citations }: CitationPanelProps) {
  if (!citations || citations.length === 0) return null;

  return (
    <div className="mt-2 flex flex-wrap gap-1.5">
      {citations.map((cid) => (
        <span
          key={cid}
          className="inline-flex items-center gap-1 rounded-md border border-slate-600 bg-slate-800 px-2 py-0.5 text-xs text-slate-400"
          title={`Source: ${cid}`}
        >
          <span className="text-blue-400 font-mono">[src]</span>
          <span className="max-w-[120px] truncate">{cid}</span>
        </span>
      ))}
      <span className="self-center text-xs text-slate-500">
        · Stoxy database
      </span>
    </div>
  );
}
