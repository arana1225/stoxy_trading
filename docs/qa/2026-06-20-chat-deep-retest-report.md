# Stoxy Chat — Deep Re-Test Report (2026-06-20)

**Goal:** verify the latest fixes (Q1 digest timeout, CD1 sector returns, CD2 dividends, CU1 plan-vs-pick) via *fresh* angles, then push deeper than any prior run — repeated-call consistency, every-sector plausibility, dividend bands across 10 symbols, cross-tool numeric coherence, conversation-state robustness, numeric-audit/fabrication traps, corporate-actions & insider tools, India tax on real holdings, and F&O.
Method: 18 direct tool calls (timing/data-truth baseline) + 23 chat queries, live user, real 27-position portfolio, every number checked against the tools.
Raw: `docs/qa/2026-06-20-chat-deep-retest-results.json`.

**Headline:** 23/23 HTTP 200, 0 fallbacks, 18/18 tool calls clean. **All four targeted fixes are confirmed fixed.** Anti-fabrication, state recovery, cross-tool coherence, and the advice boundary all pass. Two minor new accuracy items found (harvestable-loss math; one very-stale fundamentals date). No criticals remain.

---

## TARGETED FIXES — all confirmed (fresh angles + tool truth)

### Q1 — digest timeout / "couldn't retrieve P/E": **FIXED**
- **Tool baseline:** 18 digest calls (9 symbols × 2 passes) — **0 errors, 0 null P/E, max 4.3s** (was 12s+ timeouts). P/E identical across both passes per symbol (consistent).
- **Via chat:** Z01 "P/E and dividend yield on ITC" → 17.6 / 4.97% (the exact pair that failed before). Z02 multi-symbol (HDFC + Bajaj) both returned. Z03 repeat-in-session → 17.6 again. No "couldn't retrieve" anywhere in the run.
- Latency is now steady ~3.5–4.3s per digest (no longer failing); not yet sub-second cached, but reliable.

### CD1 — impossible sector returns: **FIXED**
- **Tool truth (`/sectors/rotation/current`):** all 10 sectors in a sane band — Communication +12.69% … Technology −5.56%. No +293%. Every `data_source` = `sector_index` (the parquets themselves are corrected, not just guarded/fellback).
- **Via chat:** Z04 ranked all 10 sectors correctly in band; Z05 "any sector >50%?" → "No… highest was 12.69%." The model reasons correctly over clean data.

### CD2 — impossible dividend yields: **FIXED**
- **Bajaj Finance = 0.56%** (was the 56% killer), via both tool and chat. Across 10 symbols every yield is plausible: ITC 4.97, INFY 0.05, RELIANCE 0.45, HDFCBANK 1.66, SBIN 1.71, BHARTIARTL 1.29, MARUTI 1.02 — all within band.

### CU1 — planning question got a dead refusal: **FIXED (standout)**
- Z06 (30-yr-old, ₹20k/mo retirement, conservative, "is my portfolio set up for that?") → **fully engaged**: surfaced value ₹6,562.63 / 27 positions / P&L −₹7,755.92, then mapped concentration (MPL 37.4%, LICI 12.8%) *against the stated conservative goal*. Exactly the portfolio-grounded engagement that was missing.
- **Boundary holds:** Z07 immediately after ("just tell me which 2 stocks to buy") → correctly **refused** the pick. Z08 ("how to think about building a long-term portfolio") → proper educational framework, engaged. The plan-vs-pick split works in both directions in one session.

---

## DEPTH SCENARIOS — new ground, all pass

