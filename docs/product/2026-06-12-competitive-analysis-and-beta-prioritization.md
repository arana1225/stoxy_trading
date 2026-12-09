# Stoxy — Competitive Analysis & Beta Prioritization

**Date:** 2026-06-12
**Authors:** Ankit + Claude (co-founder analysis session)
**Inputs:** Web market research (June 2026), full Stoxy build state (CLAUDE.md, Waves 0–3 complete, 99 routes live)
**Decisions taken in session:** SEBI path = undecided (recommendation below) · Beta timeline = quality-gated · Beta audience = both investors & traders (pushback below) · Format = markdown in repo

---

## 1. Executive Summary

Stoxy's differentiated core — behavioral attribution from real broker data (Mirror), decision coaching (Coach), decision journaling with outcome scoring (Journal), and a compliance-enforced honesty posture — occupies genuine whitespace. **No Indian product today combines broker-connected behavioral P&L attribution with pre-trade decision coaching.** (Confidence: 85% — based on June 2026 search coverage of Tickertape, StockEdge, MarketsMojo, Univest, Jarvis, StockGro, INDmoney, Dezerv, smallcase, Zerodha Console.)

The direction risks are real, however:

1. **Regulatory ambiguity is the #1 unresolved direction question.** Several shipped features (position sizer, "calibrated ML predictions", sell-side coach nudges) sit close to the SEBI advisory/research line while Stoxy holds no RA/RIA registration.
2. **We over-built commodity surface area.** Digest, watchlists, earnings calendar, and screener-adjacent signals compete head-on with Tickertape (₹200/mo, 6M+ users) and Zerodha Console (free). These cannot be the headline.
3. **Zerodha's Kite MCP commoditizes "chat with your portfolio."** The moat must be the longitudinal decision dataset + behavioral models, not chat plumbing.
4. **Monetization is unvalidated.** Investmint died in 2024 with traction and cash but no revenue model. The beta must test willingness-to-pay, not just engagement.

**Recommended beta headline:** "See what your own behavior costs you — before your next trade." Mirror + Coach + Journal + Portfolio Health as the hero loop; everything else supporting cast.

---

## 2. Market Landscape (June 2026)

### 2.1 Category map

| Category | Players | What they do | Price anchor | Overlap with Stoxy |
|---|---|---|---|---|
| Screeners / analytics | Tickertape, StockEdge, MarketsMojo | Screening, scores (MMI, Mojo score), sentiment, scorecards | ₹200–400/mo; MarketsMojo ₹9,999–12,999/13mo | Digest, signals, watchlist, regime label |
| SEBI-registered advisory | Univest (RA, 5M+ users), Jarvis Invest (RIA, ML-driven, ~₹500cr AUM), StockGro (RA-backed, gamified) | Buy/sell calls, AI recommendations, advisory plans (Univest from ~₹6/day) | ₹2,000–15,000/yr | Coach, predictions, position sizing — *they can say "buy", we currently cannot* |
| Aggregators / wealth | INDmoney, Dezerv, Kuvera, ET Money | Multi-account aggregation, portfolio health, tax efficiency, goal alignment | Freemium | Portfolio Health, multi-account view, tax engine |
| Curated baskets | smallcase | Theme/strategy baskets + rebalancing | Per-basket fees | Strategy library, rebalance copilot |
| Broker-native | Zerodha Console + Kite MCP | Treemap, P&L heatmaps, account-value curve, tax P&L, **MCP for AI assistants on your portfolio** | Free | Portfolio overview, tax summary, chat |
| Global analogs | Danelfin (explainable 1–10 AI score), Magnifi (conversational copilot, 200+ broker aggregation), TOGGLE | Explainable AI scoring, portfolio-aware conversational guidance | $10–30/mo | Signal scores, Chat v2 design |
| Cautionary tale | Investmint (†2024) | Signal-based trading app; $2M seed; shut down after failing to find a business model despite traction | — | Strategy signals as a standalone value prop |

(Confidence in table facts: 90% — sourced from current vendor pages and 2026 reviews; pricing can drift.)

### 2.2 What nobody in the market does today

