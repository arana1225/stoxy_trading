"use client";

import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import type {
  ChatSessionMessage,
  ToolCallSummary,
  FactorScores as FactorScoresType,
  StockSnapshot as StockSnapshotType,
  KeyMetrics as KeyMetricsType,
  ComparisonPanel as ComparisonPanelType,
  SignalEntry,
  CoverageLevel,
} from "@/lib/types";
import { ToolCallChip } from "@/components/chat/ToolCallChip";
import { CitationPanel } from "@/components/chat/CitationPanel";
import { FactorScores } from "@/components/chat/FactorScores";
import { KeyMetricsCard } from "@/components/chat/KeyMetricsCard";
import { ComparisonPanel } from "@/components/chat/ComparisonPanel";
import { StockSnapshotCard } from "@/components/chat/StockSnapshotCard";
import { StrategySignalsPanel } from "@/components/chat/StrategySignalsPanel";
import { ReflectionPrompts } from "@/components/chat/ReflectionPrompts";
import { RefusalWithOptions } from "@/components/chat/RefusalWithOptions";
import { BrokerReauthCard } from "@/components/chat/BrokerReauthCard";
import { BrokerConnectCard } from "@/components/chat/BrokerConnectCard";
import { WebSearchUpgradeCTA } from "@/components/chat/WebSearchUpgradeCTA";

type Props = {
  message: ChatSessionMessage;
  toolCalls?: ToolCallSummary[];
  citations?: string[];
  factorScores?: FactorScoresType | null;
  stockSnapshot?: StockSnapshotType | null;
  keyMetrics?: KeyMetricsType | null;
  comparisonPanel?: ComparisonPanelType | null;
  strategySignals?: SignalEntry[] | null;
  reflectionPrompts?: string[];
  responseType?: "answer" | "refusal" | "fallback";
  coverageLevel?: CoverageLevel | null;
  tierRequired?: boolean;
  requiredTier?: string | null;
  brokerAuthExpired?: boolean;
  brokerNotConnected?: boolean;
  webSearchStatus?: { requires_upgrade?: boolean; quota_exhausted?: boolean; used_this_month?: number };
};

// Markdown renderer components — scoped to assistant bubble style
const mdComponents = {
  h1: ({ children }: { children?: React.ReactNode }) => (
    <div style={{ fontSize: "1rem", fontWeight: 700, marginBottom: "6px", marginTop: "14px", color: "var(--text)", letterSpacing: "-0.01em" }}>
      {children}
    </div>
  ),
  h2: ({ children }: { children?: React.ReactNode }) => (
    <div style={{ fontSize: "0.95rem", fontWeight: 700, marginBottom: "4px", marginTop: "12px", color: "var(--text)", letterSpacing: "-0.01em" }}>
      {children}
    </div>
  ),
  h3: ({ children }: { children?: React.ReactNode }) => (
    <div style={{ fontSize: "0.88rem", fontWeight: 700, marginBottom: "4px", marginTop: "10px", color: "var(--text)", textTransform: "uppercase", letterSpacing: "0.04em" }}>
      {children}
    </div>
  ),
  p: ({ children }: { children?: React.ReactNode }) => (
    <p style={{ margin: "0 0 8px", lineHeight: 1.65, color: "var(--text)" }}>
      {children}
    </p>
  ),
  strong: ({ children }: { children?: React.ReactNode }) => (
    <strong style={{ fontWeight: 700, color: "var(--text)" }}>{children}</strong>
  ),
  em: ({ children }: { children?: React.ReactNode }) => (
    <em style={{ fontStyle: "italic", color: "var(--muted)" }}>{children}</em>
  ),
  ul: ({ children }: { children?: React.ReactNode }) => (
    <ul style={{ margin: "4px 0 8px", paddingLeft: "18px", color: "var(--text)" }}>
      {children}
    </ul>
  ),
  ol: ({ children }: { children?: React.ReactNode }) => (
    <ol style={{ margin: "4px 0 8px", paddingLeft: "18px", color: "var(--text)" }}>
      {children}
    </ol>
  ),
  li: ({ children }: { children?: React.ReactNode }) => (
    <li style={{ marginBottom: "3px", lineHeight: 1.55 }}>{children}</li>
  ),
  hr: () => (
    <hr style={{ border: "none", borderTop: "1px solid var(--panel-border)", margin: "10px 0" }} />
  ),
  code: ({ inline, children }: { inline?: boolean; children?: React.ReactNode }) =>
    inline ? (
      <code style={{
        fontFamily: "var(--font-mono, monospace)",
        fontSize: "0.82em",
        background: "rgba(83,52,28,0.08)",
        borderRadius: "4px",
        padding: "1px 5px",
        color: "var(--text)",
      }}>
        {children}
      </code>
    ) : (
      <pre style={{
        fontFamily: "var(--font-mono, monospace)",
        fontSize: "0.82em",
        background: "rgba(83,52,28,0.06)",
        borderRadius: "8px",
        padding: "10px 14px",
        overflowX: "auto",
        margin: "6px 0 10px",
      }}>
        <code>{children}</code>
      </pre>
    ),
  blockquote: ({ children }: { children?: React.ReactNode }) => (
    <blockquote style={{
      borderLeft: "3px solid var(--panel-border)",
      paddingLeft: "12px",
      margin: "6px 0",
      color: "var(--muted)",
      fontStyle: "italic",
    }}>
      {children}
    </blockquote>
  ),
  table: ({ children }: { children?: React.ReactNode }) => (
    <div style={{ overflowX: "auto", margin: "8px 0" }}>
      <table style={{ borderCollapse: "collapse", width: "100%", fontSize: "0.85rem" }}>
        {children}
      </table>
    </div>
  ),
  th: ({ children }: { children?: React.ReactNode }) => (
    <th style={{
      padding: "6px 10px",
      textAlign: "left",
      fontWeight: 700,
      borderBottom: "2px solid var(--panel-border)",
      color: "var(--text)",
      whiteSpace: "nowrap",
    }}>
      {children}
    </th>
  ),
  td: ({ children }: { children?: React.ReactNode }) => (
    <td style={{
      padding: "5px 10px",
      borderBottom: "1px solid var(--panel-border)",
      color: "var(--text)",
      verticalAlign: "top",
    }}>
      {children}
    </td>
  ),
};

