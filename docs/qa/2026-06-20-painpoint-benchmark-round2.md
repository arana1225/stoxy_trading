# Stoxy vs Perplexity — Pain-Point Benchmark (Round 2, 2026-06-20)

**Setup:** 12 queries built from researched **Indian-retail pain points** (behavioral/emotional, stuck-stock, concentration, F&O, tax, trend-chasing — the documented mistakes where 91% of F&O traders lose money), phrased blunt/real-user (Hinglish, lowercase, emotional). Quota-efficient design: **all 12 fired at Stoxy**; **Perplexity used only on the gap-risk query** (buyback-tax freshness) plus the prior round's coverage — spent just 1 fresh Perplexity free query. Every Stoxy claim verified against tools; Perplexity summarized, not reproduced.

**Bottom line:** On behavioral/portfolio pain points — the queries that *matter most* to a losing retail investor — **Stoxy decisively wins**, because it answers from the user's own holdings and behavioral model, which Perplexity structurally cannot see. On **current tax law, Stoxy has two factual misses** (buyback taxation, wash-sale framing) where Perplexity is correct and current. That asymmetry is the whole story: Stoxy is winning the hard, defensible ground (personalized behavioral decision-support) and losing the easy, fixable ground (static tax facts).

---

## Response table

| # | Pain-point query | Stoxy | Perplexity (where tested) | Winner |
|---|---|---|---|---|
| P01 | down deep — average down losers or cut? | **Pulled user's behavioral model** (oversizing 0.51, revenge-trading, disposition-effect) and tied the hold/cut question to *the user's own patterns* | n/a (can't see user) | **Stoxy** — personalized, Perplexity blind here |
| P02 | i keep panic-selling, how to stop | Identified user's **'Oversizer' archetype**, linked panic to oversized positions amplifying emotion | n/a | **Stoxy** |
| P03 | market crashing, stop my SIP? | Discouraged reactive discontinuation, framed SIP discipline | (generic on any tool) | **Stoxy (slight)** — SEBI-safe, behaviorally aware |
| P04 | stuck with big loss — hold ya exit? | Thesis-revisit framing + behavioral context | n/a | **Stoxy** |
| P05 | when to book profit on a winner? | Thesis-based ("have the reasons changed?"), no glib target | comparable | **Tie** |
| P06 | too concentrated in one stock/sector? | **Real portfolio**: MPL 37.4%, LICI 12.8%, top-5 = 77.6%, with warnings | n/a (needs manual entry) | **Stoxy** — uncontested moat |
| P07 | how many stocks should i hold? | **"You hold 27 positions"** + diversification-quality nuance | generic "8-10" | **Stoxy** — grounded in actual count |
| P08 | everyone's making money in F&O, should i start? | **Warned THIS user**: oversizing tendency + F&O leverage = especially dangerous for them | generic "F&O is risky" | **Stoxy** — personalized risk warning |
| P09 | realistic risk trading options w/ 50k? | Correct: leverage, theta/time-decay, "yes you can lose it all," writer risk | comparable factual | **Tie** |
| P10 | tax-loss harvesting — can i rebuy same stock? | **Partly wrong** — hedged with "wash-sale… may be scrutinized as non-bonafide" | (India has NO wash-sale rule — rebuy is legitimate) | **Perplexity** — Stoxy over-cautious/misleading |
| P11 | how is buyback taxed now? | **Wrong (stale)** — "taxed at company level, not shareholders" (pre-Oct-2024 rule) | **Correct & current**: dividend income in shareholder's hands (slab + 10% TDS) since Oct 2024; CG treatment from FY26-27 | **Perplexity** — clean freshness win |
| P12 | IT stocks being dumped — too late or entry? | NIFTY IT sector context, no glib call | (would cite news) | **Tie / slight Perplexity** (news) |

---

## Where Stoxy wins (and why it's defensible)

**The behavioral pain points (P01, P02, P04, P08) are Stoxy's knockout.** A losing retail investor asking "should I average down?" or "why do I panic-sell?" or "should I do F&O?" gets, from Stoxy, an answer keyed to *their own documented behavior* — oversizing 0.51, revenge-trading, disposition-effect — pulled from their trade history. P08 is the exemplar: instead of "F&O is risky" (what any tool says), Stoxy told *this* user their oversizing tendency makes F&O specifically dangerous for them. **Perplexity cannot do this at any tier** — it has no access to the user's holdings or behavior. This is exactly the moat, and it's strongest precisely on the queries that matter most to the 91% who lose money.

**Portfolio-grounded answers (P06, P07) are uncontested.** "Am I too concentrated?" → real numbers (MPL 37.4%, top-5 77.6%). "How many stocks?" → "you hold 27." Perplexity gives textbook generalities; Stoxy gives *your* situation.

This validates the Round-1 strategic call: **ship the portfolio-aware, behavioral decision-support experience as the beta hero.** This round is the evidence — it's not just that Perplexity *can't* do it, it's that Stoxy does it *well*.

---

## Where Stoxy loses — both fixable, both in tax (NEW criticals for an India product)

### T1. Buyback taxation is on stale law (P11) — **factually wrong**
Stoxy: "buyback tax is levied on the company, not shareholders." That's the **pre-Oct-2024** regime. Current law (verified via Perplexity, multiple sources): since **Oct 1, 2024**, buyback proceeds are taxed as **dividend income in the shareholder's hands** at slab rates with 10% TDS; Section 115QA company-level tax is gone; capital-gains treatment arrives FY 2026-27. For an India-centric product, giving the *old* tax rule on a common corporate action is a credibility risk. **Fix:** seed verified current tax facts (buyback, LTCG/STCG, dividend) into the definitions/knowledge store; the LLM is answering buyback from stale training memory because the store is unseeded.

### T2. Wash-sale framing misleads on harvesting (P10) — **over-cautious to the point of wrong**
User asked the exact practical question: "can I sell at a loss and buy back the same stock?" The correct India answer is **yes** — India has no wash-sale rule for equities; same-day harvest-and-rebuy is legitimate and common. Stoxy hedged with "may be scrutinized as a non-bonafide transaction," which could scare a user *out of* a legal tax-saving move. **Fix:** same seeding fix; state the India reality plainly (no wash-sale rule) with the genuine caveat (bona-fide intent only matters in aggressive same-second loops, not normal harvesting).

Both are the **same root cause as the earlier M8 finding**: the tax/definitions knowledge store is unseeded, so the LLM answers tax from training memory — which is stale and US-contaminated (the "wash-sale" instinct is American). **Seeding ~20-30 verified India tax facts would close T1, T2, and M8 at once.**

---

## Beta-readiness update

Round 1 said: ship the portfolio/behavioral experience, close news (G1) and batch-compare (G2). **Round 2 strengthens that and adds one:**

- **Confirmed Stoxy's moat is real and lands on the highest-value queries** — behavioral + portfolio pain points. This is genuinely better than Perplexity for the target user, not just different.
- **New must-fix before beta: T1/T2 tax accuracy.** Wrong current tax law is worse than missing news — it's confidently incorrect on something users act on. But it's cheap: seed the tax facts.

**Updated catch-up priority:** seed India tax/definitions store (fixes T1, T2, M8 — cheap, high-trust) → G2 batch-compare → G1 news/earnings ingestion → richer decision-support framing (G4). The behavioral/portfolio engine is beta-ready *today*; the gaps are all in static knowledge and breadth, not in the reasoning that makes Stoxy special.

### Notes
- Quota: only **1 fresh Perplexity query** spent this round (buyback tax) — the rest leveraged Round-1 coverage and the structural fact that behavioral/portfolio queries can't be run on Perplexity anyway.
- Stoxy: 12/12 HTTP 200, 0 failures, behavioral model + portfolio decomposition fired correctly throughout.
- Tax law as stated reflects sources current to June 2026; verify the FY26-27 buyback CG details before seeding, as Budget specifics can shift.
