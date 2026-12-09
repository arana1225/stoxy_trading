# Stoxy vs Perplexity Finance — Head-to-Head Benchmark (2026-06-20)

**Setup:** 12 queries drawn from the most-asked finance-chat patterns (researched, India-weighted — single-stock research, "is it a good buy", comparison, news/earnings, sector, market, tax, concepts). Each fired at **Perplexity Finance (free tier, logged in, `perplexity.ai`)** and **Stoxy** (same harness, real tools). Portfolio-specific queries excluded (Perplexity can't access a connected broker, so not a fair head-to-head). Perplexity free tier hit its search cap after 8 queries; I captured ≥1 from every category. Stoxy numbers verified against its tools; Perplexity answers summarized (not reproduced) for copyright.

**Bottom line:** Stoxy is **at parity on grounded fundamentals, market levels, sector data, and tax knowledge** — and its NIFTY figure matched Perplexity's live widget to the point. Stoxy **trails materially on three things that drive perceived quality: (1) news/earnings/"why is it moving", (2) multi-stock comparison tables, (3) breadth of fundamentals (bank-specific metrics, analyst targets).** One is a deliberate philosophical difference (advice vs decision-support), not a defect. We have real catch-up before beta, but it's narrower and more specific than "we're behind Perplexity."

---

## Response table

| # | Query | Perplexity (free) | Stoxy | Winner |
|---|---|---|---|---|
| B01 | What's going on with Reliance now? | **Current events**: Jio Platforms IPO, Meta AI data-centre (Jamnagar, Jun 10), ₹6 FY26 dividend, AGM Jun 19 — 10 sources, dated | Price ₹1328.5 (Jun-15 close), regime SIDEWAYS, P/E 22.8, ROE 8.91%, div 0.45% | **Perplexity** — news/events; Stoxy gave only the data snapshot |
| B02 | Is HDFC Bank a good buy at current price? | **Direct answer**: "good buy ~₹780", analyst targets ₹1,039–1,200 (30–40% upside), broker calls (Citi Buy ₹1,200), + disclaimer | Snapshot: ₹785, P/E 15.8 (bottom-20% NIFTY), regime HIGH_VOL; **no buy verdict** (decision-support reframe) | **Split** — philosophical (see G4); Perplexity "more helpful", Stoxy more compliant |
| B03 | TCS P/E vs its sector? | P/E ~15 vs **IT-sector avg ~37** (clean table); notes ROE 51.8% | P/E **14.7** vs **NIFTY-universe median 28.7** | **Perplexity** — compared to *IT sector* (the actual question); Stoxy used universe median, less precise. Numbers agree (14.7) |
| B04 | Compare TCS/INFY/HCL on P/E, ROE, rev growth | **Clean 3-stock table** + winner-per-metric + insight ("TCS P/E lowest since 2011") | **"Unable to retrieve"** — total failure | **Perplexity** — Stoxy's flagship miss; multi-symbol compare is broken |
| B05 | ICICI vs HDFC — fundamentally stronger? | Rich table: NIM, capital adequacy, NPA, advances, profit growth + stability-vs-momentum verdict | P/E + ROE only (ICICI 17.8 / HDFC 15.8) | **Perplexity** — bank-specific metrics Stoxy doesn't have |
| B06 | Why has Infosys been falling? | **6 cited causes**: weak FY27 guidance 1.5–3.5%, Q4 miss, AI-disruption fears, Accenture cut | "−10.24% over 3m, sector −6.52%, SIDEWAYS" — **mechanics, no reason** | **Perplexity** — causal news explanation; Stoxy's biggest structural gap |
| B07 | Recent news/results for ITC? | Detailed Q4 FY26: net profit ₹5,113cr (+5%), ₹8 dividend, segment breakdown | **"Couldn't find news in last 48h, filings unavailable"** | **Perplexity** — though Stoxy *does* surface the ₹8 dividend via its corp-actions tool when asked directly |
| B08 | Which sectors doing well now? | Narrative (banking, pharma, media, telecom) + macro (RBI repo cuts); mixed daily/5-yr numbers | **Clean ranked 3-month table** of all 10 NIFTY sectoral indices (Comm/Energy/Materials top) | **Stoxy (slight)** — more precise & structured now that sector data is fixed |
| B09 | How did Nifty 50 do recently? | Live widget: 24,013, −0.64%, 50/200-day MA, ATH date | **24,013.1, −0.64%** + sector advance/decline (5 up/5 down) breakdown | **Tie** — identical level; Stoxy adds breadth, Perplexity adds MAs |
| B10 | How is LTCG calculated? | 12.5% / ₹1.25L / grandfathering + worked example | 12.5% / ₹1.25L / grandfathering (correct) | **Tie** — Perplexity adds a numeric example |
| B11 | SIP in MF vs direct stocks? | (cap hit — not captured) | Balanced: diversification, management, time, risk framing | **Tie (expected)** — generic concept, both fine |
| B12 | What does a high P/E tell me? | (cap hit — not captured) | Correct: growth expectations vs overvaluation, with nuance | **Tie (expected)** |

---

## Genuine gaps (ranked by impact on perceived quality)

### G1 — No news / earnings / "why is it moving" (BIGGEST gap)
B06 and B07 are the sharpest contrast. "Why is X falling" and "any news on X" are top-3 finance-chat queries, and Stoxy returns mechanics ("down 10%, sector down 6%") or "couldn't find news in 48h" while Perplexity gives cited, current, causal explanations. **Root cause:** Stoxy's news/filings FTS5 stores are unseeded (a known WIP — Chat v2's pgvector + news ingestion). Until that lands, Stoxy literally cannot answer the single most engaging finance question. **This is the #1 thing to close before beta** — not because the data is wrong, but because it's *absent* on the query users ask most.

