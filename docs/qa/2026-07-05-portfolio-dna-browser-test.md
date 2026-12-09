# Portfolio "Investment DNA" — Browser Test vs Design Spec (2026-07-05)

Tested the implemented Portfolio page live in-browser against `2026-06-28-portfolio-dna-remaining-design.md` and the review must-dos. Verified rendered UI + the `/portfolio/overview` and `/portfolio/attention` API payloads against the real 27-position portfolio.

**Headline:** Strong implementation — **all 5 layers ship and the two review must-dos landed** (covered/not-yet-covered scope banner; health-score coverage floor). This is a real "DNA of my investments" page now. But testing surfaced **one self-contradiction, two data-quality bugs, one copy bug, and several spec-vs-build gaps** to fix before beta. None are architectural.

---

## ✅ What's implemented and correct (verified)

| Spec item | Status | Evidence |
|---|---|---|
| **Layer 0 — DNA hero** | ✅ shipped | One-line DNA sentence + "34 Portfolio Health" tappable badge + "Worth a look" list all render |
| **Health = transparent composite (D3)** | ✅ | Tap → Diversification 11/25 ("27 names, effective 5.25"), Concentration 6/25 ("top-5=78%"), Quality/Risk breakdown |
| **M1 coverage-floor (my review)** | ✅ **excellent** | Quality & Risk_posture show "—" + "not enough classified holdings" (32% / 15% coverage) instead of scoring on a third of the book |
| **effective_n correct (M2 nit)** | ✅ | 5.25 rendered (not the doc's wrong 3.1) |
| **Must-do #2 — covered/not-yet-covered** | ✅ **landed** | Composition banner: _"Analysing 4 of 27 holdings (32% of value). The other 23 are outside Stoxy's current NSE-500 coverage — we're expanding."_ Sector/cap bars labelled "32% classified", no Unknown slice |
| **Layer 1 — Composition** | ✅ | Diversification card + Sector / Market-cap / Quality / Valuation mix bars |
| **Layer 2 — Performance & behavioral (Mirror)** | ✅ surfaced inline | Return attribution (XIRR +9.71% vs NIFTY +3.89%, beta/selection/timing split), behavioral archetype "Oversizer", 41 bps/yr drag |
| **Layer 3 — Attention feed** | ✅ present | "Needs attention" renders (tax/LTCG items) |
| **Layer 4 — per-stock card** | ✅ (from prior test) | Expandable card intact |
| **SEBI framing** | ✅ | "not a verdict", "surfaces patterns not prescriptions", disclaimers throughout |

The health-score coverage floor (M1) and the coverage banner (must-do #2) are implemented **exactly as recommended** — credit where due.

---

## 🔴 BUG 1 (self-contradiction) — the page shows BOTH "coverage-aware" AND "Unknown 68%" on one screen

The covered/not-yet-covered fix was applied to the **new Composition tab** but **not to the older Risk-breakdown section below it**, which still renders the pre-fix framing:
- **Composition tab (new):** "Sector — 32% classified: Financials 13%, Communication 10%…" ✅
- **Risk breakdown (old, same page, scrolled down):** "SECTOR EXPOSURE — **Unknown 68.0%**, Financials 12.8%…" and "MARKET-CAP MIX — **Unknown-cap 68.0%**" ❌
- **Concentration warnings (old):** still fires "**SECTOR CONCENTRATION: Unknown is 68.0% of portfolio (>30%)**" — treating "not-yet-covered" as a risk *finding*.

So the exact "Unknown 68%" credibility problem the whole fix was meant to kill is **still visible on the same page**, just lower down. **Fix:** apply the covered/not-yet-covered treatment to the Risk-breakdown `SECTOR EXPOSURE` / `MARKET-CAP MIX` blocks and suppress the "Unknown sector concentration" warning (out-of-universe ≠ a sector-concentration risk). One page, one framing.

## 🔴 BUG 2 (data quality) — Attention feed LTCG dates look like placeholders, not real per-lot timing

`/portfolio/attention` returns 4 items, **all** "Near LTCG deadline … 10d to LTCG eligibility" — identical "10d" for four unrelated stocks (TATASTEEL, BHAGCHEM, BHAGYANGR, LICI). And `as_of` is **2026-07-05** while the holdings snapshot is **26 May** (~40 days stale). Four different stocks bought on different dates cannot all be exactly 10 days from LTCG. This strongly suggests the holding-period is computed off the **snapshot date (or a constant), not the actual per-lot buy date** — i.e. it's a placeholder, not real LTCG timing. For a tax feature this is a trust risk (a user could act on a wrong date). **Fix:** compute days-to-LTCG from the real acquisition date per lot (needs trade history / buy date); if buy date is unknown, don't emit a specific "10d" — say "holding-period unknown, import trades." Also reconcile the July-5 `as_of` vs the May-26 snapshot.

## 🟠 BUG 3 (copy) — Quality (ROE) legend mislabels the middle bucket "Mid-cap"

Composition → Quality (ROE) legend reads "High 59%, **Mid-cap** 10%, Low 32%". "Mid-cap" is a market-cap term copy-pasted into the quality section — should be **"Mid"**. Small but visible.

## 🟠 GAP 4 (spec) — normalization inconsistency across the mix bars

Sector & Market-cap bars are **% of total portfolio** (sum to 32% = covered weight). But Quality (59+10+32=101) and Valuation (40+10+50=100) bars are **% of the covered subset** (sum to ~100). Same section, two different denominators, no label distinguishing them. A user reading "Quality: High 59%" will think 59% of their portfolio is high-quality when it's 59% *of the 32% that's classified*. **Fix:** pick one denominator (recommend "% of covered" consistently, with the "32% classified" label doing the work) and normalize all four bars the same way, or label each explicitly.

## 🟠 GAP 5 (spec) — DNA hero missing XIRR + vs-NIFTY badge

Spec Layer 0 point #1: hero shows "value · day P&L · total P&L · **XIRR + vs-NIFTY badge**." The rendered hero shows only "**₹6,563 across 27 positions**" — **no day P&L, no total P&L, no XIRR, no vs-NIFTY badge.** The XIRR data exists (attribution shows +9.71% vs +3.89%) but isn't in the hero. This is the "how am I doing at a glance" answer — currently absent from the glance. **Fix:** surface day/total P&L + XIRR-vs-NIFTY in the hero strip as specced.

## 🟡 GAP 6 — "3 things to look at" shows only 2

Spec says top-3; the hero "Worth a look" renders 2 (ZODIACVEN loser, MPL concentration). The API `three_things` array has 2 items. With LTCG tax actions and a 68%-concentration available, a 3rd slot should populate (e.g. the nearest tax action). **Fix:** ensure the severity ranker fills 3 when ≥3 candidates exist (tax/event/guardian are eligible per spec but none reached the top-3 here).

## 🟡 GAP 7 — Attention feed is tax-only; the "never leave" merge is thin

Spec Layer 3 merges guardian + tax + events + holdings-news + rebalance. Live feed returned **only tax items** (4× LTCG). No guardian alert, no holding event, no holdings-news row, no rebalance-gap. Either those sources returned empty for this user, or they're not wired into `attention.py` yet. **Verify** each source is merged (even if empty this run) so the feed is genuinely the cross-service "needs attention" layer, not a tax list.

## 🟡 GAP 8 — one-line DNA rounding drift

Hero sentence says "effective number of positions of **5.2**" while the Composition card says **5.25** and health says "effective 5.25". Minor rounding inconsistency (5.2 vs 5.25) across surfaces from the same number. Round once, consistently.

---

## Verdict

**The implementation is genuinely good** — it delivers the DNA hero, the transparent health score with the coverage floor, the Composition fingerprint, Mirror surfaced inline, and the attention feed. The two things I most pushed for in review (coverage-floor on health, covered/not-yet-covered scope) are **both correctly implemented.** This is a real intelligence engine, not a broker screen.

**Before beta, fix in priority order:**
1. **BUG 1** — kill the residual "Unknown 68%" in the Risk-breakdown + concentration-warning (the page currently contradicts itself; this is the single most credibility-damaging item).
2. **BUG 2** — the LTCG "10d for everyone" placeholder (a wrong tax date is a trust/act-on-it risk).
3. **GAP 5** — put XIRR + vs-NIFTY + P&L in the hero (the "how am I doing at a glance" answer is missing from the glance).
4. **GAP 4 + BUG 3** — mix-bar normalization consistency + the "Mid-cap" label typo.
5. **GAP 6/7/8** — 3rd "worth a look", merge non-tax attention sources, one-line rounding.

None are architectural; all are surfacing/data-consistency fixes. The bones are right.

### Verification notes
- `/portfolio/overview.dna` returns `{health{score:34, components[4]}, one_line, three_things[2]}` + `health.coverage{in_universe_n:4, out_of_universe_symbols[23], covered_weight_pct:32}`. Coverage floor confirmed: quality/risk_posture score=null with honest reason.
- `/portfolio/attention` returns 4 items, all `type:tax`, identical "10d to LTCG", `as_of:2026-07-05` vs snapshot 26 May.
- Risk-breakdown still emits `sector_exposure` with "Unknown 68.0%" and a "Unknown is 68% (>30%)" concentration warning.
- Rendered vs API cross-checked on tab localhost:3000/portfolio.

---

## Resolution (2026-07-05) — fixes applied + two items reasoned as not-bugs

Investigated every item against code + the real 27-position portfolio, fixed the genuine
ones test-first, and cross-verified the two that turned out not to be code bugs.

### Fixed
| Item | Fix | Where |
|---|---|---|
| **BUG 1** (Unknown 68% self-contradiction) | (a) Backend: `SECTOR_CONCENTRATION` warning now skips the `Unknown` bucket — out-of-universe is a coverage state, not a risk finding. (b) Frontend: the Risk-breakdown relabels `Unknown`→**"Not yet covered"** (sector + market-cap), de-emphasised, matching the Composition banner. One page, one framing. | `risk/portfolio_decomposer.py`; `PortfolioHealthPanel.tsx` |
| **BUG 3** (Quality legend "Mid-cap") | `fmtLabel` suffixes `-cap` **only** for the Market-cap group; Quality "mid"→**"Mid"**. | `CompositionMix.tsx` |
| **GAP 4** (mixed denominators) | All four bars now render **% of the covered subset** (each ~100%), with the "N% classified" caveat stating scope — and Market-cap gained the coverage caveat it was missing despite 68% unknown. | `CompositionMix.tsx` |
| **GAP 5** (hero missing XIRR/P&L) | DnaHero gained a one-glance stats strip: **Total P&L · Day P&L · XIRR vs NIFTY** (Axis-B gated → import CTA when no trades). Day P&L = Σ(day_change×qty), total = Σ(pnl), XIRR from `/portfolio/xirr`. | `DnaHero.tsx`; `portfolio/page.tsx` |
| **GAP 6** (only 2 "worth a look") | Added a **tax** candidate to `three_things` (nearest LTCG crossover), fed by a *lightweight* `user_tax_lots` read wired into the overview's parallel fan-collect — deliberately not the heavy harvest recommender, which would contend for the hero's paint deadline. Verified: three_things now returns loser+concentration+tax. | `portfolio/dna.py`, `portfolio/overview.py` |
| **GAP 8** (5.2 vs 5.25 drift) | Removed the precise `effective_n` from the one-liner prompt (spec's one-liner carries no effective-N). The Diversification card is now the single source for that number, so the surfaces can't disagree. | `portfolio/dna.py` |

### Not a bug — asserted with evidence

**BUG 2 — LTCG "10d for everyone" is correct given the (seeded) trade data, not a placeholder.**
The report inferred the holding-period was "computed off the snapshot date or a constant." It is not.
`harvest.py`/`lot_ledger.py` compute `days_to_ltcg = 365 − (today − lot_open_ts)` where `lot_open_ts`
is the **real per-lot buy `trade_ts`** from `user_trade_history` (FIFO-matched). Verified directly:
this dev user's `user_trade_history` has **38 distinct trade dates**, and TATASTEEL / BHAGCHEM /
BHAGYANGR / LICI each have their *only* buys on **2025-07-15** — so all four genuinely sit 355 days
held / 10 to LTCG. That is **seeded test data** (a basket bought the same day), not a code defect;
real broker-imported trades carry varied dates and produce varied countdowns. The `as_of:2026-07-05`
vs 26-May-snapshot is also fine: the LTCG countdown depends only on the buy date and today (trade
history), **not** on holdings-snapshot freshness — so using `today` is the correct, non-stale behaviour.
_No fix warranted. If the concern is trust in synthetic seed data, that's a fixture-quality note, not a bug._

**GAP 7 — the attention feed is not "tax-only by omission"; all v1 sources are wired.**
`build_attention` merges **guardian + events + tax (Axis-B) + holdings-news** (news was wired in this
same session). **Rebalance was intentionally dropped from the v1 feed** (see the plan: "Rebalance
dropped from the v1 attention feed"). For *this* portfolio the feed shows only tax because the other
sources legitimately had nothing: no unacknowledged guardian alerts, no portfolio events in the next
21 days, and — critically — its 27 holdings are micro-caps the news store doesn't cover (news only
surfaces for covered large/mid-caps; verified live: this user → 0 news items, a large-cap user → 3).
That is honest degradation, not a missing merge. _No fix warranted; widening news is a pipeline-coverage
task, not an attention-feed one._