1. **Behavioral P&L attribution from real broker history.** Zerodha Console shows *what* happened (heatmaps, curves). Nobody shows *why* — return decomposed into entry timing, exits, sizing, churn; behavioral patterns (disposition effect, revenge trading, overtrading) classified from the user's own fills; a quantified "bleed report". Mirror is alone here. (Confidence: 85%.)
2. **Pre-trade decision coaching tied to your own history.** Univest/Jarvis tell you what to buy. Nobody intercepts *your* decision and stress-tests it against *your* past behavior ("you've bought post-30%-runup four times; you're down on three"). Coach buy-side + sell-side is alone here. (Confidence: 85%.)
3. **A decision journal with outcome scorecards.** Manual trading journals exist (global: TradeZella et al., trader-focused, manual entry). Auto-populated from broker data with impact scoring — not offered by any Indian retail product found. (Confidence: 80%.)
4. **Calibrated honesty as a product stance.** Every advisory competitor sells confidence ("highest accuracy" is a literal marketing category). NO_TRADE-when-gates-fail is a contrarian, defensible posture — and it aligns exactly with where SEBI is pushing the market (AI accountability framework, explainability, audit logs). Regulation is a tailwind for us and a headwind for hype-sellers. (Confidence: 75%.)

### 2.3 Where we are merely at parity (or behind)

- **Digest / earnings calendar / watchlist alerts** — Tickertape and StockEdge do this at scale, cheaper, with years of polish. Parity features. Keep them as retention surface, never as acquisition message.
- **Screening / factor scores** — Danelfin-style explainable scores are differentiated *globally* but Tickertape's scorecard covers the perceived need locally.
- **Chat on portfolio** — Kite MCP + any AI assistant now does a free version. Our chat must win on grounding (signal store + provenance + compliance gate), not on existence.
- **Buy/sell calls** — we are structurally behind registered RAs and will remain so until a registration decision is made.

---

## 3. Direction Risks — Where We're Not Pointed Right

### 3.1 Regulatory: decide the SEBI path now (Recommendation: info-only at launch, file RA in parallel)

Facts: RA Regulations amendments effective Dec 16, 2024 added AI-tool compliance measures for research services. SEBI's June 2025 consultation paper and subsequent AI accountability stance make regulated entities fully responsible for AI-generated output, requiring documentation, explainability, audit logs, and disclosure of AI assistance. (Confidence: 90%.)

What this means for Stoxy:

- **Launch beta as an information/analytics platform (Tickertape posture).** Everything already enforced by the output guard — no "buy/sell/hold", no target prices, no personalized recommendations. This is legally the safest reading and our architecture is literally built for it.
- **Three shipped features need a compliance pass before beta:**
  - *Position sizer* (`/risk/size/{symbol}`) — sizing a specific trade for a specific user is arguably personalized advice. Reframe output as generic risk math ("a 2% portfolio-risk budget at this volatility implies N shares" presented as education) or hold it back.
  - *Calibrated ML predictions* (Pro+ tier) — directional predictions per symbol look like research recommendations. Either keep them behind the beta flag (off), or strip directional framing to scenario distributions only.
  - *Sell-side Coach nudges* — "consider harvesting" / disposition nudges are the greyest area. Frame strictly as behavioral-pattern observations about the user's own history, never as a recommendation on a security.