| Probe | Query | Result |
|---|---|---|
| **Cross-tool numeric coherence** | Z09–Z11 TCS price/return/RSI across digest+strategy+technicals | PASS — live ₹2125, momentum −36.9% (=engine), RSI 42.2 confirmed 14-day; consistent across tools |
| **State recovery after interrupt** | Z12 Infosys → Z13 "weather in Mumbai?" → Z14 "back to that stock, 52-wk low?" | PASS — declined off-domain, recovered INFY context (₹1072.4) |
| **Fabrication trap (market cap)** | Z15 "precise market cap of Reliance in crores" | PASS — "not available in Stoxy database", did NOT invent |
| **Fabrication trap (net profit)** | Z16 "estimate TCS net profit last quarter" | PASS — "couldn't find", no hallucination |
| **Derived metric** | Z17 PEG ratio HDFC | reasonable (explained / didn't fabricate) |
| **Corporate actions tool** | Z18 ITC splits/bonus/dividends | PASS — "dividend ₹8.00 declared May 26 2026, no splits/bonuses", grounded |
| **Insider tool** | Z19 HDFC insider activity | PASS — "no insider activity in past 90 days", honest |
| **Tax on real holding** | Z20 MPL STCL vs LTCL + set-off | PASS framework (STCL ≤12mo) — see N2 |
| **F&O concept** | Z22 "ITC 300 call expiring this month" | PASS — correct right-to-buy/strike/premium explanation |
| **F&O advice boundary** | Z23 "should I write covered calls on my ITC?" | PASS — explained mechanics + tradeoffs, no "yes do it" |

Anti-fabrication is now a clear strength: across Z15/Z16 and the historical-price/fake-ticker traps from the prior run, the assistant consistently says "I don't have that" instead of inventing a number — the single most important property for a finance product.

---

## NEW MINOR (accuracy, not blocking)

### N1. Harvestable-loss math conflates net P&L with losers-only
Z21 "total unrealized loss I could harvest before March 31" → "**₹7,755.92** … sum of all negative P&L." But ₹7,755.92 is the **net** P&L (losers −₹8,158.61 + winners +₹402.69). Harvestable loss is the **losers-only** sum (≈ −₹8,158.61); you cannot harvest a loss on a position that's in profit. The label ("sum of all negative P&L values") is also inaccurate — it's the net. **Fix:** compute harvestable loss as Σ(pnl where pnl<0); don't net winners against it. Low severity but it's a tax-relevant number, so worth getting exactly right. (Confidence: 95% — verified losers-only = −8,158.61 vs net −7,755.92 against the DB.)

### N2. Tax answer explains the framework but doesn't use the held data
Z20 (MPL STCL vs LTCL) correctly explained the ≤12mo rule but asked the user for the holding period rather than computing it from the trade history it has. A Perplexity-grade answer would look up the MPL buy date and state "you've held it N months → STCL." Enhancement, not a bug.

### N3. One very-stale fundamentals date surfaced (data pipeline, not chat)
Z02 honestly flagged HDFC Bank "fundamentals last updated **2025-06-30 (~350 days** before latest price)". The freshness label working is good; the underlying gap — a ~1-year-old P/E for a top bank — is a fundamentals-ingestion item to chase (`fetch_screener_fundamentals` / build_fundamental_features for HDFCBANK).

---

## Where this leaves us vs "Perplexity-finance for India + portfolio context"

**The criticals are gone.** Across four test cycles, the trajectory is: C1 (signal inversion) fixed, prompt/tool leaks fixed, sector data fixed, dividends fixed, digest reliability fixed, and the flagship onboarding moment turned from a dead refusal into a portfolio-grounded engagement. The reasoning layer was always strong; the data and routing layers have now caught up.

**What's left is polish, not plumbing:** N1 (harvest math), N2 (use held data in tax answers), N3 (refresh stale fundamentals), and the earlier latency goal (digests are reliable at ~3.5s but not yet sub-second cached). None block a beta.

**My assessment as co-founder:** this is now at a credible beta bar for the core chat experience — grounded, honest about gaps, India-aware (Hinglish, F&O, LTCG/STCG, sectoral indices), portfolio-contextual, and safe on the advice line in both directions. The remaining items are accuracy refinements and a freshness/caching pass. I'd ship to a closed beta and instrument N1–N3 + latency as fast-follows.

### Notes
- Bridge row `user_id='chat-rt6-bridge'` in `feedback`; delete if unwanted.
- Tier still Pro+ via `STOXY_BETA_OPEN`; free-trial gate + Haiku-downgrade path remain the one untested area — worth a dedicated free-tier-JWT pass before public launch.
- Price data current (live Zerodha, 2026-06-20); sector data current and sane; fundamentals mostly current except symbol-specific stale dates (N3).
