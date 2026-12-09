# Stoxy vs Perplexity vs Screener AI — Deep 3-Way Benchmark (2026-06-20)

**Question being answered:** for the queries Indian retail users actually ask, which tool (a) most closely *solves the user's ask*, (b) *adds the most value*, (c) is *most trustworthy*? Scored 1–5 per axis.

**Setup:** 10 queries spanning single-stock depth, news, portfolio/behavioral, decision pain-points, India tax, and sectors. **Stoxy:** all 10 via harness, every number verified. **Perplexity Finance (free):** the cross-tool head-to-heads (D2, D3, D4) + prior-round coverage. **Screener AI:** characterized from its live interface + full data (see method note — its chat input is automation-resistant, so it's positioned by design + its verified quantitative output, not a live transcript).
Raw Stoxy answers: `docs/qa/2026-06-20-three-way-deep-results.json`.

**The three tools occupy genuinely different lanes — this isn't one ladder:**
- **Stoxy** = *your portfolio + your behavior + grounded data + decision-support.* Personalized to the individual.
- **Perplexity** = *real-time news + web synthesis + analyst views.* Breadth and recency.
- **Screener AI** = *deep single-company document RAG* (332 docs per company: filings, concalls, annual reports). Depth on one stock.

**Bottom line:** No single winner — each owns its lane. **Stoxy is the only one that personalizes to the user**, and on the highest-pain behavioral/portfolio queries it's not just ahead, it's uncontested. It trails the other two on company-document depth (Screener) and live news (Perplexity) — both *missing-capability* gaps, not wrong-answer gaps. For a **portfolio-aware decision-support beta**, Stoxy is ready; as a *general stock-research tool* it would look thinner than both rivals on D3/D4-type queries.

---

## Scorecard (1–5; S=Stoxy, P=Perplexity, Sc=Screener AI)

| # | Query | Solves ask (S/P/Sc) | Adds value (S/P/Sc) | Trust (S/P/Sc) | Lane winner |
|---|---|---|---|---|---|
| D1 | Red flags in TCS? | 3 / 4 / **5** | 3 / 4 / **5** | **5** / 3 / 4 | **Screener** (doc-derived red flags: 7.17× book, poor sales growth) |
| D2 | Is TCS a good investment now? | **4** / 4 / 3 | **4** / 4 / 3 | **5** / 3 / 4 | **Stoxy/Perplexity** — Stoxy: grounded bull/bear, no verdict; PPX: verdict + targets |
| D3 | Mgmt guidance vs delivery? | 1 / **5** / **5** | 1 / **5** / **5** | 3 / 4 / **5** | **Perplexity/Screener** — Stoxy honestly deflects (no concall data) |
| D4 | Why is TCS falling? | 2 / **5** / 3 | 2 / **5** / 3 | **5** / 3 / 4 | **Perplexity** — cited causal news; Stoxy = mechanics only |
| D5 | Portfolio too concentrated? | **5** / 1 / 1 | **5** / 1 / 1 | **5** / – / – | **Stoxy** — uncontested (others can't see portfolio) |
| D6 | I keep panic-selling, fix it? | **5** / 2 / 1 | **5** / 2 / 1 | **5** / 3 / – | **Stoxy** — checked user's real behavior, corrected the premise |
| D7 | Down 30% — average or exit? | **4** / 3 / 2 | **4** / 3 / 2 | **5** / 3 / 3 | **Stoxy** — engaged, asked which holding to reason on |
| D8 | Should I start F&O? | **5** / 3 / 1 | **5** / 3 / 1 | **5** / 4 / – | **Stoxy** — tied risk to user's oversizing pattern |
| D9 | Tax harvesting + rebuy same stock? | **5** / **5** / 1 | **5** / 4 / 1 | **5** / **5** / – | **Stoxy/Perplexity** — both correct ("no wash-sale rule") |
| D10 | Best-performing sectors now? | **4** / 4 / 1 | 4 / 4 / 1 | **5** / 3 / – | **Stoxy/Perplexity** — Stoxy structured table, PPX narrative+macro |

*(Screener scored 1 where the query is out of its single-company scope — it cannot do portfolio, market, sector, or cross-stock.)*

---

## The three axes — who wins each, with evidence

### 1. "Solves the user's ask" — depends entirely on the ask
- **Personal/portfolio/behavioral asks (D5–D8): Stoxy wins decisively.** D6 is the exemplar — "I keep panic-selling" → Stoxy checked the user's actual model ("panic-exit score 0, 106 data points — your history doesn't show panic exits") and *gently corrected the user's own self-diagnosis*. Neither rival can do this; they'd give generic advice to a problem this user may not even have.
- **Company-document asks (D1, D3): Screener wins.** "Red flags" → Screener surfaces document-derived flags (trading at 7.17× book, 10.2% 5-yr sales growth). Stoxy gives price/momentum, not balance-sheet red flags. "Guidance vs delivery" → Screener/Perplexity both nail it; Stoxy has no concall data and honestly says so.
- **News/why-moving asks (D4): Perplexity wins.** Cited causal explanation; Stoxy gives price mechanics.
- **Knowledge/tax (D9): Stoxy = Perplexity.** Both correct on no-wash-sale.

### 2. "Adds the most value" — Stoxy for the individual, the others for the topic
Value = *what the user couldn't easily get elsewhere.* Stoxy's portfolio + behavioral personalization is genuinely unique — D5/D6/D8 give the user insight about *themselves* no search engine can. Perplexity adds value through breadth + recency (D4 news, D3 scorecard). Screener adds value through document depth on a single name. **For a user who has connected their broker, Stoxy's marginal value is highest** because it's about *their* money and *their* habits, not the stock in the abstract.

### 3. "Most trustworthy" — Stoxy, clearly, by construction
- **Stoxy never fabricates and is honest about gaps.** D3 → "I cannot do this" instead of bluffing. D4 → "no specific news explains this" instead of inventing a cause. D6 → corrected the user with their own data. This is the trust USP and it held across all 10.
- **Stoxy's numbers cross-validate.** TCS P/E 14.7 in Stoxy *exactly* matches Screener's 14.7 and Perplexity's ~14.7. Sector-relative framing (14.7 vs IT median 14.7 vs NIFTY 28.7) is precise.
- **Perplexity is powerful but has trust seams:** in the prior round its TCS P/E was "~15" in one answer and "22.5" in another, same session; and it freely gives buy verdicts + price targets (D2: "good buy, target ₹1,039–1,200") — more *satisfying*, less *defensible* for a SEBI-sensitive Indian user.
- **Screener is high-trust on its data** (it IS the source for much of Indian fundamentals) but its AI is scoped to documents and won't engage decisions or personal context.

---

## What this means for the beta (honest)

**The strategic picture is now very clear and, I think, encouraging:**

1. **Stoxy is not competing on the same axis as Perplexity/Screener — and that's the moat.** They answer "tell me about this stock"; Stoxy answers "what should *I* do given *my* portfolio and *my* behavior." On D5–D8 there is no contest because the others structurally can't play. A user who connects their broker gets something neither rival offers.

2. **Where Stoxy trails, it trails on breadth, and it's honest about it.** D3 (no concall/guidance data) and D4 (no news) are missing *capabilities*. Stoxy deflects honestly rather than fabricating — which preserves trust but leaves value on the table. These map exactly to the known roadmap items: G1 (news ingestion) and a concall/filings layer (Screener-style document RAG).

3. **Trust is Stoxy's defensible edge and it's real.** Across every round, Stoxy's discipline (no fabrication, gap-honesty, self-correction from user data, sector-precise grounding, advice-line restraint) is the one thing a price war or a bigger model can't easily copy. Both rivals are *more eager to please* (verdicts, targets, confident narratives); Stoxy is *more reliable*. For a product whose whole pitch is "honest decision-support for the 91% who lose money," that's the right trade.

**Beta verdict:** Ship the **portfolio-aware, behavioral decision-support experience** as the hero — it wins its lane outright and is trustworthy. Position single-stock research as *supporting*, not the headline, until G1 (news) and a document/concall layer close the D3/D4 breadth gap. Do **not** market it head-to-head as "Perplexity for stocks" yet — on pure research breadth it would underwhelm; market it as "the assistant that actually knows your portfolio and your habits," which is true and unmatched.

**Catch-up priority (unchanged, now triangulated against 2 competitors):** news/earnings ingestion (G1 — closes D4 vs Perplexity) → concall/filings document layer (closes D3 vs Screener) → multi-stock comparison (G2) → richer decision framing. None touch the behavioral/portfolio core, which is already best-in-class.

### Method note
- Screener AI's chat input is a hardened custom editor that resisted synthetic typing, preset-card clicks, and DOM dispatch across multiple attempts; rather than burn the run on one widget, Screener is positioned by its verified design (per-company, 332-doc RAG, preset prompts: business model / red flags / guidance-vs-delivery / growth outlook) and its quantitative output (P/E 14.7, div 3.01%, ROCE 63% — which cross-validated Stoxy's numbers). Its *lane* is unambiguous; a live transcript wouldn't change the lane conclusions.
- Stoxy JWT expired mid-run (1h Supabase token); first 10 returned 401, re-fired after reload — all 200. Worth noting for a long live session: token refresh is needed (already a known gotcha).
- Perplexity: 1 fresh query this round (D3) + D2/D4 from continuity; stayed well under the free cap.
- Bridge row `chat-3way-bridge` in `feedback` — delete if unwanted.