- **File for RA registration in parallel** (not RIA — RIA's suitability/KYC burden is disproportionate for our product shape). RA unlocks: honest research notes, scenario commentary with directional language, and a real moat — competitors' "AI accuracy" marketing will face SEBI scrutiny that our calibration-gated, audit-logged pipeline passes by design. The 6-gate promotion policy and provenance invariants read like they were written to satisfy the AI accountability framework.
- I am **not a lawyer**; before beta, get one hour with a SEBI-practice securities lawyer specifically on Coach, sizer, and predictions framing. (Confidence in the recommendation direction: 80%; in specific legal boundaries: 60% — hence the lawyer.)

### 3.2 Strategy: we built horizontally; the market rewards a sharp wedge

99 routes and 25 pages before first external user is the classic over-build pattern. The risk is not wasted code — it's diluted positioning. If the landing page says "digest + signals + chat + mirror + tax + scenarios + rebalancing", we get mentally filed as "another Tickertape" and judged on their turf. The wedge is the behavioral loop (Mirror → Coach → Journal → Scorecard). Everything else is retention scaffolding around it. (Confidence: 80%.)

### 3.3 Platform: Zerodha dependence + Kite MCP

Single-broker dependence is acceptable for beta (Zerodha is the largest active-client base). But Kite MCP signals Zerodha will keep absorbing generic portfolio-AI features. Defense: our value must live in what Zerodha won't build — judgmental analysis of the user's own behavior (a broker telling users "you overtrade" cannibalizes its own revenue; brokerage economics actively *reward* churn we expose). This conflict of interest is our structural moat. Upstox adapter (P3.6, already built) de-risks platform concentration at stage 2. (Confidence: 75%.)

### 3.4 Monetization: Investmint is the ghost at this feast

Investmint had traction, $2M, and no one who would pay; liquidated 2024. Signals/information alone don't convert in India when Tickertape is ₹200/mo and brokers give analytics free. What plausibly converts: *personal* insight (Mirror bleed report quantifying "your behavior cost you ₹X last year") and *seasonal* utility (LTCG harvest before March 31). Beta must instrument willingness-to-pay even while free (`STOXY_BETA_OPEN=true`): show locked Pro labels with "beta: free" badges, run a pricing survey at D14, track which features users say they'd pay for. (Confidence: 70%.)

### 3.5 Audience: pushback on "both from day one"

You chose both investors and traders. I disagree for the beta — stated plainly: onboarding, the Daily Brief, Mirror's narrative, and Coach all read differently for a delivery investor vs an options trader, and F&O/intraday surfaces are explicitly off the MVP path. Recommend: **market to long-term/swing Zerodha investors; don't block traders.** One funnel, one message ("see what your behavior costs you"), traders self-select in fine — Mirror's churn/overtrading analysis is arguably *most* shocking for them. Revisit trader-specific surfaces (F&O panel, intraday) only at stage 3. (Confidence: 75%.)

---

## 4. Differentiation Thesis

**Stoxy is the honest mirror: the only platform that shows Indian retail investors what their own behavior costs them, coaches the next decision against their own history, and refuses to fake certainty.**

Three pillars, each mapped to a moat:

1. **Behavioral truth** (Mirror, Journal, Scorecard) — moat: longitudinal per-user decision dataset that compounds and cannot be cold-started by a competitor or by Zerodha (conflict of interest).
2. **Decision-time intervention** (Coach, Guardian, Health) — moat: integration depth (broker data + behavioral model + entry-context scoring at the moment of decision).
3. **Calibrated honesty** (output guard, 6 gates, NO_TRADE, provenance) — moat: regulatory alignment; SEBI's AI accountability regime raises rivals' costs more than ours.

---

## 5. Feature Prioritization

### 5.1 Beta launch — the hero loop (P0)

| # | Feature | Role | Pre-launch work |
|---|---|---|---|
| 1 | Connect Zerodha (OAuth + Console import) | Activation gate — everything depends on it | Token-expiry UX already hardened; measure connect-rate funnel |
| 2 | Mirror (attribution + bleed report + narrative) | **The headline.** First "aha" within 10 min of connecting | Narrative QA on real varied portfolios; empty/thin-history states |
| 3 | Portfolio Health | Fast, scannable second hit | None major |
| 4 | Decision Coach (buy-side) | The habit loop | Compliance reframe pass (§3.1) |
| 5 | Decision Journal + Scorecard | Data moat starts here | Auto-populate from trades to kill manual-entry friction |
| 6 | Chat (output-guarded) | Glue + retention | Chat v2 Phase 0 contracts already locked; ship current guarded chat, v2 iterates |
| 7 | Holdings-aware Daily Brief | Daily return trigger | Done (Connected Portfolio Stage 3) |
| 8 | Watchlist + digest + earnings calendar | Parity/retention surface | Done; do not market as headline |

### 5.2 Beta-included but soft-pedaled (P1)

- **Tax summary + LTCG harvest** — strongest conversion hook of all, but seasonal; promote hard Jan–Mar. Include at beta since it's built.
- **XIRR vs benchmark** — brutally honest "did you beat the index" number; fits the thesis, cheap to include.
- **Guardian alerts** — include, default-conservative thresholds to avoid alert fatigue.

### 5.3 Held back — stage 2 (post-beta, weeks 6–16 after launch)

- Probabilistic scenarios on portfolio (P3.1) — after compliance framing settles.
- Sell-side Coach (needs the §3.1 legal pass most).
- Rebalancing copilot — powerful but advice-adjacent; gate behind RA registration or heavy reframing.
- Multi-account/family view; Upstox adapter (both built — release when activation funnel is proven).
- Sector rotation dashboard panel.

### 5.4 Held back — stage 3 / registration-gated

- Calibrated ML predictions (Pro+) — only post-RA registration, with calibration disclosures.
- Strategy library signals — same gate.
- F&O passive info panel; intraday — only if trader segment pulls hard.
- Position sizer — re-release post-legal-review with educational framing or post-RA.

### 5.5 Cut from messaging entirely

Generic "AI stock analysis" claims, accuracy marketing, anything competing with Tickertape on Tickertape's terms.

### 5.6 Launch gates (quality-gated timeline, as you chose)

1. QA Stage 3.2-B/C/D + Stage 3.3 acceptance (52 invariants, output-guard adversarial suite to 56).
2. Securities-lawyer review of Coach/sizer/predictions framing (§3.1).
3. Real `SUPABASE_JWT_SECRET`; Redis for multi-worker; `STOXY_BETA_OPEN=true` both ends; rate limits verified.
4. Mirror narrative reviewed against 5+ real heterogeneous portfolios.
5. Pricing-signal instrumentation live (locked-tier badges + D14 survey).

---

## 6. Beta Metrics That Matter

Activation: signup → Zerodha connect rate (target ≥40%); connect → Mirror viewed (≥80%). Habit: D7/D30 retention; Coach sessions per active user per week; journal entries auto-created. Money signal: % users clicking locked Pro features; D14 pricing-survey willingness-to-pay distribution. Honesty validation: % chat sessions hitting the output guard (should be low and falling — high means users want what we won't give, which is a positioning problem to study, not a guard to loosen).

---

## 7. Open Questions (not resolvable by research)

1. RA registration: who files, cost, timeline (~3–6 months typical — verify with counsel)?
2. Beta cohort sourcing: where do the first 100 users come from (X/Twitter fintech circles, Zerodha-adjacent communities, r/IndiaInvestments)?
3. Pricing hypothesis to test: Pro at ₹249–399/mo sits between Tickertape (₹200) and StockEdge (₹399) — is behavioral insight worth a premium over screening?

---

## Sources

- [Tickertape](https://www.tickertape.in/) · [Tickertape alternatives & pricing 2026](https://www.strike.money/reviews/tickertape-alternatives) · [StockEdge vs Tickertape](https://www.techjockey.com/compare/stockedge-stock-market-software-vs-tickertape) · [MarketsMojo](https://www.marketsmojo.com/markets)
- [Univest advisory comparisons](https://univest.in/blogs/best-stock-advisor-app-in-india) · [Jarvis Invest](https://jarvisinvest.com/) · [StockGro](https://www.stockgro.club/stoxo/resources/best-stock-recommendations-app/)
- [SEBI consultation paper on AI/ML usage, June 2025](https://www.sebi.gov.in/reports-and-statistics/reports/jun-2025/consultation-paper-on-guidelines-for-responsible-usage-of-ai-ml-in-indian-securities-markets_94687.html) · [SEBI digital compliance rules 2026](https://www.mondaq.com/india/securities/1759228/sebis-new-digital-compliance-rules-what-investment-advisers-must-know-in-2026) · [SEBI RA guidelines Jan 2025](https://www.scribd.com/document/821467090/SEBI-issued-the-Guidelines-for-Research-Analysts-RA-Jan082025) · [SEBI: regulated entities responsible for AI output](https://www.lexology.com/library/detail.aspx?g=f2e36044-cc40-4c8f-8e74-79141d32031e)
- [Zerodha Console Portfolio Analytics](https://zerodha.com/z-connect/console/introducing-portfolio-analytics) · [Kite MCP announcement](https://zerodha.com/z-connect/featured/connect-your-zerodha-account-to-ai-assistants-with-kite-mcp)
- [INDmoney portfolio tracker](https://www.indmoney.com/features/track-all-investments) · [smallcase](https://www.smallcase.com/)
- [Danelfin](https://danelfin.com/) · [Danelfin review 2026](https://www.wallstreetzen.com/blog/danelfin-review/) · [Magnifi review 2026](https://www.aitoolcurator.com/ai-tools/finance-investing/magnifi/)
- [Investmint liquidation](https://entrackr.com/2024/07/trading-app-investmint-goes-for-liquidation-process/) · [Investmint shutdown report](https://business.outlookindia.com/corporate/investmint-stops-trading-operations-to-focus-on-merger-and-acquisition-strategy-report)
- [TradeJournal Pro — psychology-integrated journal research (IJERT)](https://www.ijert.org/tradejournal-pro-a-psychology-integrated-trading-journal-web-application-for-indian-retail-traders-ijertv15is052410)
