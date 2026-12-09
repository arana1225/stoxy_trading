# 00 — Strategy & Context

> **Read once; don't re-derive.** This is the *why*. For *interfaces* see [`00-reference.md`](00-reference.md);
> for *what to build next* see [`PROGRESS.md`](PROGRESS.md).

---

# PART 1 — STRATEGY & CONTEXT

## The Strategic Wedge

No product gives an Indian retail investor an **honest, quantified mirror of their own behavior and skill.**
They don't know if their 14% return is skill or beta; they can't see where they bleed money in rupees;
they don't know if they have an edge. Incumbents are *structurally* unable to build this: brokers profit
from trade volume ("stop overtrading" is revenue suicide); fin-fluencers profit from tips;
Tickertape/Smallcase/INDmoney sell analytics on the *market/portfolio*, never a verdict on *the user*;
Quicko/ClearTax are post-facto tax compliance. **Stoxy's subscription model is the only aligned
incentive** — that is the moat and the trust story. Closest analogs (Tradervue/Edgewonk, US) are manual-import
day-trader tools with no live broker link, no LLM coach, nothing India-specific. **Why users pay:** the audit
prices itself — "₹96,000 of fixable behavioral losses last FY" makes a ₹999/mo subscription obvious ROI.

## Maximum Capability Vision

Connecting a broker account unlocks a **behavioral goldmine**: holdings + full trade history + order
rejections + GTT discipline + margin usage + trade timestamps + the Postback webhook (real-time knowledge
of every trade). Five capabilities, **all sitting on top of Stoxy's existing model core, never replacing it:**
1. **The Honest Mirror** (Skill & Bleed Audit) — return attribution (beta vs. skill), rupee-itemized
   behavioral bleed, hidden-edge discovery. *Wave 1 headline. Lowest regulatory risk.*
2. **The AI Assistant — Chat + Decision Coach** — "Ask Stoxy" free-form Q&A + a structured Socratic
   decision flow, both grounded in the user's account, behavioral model, and Stoxy's model outputs. *Wave 1.*
3. **The Decision Journal + Impact Scorecard** — dual capture (Coach-examined + Postback-captured) running
   a self-A/B-test: examined-with-Stoxy vs. impulse decisions. *Wave 1.*
4. **The Real-Time Guardian** — Postback-driven live intervention. *Wave 2.*
5. **Portfolio Assist** (analytics suite) — health/factor decomposition, tax engine + LTCG harvest, brief,
   event calendar, XIRR. *Portfolio Health in Wave 1; rest Wave 2.*

## Context — the model core is unchanged