const _TIER_LABELS: Record<string, string> = {
  tier_1_full: "full coverage",
  tier_2_partial: "partial coverage",
  tier_3_minimal: "minimal coverage",
  out_of_coverage: "outside coverage",
};

function _coverageTierLabel(tier: string): string {
  return _TIER_LABELS[tier] ?? tier;
}

export function ChatMessage({
  message,
  toolCalls,
  citations,
  factorScores,
  stockSnapshot,
  keyMetrics,
  comparisonPanel,
  strategySignals,
  reflectionPrompts,
  responseType,
  coverageLevel,
  tierRequired,
  requiredTier,
  brokerAuthExpired,
  brokerNotConnected,
  webSearchStatus,
}: Props) {
  const isUser = message.role === "user";

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        alignItems: isUser ? "flex-end" : "flex-start",
        marginBottom: "16px",
      }}
    >
      <div
        style={{
          maxWidth: "80%",
          padding: isUser ? "12px 16px" : "14px 18px",
          borderRadius: isUser ? "18px 18px 4px 18px" : "18px 18px 18px 4px",
          background: isUser
            ? "var(--text)"
            : "rgba(255, 250, 244, 0.95)",
          border: isUser ? "none" : "1px solid var(--panel-border)",
          color: isUser ? "var(--bg)" : "var(--text)",
          fontSize: "0.9rem",
          lineHeight: 1.65,
          wordBreak: "break-word",
          boxShadow: isUser ? "none" : "0 2px 8px rgba(83,52,28,0.06)",
        }}
      >
        {isUser ? (
          // User messages: plain pre-wrap (no markdown)
          <span style={{ whiteSpace: "pre-wrap" }}>{message.content}</span>
        ) : (
          // Assistant messages: rendered markdown
          <div style={{ lineHeight: 1.65 }}>
            <ReactMarkdown
              remarkPlugins={[remarkGfm]}
              components={mdComponents as Record<string, unknown>}
            >
              {message.content}
            </ReactMarkdown>
          </div>
        )}
      </div>

      {!isUser && (
        <div style={{ maxWidth: "80%", width: "80%", paddingLeft: "4px" }}>
          {toolCalls && toolCalls.length > 0 && (
            <ToolCallChip calls={toolCalls} />
          )}
          {coverageLevel && (
            <div style={{ marginTop: "6px", display: "flex", alignItems: "center", gap: "6px" }}>
              <span style={{
                fontSize: "0.7rem",
                color: "var(--muted)",
                background: "rgba(83,52,28,0.06)",
                border: "1px solid rgba(83,52,28,0.1)",
                borderRadius: "10px",
                padding: "2px 8px",
                letterSpacing: "0.01em",
              }}>
                {coverageLevel.symbol} · {_coverageTierLabel(coverageLevel.tier)}
              </span>
            </div>
          )}
          {citations && citations.length > 0 && (
            <CitationPanel citations={citations} />
          )}
          {tierRequired && (
            <RefusalWithOptions
              message={message.content}
              requiredTier={requiredTier}
            />
          )}
          {brokerAuthExpired && <BrokerReauthCard />}
          {brokerNotConnected && !brokerAuthExpired && <BrokerConnectCard />}
          {webSearchStatus?.requires_upgrade && (
            <WebSearchUpgradeCTA reason="requires_upgrade" />
          )}
          {webSearchStatus?.quota_exhausted && (
            <WebSearchUpgradeCTA
              reason="quota_exhausted"
              usedThisMonth={webSearchStatus.used_this_month}
            />
          )}
          {keyMetrics && <KeyMetricsCard data={keyMetrics} />}
          {comparisonPanel && <ComparisonPanel data={comparisonPanel} />}
          {stockSnapshot && <StockSnapshotCard data={stockSnapshot} />}
          {strategySignals && strategySignals.length > 0 && (
            <StrategySignalsPanel signals={strategySignals} />
          )}
          {factorScores && <FactorScores data={factorScores} />}
          {reflectionPrompts && reflectionPrompts.length > 0 && (
            <ReflectionPrompts prompts={reflectionPrompts} />
          )}
        </div>
      )}
    </div>
  );
}