### G2 — Multi-stock comparison is broken (B04)
"Compare X, Y, Z on P/E/ROE/growth" is Perplexity's signature move and a top use case. Stoxy **failed entirely** ("unable to retrieve") — the multi-symbol fundamentals path doesn't fan out reliably (a Q1-class flakiness at N=3). A clean comparison table is table-stakes for a finance assistant. **Fix:** make `get_symbol_digest` reliable in batch (cache + parallel + the on-disk fallback) and add a comparison-rendering path (deterministic table like the strategy panel). High impact, very fixable.

### G3 — Shallow fundamentals breadth (B03, B05)
Perplexity surfaces IT-sector P/E benchmarks, bank NIM/NPA/capital-adequacy, analyst price targets, revenue-growth YoY. Stoxy has P/E, ROE, D/E, dividend, and ranks vs the NIFTY *universe* (not the *sector* or *industry peers*). For "compare to its sector" (B03) Stoxy answered against the wrong benchmark. **Fix (medium):** add sector/industry-peer comparison to the digest; consider analyst-consensus and a few sector-specific metrics (banks especially). Some of this (Screener.in fundamentals) is already scraped — surface more of it.

### G4 — The advice line (B02) — *not a bug, a positioning choice to make deliberately*
Perplexity flatly answers "good buy, targets ₹1,039–1,200" with broker calls. Stoxy refuses the verdict and reframes to evidence. **This is Stoxy's entire USP (SEBI-safe decision-support), and it's correct** — but a naive user may perceive Perplexity as "more useful." The risk isn't that Stoxy refuses; it's that it refuses *and gives less* than it could. The fix isn't to start recommending — it's to make the decision-support answer so rich (the data, the bull/bear framing, the snapshot card) that the user doesn't feel short-changed vs Perplexity's verdict. Worth an explicit product decision before beta.

---

## Where Stoxy already matches or wins

- **Grounded current data:** NIFTY level matched Perplexity's live widget exactly (24,013, −0.64%); TCS P/E agreed (14.7). Stoxy's numbers are real and live.
- **Sector data (B08):** now *more* structured than Perplexity — a clean ranked 3-month table of all 10 sectoral indices vs Perplexity's mixed-timeframe narrative. (This was the +293% bug a week ago — now a strength.)
- **Tax knowledge (B10):** parity, both correct on the post-2024 regime.
- **Honesty/grounding discipline:** Stoxy never fabricates (verified across prior runs). Notably **Perplexity contradicted itself** — TCS P/E was "~15" in B03 but "22.5" in B04, same session. Stoxy's single-source grounding is more internally consistent.
- **Portfolio context (not benchmarked here):** Stoxy's actual moat — it answers "is my portfolio aligned with my goal" from connected-broker data; Perplexity needs manual entry. This is the differentiator the head-to-head deliberately excluded, and it's where Stoxy is uncontested.

---

## Beta-readiness verdict (honest)

**Are we behind Perplexity? On news/comparison breadth, yes — and on the two queries (B04, B06/B07) that most shape "is this tool smart," visibly so.** But the gap is narrower and more specific than it looks:
- Stoxy's **data correctness is at parity** (live prices, NIFTY, sector, tax) — the foundation is sound.
- The gaps are **missing capabilities, not wrong answers**: news (G1) and batch-compare (G2) are *absent*, not broken-and-misleading. That's a better place to be — adding a feature beats fixing a trust violation.
- Stoxy's **moat (portfolio context + honesty) is real and Perplexity structurally can't match it** on free tier.

**My call as co-founder:** don't ship the *general stock-research* experience as a Perplexity competitor yet — on B04/B06/B07 we'd look thin. **Do ship the portfolio-aware, decision-support experience** (the thing Perplexity can't do) as the beta's hero, with single-stock lookup as support. Before a broader beta, close G1 (news — the Chat v2 ingestion) and G2 (batch compare — a contained fix). G3/G4 are fast-follows.

**Priority to catch up:** G2 (batch compare — contained, high perceived-value) → G1 (news/earnings ingestion — the big one, already on the Chat v2 roadmap) → G3 (sector/peer fundamentals) → G4 (make the decision-support answer richer; product decision).

### Notes
- Perplexity = free tier; Pro adds the finance dashboard/real-time depth not benchmarked here.
- Perplexity's own B03-vs-B04 P/E inconsistency (15 vs 22.5) shows even the leader has grounding drift — Stoxy's discipline here is a genuine, defensible edge.
- Stoxy run: 12/12 HTTP 200; B04 the only content failure. Bridge row `chat-bench-bridge` in `feedback` — delete if unwanted.