Stoxy's USP is honesty. The original "AI predicts NSE direction" thesis was killed by honest measurement
(0/20 models promoted, 0.51 median accuracy). The key distinction: **predicting the market** (dead) ≠
**assisting the decision and auditing the behavior** (open, doesn't need prediction). **Stoxy's engine
remains the honestly-governed model stack — CLAUDE.md Phases 2–5: calibrated quantile scenarios,
walk-forward-gated ML predictions, the 6-gate promotion policy, NO_TRADE as a valid output.** This
initiative is the **personalization + distribution + accountability layer on top of that core.** The
Mirror/Chat/Coach consume model outputs (`get_predictions`, `get_scenarios`, `get_strategy_signals`) as
tools — they are how the model core reaches the user. New ML here (attribution, behavioral classifier,
edge finder, position sizer) is *additive*.

## Pain Point Inventory

**Group A — decision-moment & behavioral (Coach + Mirror; hit every investor):**

| # | Pain | Sev | Status |
|---|---|---|---|
| A1 | Can't tell a real thesis from a feeling — buys on tips/FOMO with no examined reason | 5 | New |
| A2 | No position sizing — gut amounts, one bad call dominates the book | 5 | New |
| A3 | No idea if *this* is a sane entry (top of range, HIGH_VOL regime) | 4 | New |
| A4 | STCG vs LTCG implication hidden at sell time | 4 | Locked |
| A5 | Disposition effect — sells winners fast, holds losers, panic-sells red days | 5 | New |
| A6 | No record of *why* a position was bought — repeats mistakes | 5 | New |
| A7 | Overtrades; never sees the cost (STT/brokerage/stamp/GST/slippage) | 3 | — |
| A8 | Earnings/event blindness — can't decide hold-through vs. trim | 4 | Explain→resolved |
| A9 | No nudge when a holding moves on news + nears a mental stop | 4 | Locked |

**Group B — portfolio-state (analytics suite; skew to larger portfolios):**

| # | Pain | Sev | Status |
|---|---|---|---|
| B1 | Concentration measured at the wrong unit (15 stocks, 9 PSU banks) | 5 | Locked |
| B2 | Cost basis breaks after corporate actions (demergers, bonuses) | 5 | semi-Locked |
| B3 | LTCG harvest opportunity invisible (₹1.25L/FY tax-free missed) | 5 | Locked |
| B4 | XIRR not benchmarked vs NIFTY after SIP timing | 4 | — |
| B5 | Corporate & insider events land without prep | 4 | semi-Locked |
| B6 | Thesis drift unnoticed (Reliance refining→telecom) | 4 | semi-Locked |
| B7 | SIP underperformance silent (bottom-quartile fund on autopilot) | 4 | semi-Locked |

## Pain → Capability Mapping

| Pains | New capability | Phase |
|---|---|---|
| A1, A5, A6, A7 | Return Attribution + Behavioral Classifier + Hidden Edge Finder + Decision Journal | P1.4–P1.7, P1.11 |
| A2, A3 | Position-Sizing Engine + Entry-Context Scorer | P1.9 |
| A4 | Tax-lot ledger + sell-time tax simulator | P2.2, P1.5.1 |
| A8, A9 | Holdings-scoped event feed + Coach "hold through earnings?" | P2.5, P1.10 |
| B1, B6 | Portfolio Health (wire decomposer) + thesis-drift | P1.12, P3.4 |
| B2, B3 | Tax Engine V1 + LTCG harvest ranker | P2.2, P2.3 |
| B4 | Money-weighted XIRR vs. benchmark | P2.6 |
| B5 | Holdings-scoped event calendar + alerts | P2.5 |
| B7 | MF/Coin tier-2 review | P3.3 |

## Feature Roadmap (RICE-scored)

RICE = `Reach × Impact × Confidence / Effort`. We **override RICE on strategic grounds** for the Mirror
and Chat (the wedge and the differentiator) — RICE ranks within a strategic tier, it doesn't choose it.

| Feature | Phase(s) | Reach | Impact | Conf | Effort | RICE | Tier |
|---|---|---|---|---|---|---|---|
| F1 Connect Zerodha + history ingestion | P1.1–P1.3 | 100 | 1 | 1.0 | 3.0 | 33 | Free hook |
| F2 Honest Mirror — Skill & Bleed Audit | P1.4–P1.7 | 95 | 3 | 0.75 | 4.0 | 53 | Free teaser → Pro |
| F3 AI Assistant — "Ask Stoxy" chat | P1.8 | 90 | 3 | 0.7 | 2.0 | 95 | Pro (3-q free trial) |
| F4 AI Decision Coach (buy-side) | P1.9–P1.10 | 80 | 3 | 0.7 | 2.0 | 84 | Pro |
| F5 Decision Journal + Impact Scorecard | P1.11 | 80 | 2 | 0.8 | 1.5 | 85 | Pro |
| F6 Portfolio Health | P1.12 | 75 | 2 | 0.9 | 1.0 | 135 | Free preview / Pro |
| F7 Sell-side Coach | P1.5.1 | 80 | 2 | 0.7 | 1.5 | 75 | Pro |
| F8 Advanced Behavioral Classifier | P1.5.2 | 70 | 2 | 0.6 | 2.0 | 42 | Pro |
| F9 Real-Time Guardian | P2.1 | 70 | 3 | 0.6 | 2.5 | 50 | Pro+ |
| F10 Tax Engine V1 + LTCG Harvest | P2.2–P2.3 | 60 | 3 | 0.8 | 3.0 | 48 | Pro |
| F11 Holdings-aware Daily Brief | P2.4 | 80 | 2 | 0.8 | 1.0 | 128 | Pro |
| F12 Event Calendar + alerts | P2.5 | 80 | 2 | 0.9 | 1.0 | 144 | Free preview / Pro |
| F13 XIRR vs. benchmark | P2.6 | 70 | 2 | 0.7 | 1.5 | 65 | Pro |
| F14 Scenario simulator | P3.1 | 60 | 2 | 0.6 | 2.0 | 36 | Pro+ |
| F15 Agentic rebalancing copilot | P3.2 | 50 | 3 | 0.4 | 3.0 | 20 | Pro+ |
| F16 SIP/MF review | P3.3 | 60 | 2 | 0.5 | 2.0 | 30 | Pro+ |
| F17 Thesis-drift detector | P3.4 | 50 | 2 | 0.6 | 1.5 | 40 | Pro |
| F18 Multi-account / family view | P3.5 | 25 | 2 | 0.7 | 2.0 | 17.5 | Pro+ |

**Tiers (existing Free/Pro/Pro+):** Free = connect + holdings + Mirror teaser + Health preview + 3 chat
questions. Pro (~₹299/mo) = full Mirror, Chat, Coach, Journal, Health, tax. Pro+ (~₹999/mo) = Guardian,
scenario simulator, agentic copilot, F&O panel.

---

# PART 4 — APPENDICES

## Appendix A — AI/ML Component Design

**A.1 Return Attribution Engine** (P1.4). *Framing:* performance attribution. *Inputs:* full trade
history, historical OHLCV, NIFTY/sector indices. *Model:* V1 — Brinson-style attribution on a discrete
trade log + money-weighted (XIRR) baseline vs. a beta-matched buy-hold counterfactual; deterministic, no
training. V2 — factor model (size/value/momentum/low-vol). *Cold start:* none beyond ≥20 trades. *Eval:*
offline — reconstruct attribution on synthetic portfolios, error <1.5% per component; online — % users who
say it "told me something I didn't know." *Failure modes:* corp-action-distorted history (flag + exclude
until P2.2); bad OHLCV on illiquid names (flag + exclude).

**A.2 Behavioral Pattern Classifier** (P1.5 → P1.5.2). *Framing:* multi-label classification of behavioral
archetypes. *Inputs:* trade timestamps, holding periods, entry vs. prior-day moves, sell timing vs. market
down-days, position sizes vs. portfolio, GTT presence, order rejections. *Model:* V1 — statistical tests +
thresholds on the user's own log; V2 — gradient-boosted multi-label on pooled, consented, hand-labeled
cross-user data. *Cold start:* V1 needs ≥12 trades; V2 needs the pooled corpus. *Eval:* offline
precision/recall on a hand-labeled set; online — does flagging reduce recurrence in 30 days. *Failure
modes:* mislabeling a deliberate strategy as a bias (user confirm/dismiss → feeds V2 labels); small samples
→ show wide CIs.

**A.3 Hidden Edge Finder** (P1.6). *Framing:* segmentation + ranking. *Inputs:* trades sliced by sector /
cap / holding-period / entry setup / day-of-week. *Model:* per-segment expectancy with bootstrap CIs +
Benjamini-Hochberg FDR correction. *Cold start:* ≥~50 trades per segment for significance. *Eval:* recover
a planted edge on synthetic logs without false positives. *Failure modes:* overfitting noise (FDR is the
guard); stale edge from regime change (recompute quarterly, decay old trades).

**A.4 Position-Sizing Engine** (P1.9). *Framing:* optimization. *Inputs:* symbol ATR/realized vol, account
size, portfolio covariance, max-drawdown tolerance. *Model:* V1 — vol-target (equal risk contribution); V2
— Kelly-light with a hard fractional cap. *Cold start:* none. *Eval:* backtest vs. naive equal-rupee sizing
(risk-adjusted return, max DD). *Failure modes:* correlated holdings (use portfolio covariance, not
per-stock vol); thin-history symbols (sector-proxy vol, flagged).

**A.5 Assistant Orchestration — Chat + Coach** (P1.8/P1.10). *Framing:* LLM + tool-calling + Socratic
guard; one engine, two entry points. The model core (`get_predictions`/`get_scenarios`/`get_strategy_signals`)
is exposed as tools — this is how the trained models reach the user conversationally. *Failure modes:*
hallucinated holdings/numbers → tool-only data + numerical audit; non-Socratic drift (esp. open-ended "what
should I do") → output-guard imperative filter; sameness → cache last N interactions, lead with what's new.

## Appendix B — Risks, Compliance & Trust

**SEBI — regulatory gradient:** Mirror = **low** (describes the user's own past — fitness-tracker-like);
Coach = **medium** (live decision; must stay Socratic); Chat = **medium-high** (invites "what should I do"
directly); Guardian / Rebalancing Copilot = **medium-high** (intervenes on a live decision). Stoxy is
information + education, **not** a SEBI-registered RA/IA — stay information-only ≥12 months. **CAN say:**
"X% of your return was beta", "this behavior cost you ₹Y", "you're 38% PSU banking", "a volatility-matched
size is ~45 shares". **CANNOT say:** "buy IRFC", "sell HDFC now", "this will go up". **Enforced in code:**
system-prompt framing + post-gen imperative filter + mandatory disclaimer + Socratic-structure check + 1%
human review.

**Marketing risk:** never market "Stoxy makes you money" — market "Stoxy shows you, honestly, how good you
are and where you're bleeding". Behavior-gap framing is defensible; a returns promise is not. Counsel
reviews all public copy.

**Kite Connect ToS (verified, `kite.trade/terms/`):** §4(b) no building databases / cached copies "with
intent of redistributing" — warehousing a *consenting user's own data* appears OK; **cross-user pooling
needs counsel sign-off** (gates P1.5.2). §3(b) DPDP compliance + an end-user privacy policy. §5(a) retain
compliance logs ≥5 years. §2(a) don't display Kite market data publicly. India-only, terminable license.

**Operational:** Kite rate limits (3 req/s per app) → token-bucket, 60/30/10 split. Kite down → last cache
+ `StaleDataBanner`, disable order-dependent features. LLM hallucination → tool-only data + numerical audit
+ template fallback. Missed Postback → EOD reconciliation.

**Trust:** read-only scope, permanently for Wave 1 ("Stoxy can SEE but cannot TRADE"). The aligned-incentive
pitch: "your broker earns when you trade; we earn a flat subscription whether you trade or not." One-tap
disconnect + hard delete. The journal is the user's data — portable, exportable. Consider open-sourcing the
bleed-computation logic.

## Appendix C — Success Metrics

**North-star:** weekly active connected users × coached/journaled decisions per user per week. **Quality
co-metric:** behavior-gap improvement — does a cohort's Mirror attribution + bleed total improve quarter
over quarter.

| Category | Metric | 90-day | 1-year |
|---|---|---|---|
| Activation | New signups connecting Zerodha in first session | 30% | 45% |
| Activation | Connected users who complete the Console tradebook upload | 55% | 75% |
| Activation | Connected users who view their Mirror teaser | 80% | 90% |
| Activation | Teaser → full-Mirror (Pro) conversion | 6% | 14% |
| Engagement | Coached/journaled decisions per user per week | 1.5 | 4 |
| Engagement | "Ask Stoxy" chat sessions per user per week | 2 | 5 |
| Engagement | Journal thesis-revisit completion rate | 25% | 45% |
| Retention | 4-week retention (connected users) | 45% | 65% |
| Retention | 12-week retention (connected users) | 30% | 50% |
| Quality | Cohorts with improving QoQ bleed total | — | 55% |

## Open Questions (gate certain phases)

- **Q2** — Kite ToS §4(b): counsel sign-off on warehousing a consenting user's own data. Resolve before P1.4.
- **Q3** — Kite ToS §4(b): counsel sign-off on cross-user data pooling. **Blocks P1.5.2.**
- **Q4** — Reason capture: free text vs. tag picker. Decided: **both** (see P1.10).
- **Q5** — SEBI counsel opinion on the Chat surface ("what should I do" invites). Resolve before P1.8 ship.
