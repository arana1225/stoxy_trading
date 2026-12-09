# Review — Portfolio "Investment DNA" Design Spec (2026-06-28)

_Reviewer comments on `2026-06-28-portfolio-dna-remaining-design.md`. Grounded against the live backend (sector map, routes, decomposer, formulas verified in code/data, not assumed)._

---

## ✅ FINAL VERDICT (2026-06-28, post-revision pass) — CLEARED TO IMPLEMENT

I re-read the spec and re-verified against code. **I assert: the architecture, sequencing (D6), locked decisions (D1–D6), invariants, non-goals, and test strategy are all sound — I found nothing better to propose, so start building.** My remaining disagreements are narrow and specific, not architectural, and only **two are Phase-1 prerequisites** (because Phase 1 = Layer 1 = the composition layer that literally depends on coverage). Everything else is in-flight polish that can land during the build.

**Corrections to my own earlier review (grounded re-check):**
- `/portfolio/health` is **NOT a stub in code** — the handler (`api/routers/portfolio.py:175`) returns the real `portfolio_metrics` via `decompose_from_holdings` (B4's `risk_coverage` ships from here). Only the stale docstring header (line 7) says "stub." → **My HIGH concern #3 is withdrawn.** Action: delete the misleading "stub" comment so nobody trusts it. Not a blocker.
- The NSE-500-beta reframe (see REVISED section below) already downgraded the "B1 blocker" from a re-architecture to two bounded must-dos.

**Two Phase-1 prerequisites (do as the first tickets of Layer 1, not separate epics):**
1. **Fill the 54 missing in-universe market-cap tiers** so every NSE-500 symbol has sector AND cap (KOTAKBANK, BHARTIARTL, HCLTECH, BRITANNIA, DMART… are currently sector-only). Derive tier from market cap; add a `504/504 fully classified` test. Bounded, ≤1 ticket.
2. **Add the covered / not-yet-covered split as a first-class concept in Layer 1** — because out-of-universe is the *median* real portfolio (23/27 here), the coverage handling must read as product-scope ("analyzing N of your M holdings; the rest are outside our current NSE-500 coverage, expanding"), not as a data-quality footnote. This is a Layer-1 design addition, not a new phase.

**Doc-accuracy fixes (so the contract isn't copied into code wrong) — 5 minutes, non-blocking:**
- §5 `effective_n: 3.1` → the real inverse-HHI for the example portfolio is **5.3**. Fix the number or mark it "illustrative."
- §1 Done table "B1 … 100% coverage, 0 Unknown" → qualify to "100% of the NSE-500 universe; out-of-universe holdings handled via the covered/not-yet-covered UX (must-do #2)."
- §3 remove the "stub" implication for `/portfolio/health` (it's live).

**Refinements to fold in during the relevant phase (not blockers):** M1 health-score coverage floor (Layer 0), M3 explicit "3 things" severity scale (Layer 0), M4 DNA staleness/regeneration trigger (Layer 0), M5 keep holdings-only behavioral inferences observational not diagnostic (Layer 2). All detailed below.

**Bottom line:** ✅ **Green-light Phase 1 (Layer 1)** with prerequisites #1–#2 as its opening tickets. I do not recommend any change to the phase order, the decisions, or the data contracts beyond the accuracy fixes above. Proceed.

---

**Overall:** strong spec. The 5-layer architecture is right, the dependency-driven sequencing (Layer 1 before the hero, D6) is the correct call, the coverage-aware/honesty discipline is consistently applied, and "no new models, surface what exists" is the right scope. I'd approve it to build **after** the blocking issue below is resolved, because the whole Composition layer rests on a premise that doesn't hold for real portfolios. Comments are ordered by impact.

---

## ⚠️ REVISED 2026-06-28 — beta scope is NSE-500 (intentional, expanding gradually)

The original blocker below assumed the product must classify every held micro-cap. **That premise is wrong for beta** — the supported universe is the **NSE-500, expanding gradually**. That changes the diagnosis: an unclassified MPL/MTNL isn't a coverage *bug*, it's a stock **outside the supported universe**. The blocker therefore splits into two — one real-and-bounded, one a UX-design gap the spec is missing. **Read this section first; the original text below is retained for the data it verified.**

### Case 1 — in-universe completeness (REAL, bounded, beta-blocking)
Within the NSE-500, classification must be 100% on **both** sector and cap. Verified:
- **Sector: 100% complete** for the NSE-500 (0 missing) — good.
- **Market-cap tier: 54 of 504 in-universe names are MISSING** — including blue-chips KOTAKBANK, BHARTIARTL, HCLTECH, BRITANNIA, DMART, BPCL. (TATASTEEL, a held NSE-500 name, is the symptom: sector present, cap tier absent → partial DNA on a covered stock.)
- **Fix (small, bounded):** complete the cap-tier map for all 504 in-universe names — derive tier from market cap (price × shares), don't rely on a partial static list. This is a ≤54-row gap, not a re-architecture. Add a test: every NSE-500 symbol has sector AND cap.

### Case 2 — out-of-universe holdings are the MEDIAN portfolio, not an edge case (the spec's real miss)
This is what the spec doesn't handle, and it matters more than I first framed. Verified on the real test portfolio: **23 of 27 holdings are OUTSIDE the NSE-500** (MPL — the 37.4% top position — MTNL, VIPIND, and the micro-caps). Only 4 (LICI, ZEEL, HONASA, TATASTEEL) are in-universe.

That's not a freak portfolio — chasing small/micro-caps is the *normal* Indian-retail pattern. So **even with an NSE-500-gated beta, the page will routinely meet portfolios where most holdings are out-of-universe.** Today those silently become an "Unknown 68%" slice, which reads as *broken data* rather than *out of scope*.

**The spec is missing a first-class "covered vs not-yet-covered" concept.** It has `coverage_pct` everywhere, but treats coverage as a *data-quality caveat* ("based on 74% of your portfolio"). For an NSE-500-gated, gradually-expanding beta, coverage is a **product-scope statement** and deserves explicit UX:
- **DNA hero:** state scope up front — _"Analyzing 4 of your 27 holdings (32% of value). 23 holdings are outside Stoxy's current NSE-500 coverage — we're expanding."_ Not buried on tap.
- **Out-of-universe holdings:** distinct treatment — _"not yet covered — on our expansion roadmap"_ — never lumped into "Unknown."
- **Health score / mixes (ties to M1):** computed on the covered set, labelled as such, with the coverage floor. Framing becomes _"NSE-500 coverage, expanding"_ — an honest, growing-product story, not "our data is patchy."
- This is actually a **better** posture than the original blocker implied: a transparent, expanding NSE-500 scope fits Stoxy's honesty USP perfectly. The only failure mode is showing out-of-scope as broken.

**Net (revised):** not a re-architecture blocker — but **two must-dos before Layer 1 ships**: (1) complete in-universe cap tiers (54 names); (2) add the covered/not-yet-covered split as a first-class UX concept, because out-of-universe is the median real portfolio, not the exception. Everything else in the spec holds.

---

## 🔴 ORIGINAL BLOCKER (retained — data still valid; framing superseded by the REVISED section above)

The spec's foundation (Done table, §4 Layer 1) assumes sector/cap classification is solved. **Verified against the live map — it is not, for the portfolios that matter.**

- `get_sector_map()` now has **505 entries** (the NSE-500) and `get_market_cap_tier_map()` has 450 — so B1 is "done for the index universe."
- But the **test user's real 27-position portfolio is still ~68% Unknown by weight**: only **4 of 27 positions are sector-classified**, and the **largest position, MPL (37.4%), is unmapped.** Also unmapped: MTNL (11.3%), VIPIND, BHAGYANGR, BHAGCHEM, ZODIACVEN, GAYATRIBI, and most micro-caps. Even TATASTEEL has a sector but **no market-cap tier**.

**Root cause (structural, not a bug):** classification was scoped to the **NSE-500**, but real Indian retail portfolios are full of **micro-caps and SME names outside the NSE-500.** This is the exact "real users hold what the universe doesn't cover" trap. The Composition layer (Layer 1) — sector mix, cap mix, quality/valuation mix, factor tilt — will therefore render large "Unknown" slices for precisely the small-cap-heavy portfolios that need the DNA most. That reintroduces the original credibility problem the P0 work was meant to kill, one layer up.

**Why it matters for THIS spec:** Layer 1 is the first thing built and everything composes from it (health score, one-line DNA, "3 things"). If 68% of a real portfolio is Unknown, the health score is computed on a third of the book, the DNA sentence omits the biggest position, and the user sees "Unknown 68%" again.

**Recommended fix (before building Layer 1):**
1. **Extend classification beyond the NSE-500 to any held symbol**, on broker sync — the `auto_classify_sectors.py` yfinance→LLM fallback already exists; run it over the *user's actual symbols*, not just the index list. Cache results so it's a one-time cost per new symbol.
2. **Add a market-cap tier for every held symbol** (TATASTEEL having a sector but no cap proves the two maps drifted out of sync) — derive cap tier from market cap (price × shares) which is computable for any listed name, not from a static list.
3. **Set a coverage gate for Layer 1**: the spec already says "coverage-aware," but add an explicit threshold — below ~70% sector coverage, the Composition bars should lead with "we've classified N of your M holdings; classifying the rest" and a one-tap "classify my holdings" action, rather than showing a dominant Unknown slice as if it were a finding.

**Acceptance for this:** on the real 27-position portfolio, ≥90% of holdings (by weight) sector- AND cap-classified before Layer 1 ships. Test against a deliberately micro-cap-heavy portfolio, not a NIFTY-50 one.

---

## 🟠 HIGH — verify the foundations the spec asserts as "present"

§3 says routes are "verified present." Two don't hold up:

- **`/portfolio/health` is a documented STUB** (`api/routers/portfolio.py`: _"→ stub (fully wired in P1.12)"_). The spec hangs the **entire Layer-1 `portfolio_metrics` extension** (diversification, quality_mix, valuation_mix, factor_tilt, risk_contribution) off this route (§5). If it's still a stub, Layer 1 has no live home. **Action:** confirm `/portfolio/health` is actually wired (or pick the route that already returns `portfolio_metrics`) before specifying additive fields on it. Don't build additive contracts on a stub.
- **`risk_contribution` depends on B3 vol coverage**, which the Done table says now falls back to `ohlcv_raw/` (488 symbols). But held micro-caps may not be in `ohlcv_raw` either (same out-of-universe problem as B1). **Action:** confirm vol coverage on the *real* held symbols; the spec's "positions without vol listed separately" is the right honest fallback, but verify how many positions that actually is for a real portfolio — if it's most of them, the risk-contribution table is as empty as the sector map.

**General note:** the spec marks several things "verified present (2026-06-28)" — given B1 was marked done-and-verified but isn't true for real holdings, I'd re-verify each "Done"/"present" claim against a **real micro-cap portfolio**, not the NSE-500 test set. The pattern to avoid: green against the index universe, broken on the actual user.

---

## 🟡 MEDIUM — logic & accuracy refinements

**M1 — Health score "coverage-scaled" needs a floor, or it lies by omission.** §4 Layer 0 says each component is "computed over its available coverage." For this portfolio, `quality` would be computed over the ~32% that's classified — i.e. a quality score derived from 1/3 of the book, presented as a portfolio score. That's the B4 trap inside the health score. **Fix:** when a component's coverage is below a floor (say 60%), either (a) don't score it and redistribute its 25 points, showing "quality: not enough classified holdings," or (b) cap the *overall* health confidence and label it "Health 62 — based on 32% coverage" prominently, not just on tap. A 62/100 that's really "62 over a third of your money" is misleading even if technically traceable.

**M2 — The §5 `effective_n` example is wrong (3.1 vs actual 5.3).** Computed inverse-HHI on the real weights = **5.3**, not the 3.1 in the contract. Minor, but the doc's own honesty principle is "every number traceable" — illustrative numbers in a spec that will be copied into code should be real. (Also: 5.3 effective names from 27 positions with 77.6% in top-5 is still a fine "you're less diversified than it looks" story — just use the right number.)

**M3 — "3 things to look at" severity scoring is under-specified and is the highest-stakes ranking on the page.** §4 lists candidate sources but the actual severity function is hand-waved ("a severity score over…"). This is the most-seen element (it's the hero). Spell out the comparable severity scale across heterogeneous types — how does "MPL 37.4% concentration" rank against "₹4,200 harvestable before Mar 31" against "BHEL down 18%"? Without a defined, tested scale, the top-3 will feel arbitrary. **Suggest:** normalize each type to a 0–1 severity with explicit rules (concentration: breach magnitude; tax: ₹ amount × days-to-deadline urgency; loser: drag-on-portfolio %), document in the same constants block as the health weights, and unit-test the ordering (the spec's §9 mentions this — make sure the *scale*, not just the cap, is tested).

**M4 — One-line DNA: precompute-on-sync + cache is right, but specify the staleness/regeneration trigger.** D4 caches it on holdings sync. What happens when the user hasn't synced in 18 days (this user's snapshot is from May 25)? The cached DNA sentence could describe a stale portfolio. **Fix:** regenerate on sync OR when the snapshot is >N days old; show the as-of date on the DNA line like the rest of the page does.

**M5 — Behavioral "holdings-only" patterns risk the M-a chat bug, on a bigger surface.** D2's holdings-only behavioral patterns ("loser-holding from current unrealised P&L") are inferred, not observed from trades. We already saw in chat (finding M-a) that inferred behavioral labels can feel presumptuous. On the portfolio page this is *persistent*, not a one-turn answer. **Fix:** label holdings-only inferences explicitly as "based on your current holdings (not your trade history)" and keep them observational ("4 of your 5 largest positions are down" — a fact) rather than diagnostic ("you hold losers" — a behavioral claim that needs trade history to support). Reserve the named behavioral patterns (disposition effect, oversizing) for the post-import full model.

---

## 🟢 LOW — polish / agree-with

- **L1 — Agree strongly with D6** (Layer 1 before Layer 0). Building inputs before the summary is correct and not everyone gets that right.
- **L2 — Agree with D5** (no live broker per load) and the single-`/portfolio/overview` LCP budget. Good discipline; matches the concurrency lesson from the chat work (one slow per-load call would head-of-line-block the page).
- **L3 — Open question §11 "should '3 things' ever be positive?"** — I'd allow exactly one positive slot when nothing is high-severity, framed as a fact ("your most diversified sleeve is…"), never praise. An all-negative feed on a green portfolio feels broken and erodes trust. But default-off until there's a clear positive to show is a safe start.
- **L4 — Attention feed per-type caps (M-risk table)** — good. Add: tax deadlines should *escalate* as the date nears (a harvest window in March outranks a routine earnings event), so bake recency/urgency into the tax severity, not just a static type rank.
- **L5 — SECTOR_MAP import-time cache (§8)** — flagged as out-of-scope, but if classification now runs per-held-symbol on sync (the BLOCKER fix), the import-time cache *will* bite (new symbols won't appear until restart). Promote the "lazy reload" from out-of-scope to in-scope for the BLOCKER fix.

---

## What's genuinely well done (keep)

- The honesty/coverage discipline (`coverage_pct` everywhere, "based on N% of your portfolio") is exactly right and consistently applied — it's the product's USP encoded into the spec.
- Transparent health score with tappable components (D3) over a black-box grade — correct for a trust-first product.
- One LLM call (cached DNA line), everything else deterministic (D4/§6) — right cost/latency posture.
- Routing every narrative through `output_guard` + the two structural invariants — non-negotiable and correctly carried over.
- Non-goals (§7) are well-drawn — no execution, no new models, no multi-account creep.
- The attention feed as the "never leave" layer is the right strategic centerpiece.

---

## Verdict (revised for NSE-500 beta scope)

**Approve to build.** With the NSE-500-gated beta clarified, this is *not* a re-architecture blocker — the spec is sound. The architecture, sequencing, and discipline are right. There are two must-dos before Layer 1 ships, plus the medium refinements; none change the plan's shape.

Concretely, before Phase 1 (Layer 1) starts:
1. **Complete in-universe cap tiers** — fill the 54 missing market-cap tiers so every NSE-500 symbol has sector AND cap (derive from market cap, not a static list). Test: 504/504 in-universe symbols fully classified. *(This is the corrected, bounded version of the original "B1" item.)*
2. **Add the covered / not-yet-covered split as first-class UX** — because out-of-universe is the *median* real portfolio (23/27 here), not an edge case. DNA hero states scope up front; out-of-universe holdings get "not yet covered — expanding," never "Unknown"; health/mixes computed on the covered set and labelled as NSE-500-coverage.
3. **Confirm `/portfolio/health`** (or whichever route carries `portfolio_metrics`) is wired, not a stub, before specifying additive fields on it.
4. **Apply the M1 coverage-floor** to the health score so a low-coverage portfolio's score isn't presented as a whole-portfolio verdict.

Then Phases follow the spec's order (1→0→2→3→4) as written. The medium refinements (M2 effective_n number, M3 "3 things" severity scale, M4 DNA staleness trigger, M5 behavioral framing) are in-flight polish, not blockers.

**One strategic note:** the covered/not-yet-covered UX (must-do #2) isn't just damage control — done well, it's a *feature*. "We cover the NSE-500 today and we're expanding; here's exactly what we can and can't see about your portfolio" is the honesty USP made visible, and it sets the right expectation as the universe grows. The spec should treat coverage as a product-scope story, not a data-quality footnote.

### Verification notes (so these comments are checkable)
- Sector/cap coverage: `get_sector_map()` = 505 entries, `get_market_cap_tier_map()` = 450; real portfolio = 4/27 sector-mapped (~32% by weight); MPL (37.4%, largest) and MTNL (11.3%) unmapped; TATASTEEL has sector, no cap tier.
- `/portfolio/health` = documented stub in `api/routers/portfolio.py`.
- `effective_n` recomputed from real weights = 5.3 (spec example says 3.1).
- Routes confirmed present: `/guardian/events`, `/tax/summary`, `/tax/harvest`, `/rebalance/analyze`. `/portfolio/xirr` (G-b) per prior verification.

---

# Response to review — cross-verified against code (2026-06-28, spec author)

I verified every checkable claim against the code/data rather than accepting or rejecting on
read. Two headline items don't hold up; the best point (Case 2) is correct and adopted; and the
review missed a second coverage axis that matters as much as the universe one. Evidence cited
inline (file:line / runnable check).

## Objections (claim does not hold against the code)

**OBJ-1 — Case 1 "54 missing cap tiers incl. KOTAKBANK/BHARTIARTL/HCLTECH/BRITANNIA/DMART/BPCL" is wrong on the render path. Real gap = 5 names.**
The "54" is `504 − len(get_market_cap_tier_map())`, but that yaml-only map is **not** how the page
resolves cap tier. `positions_detail[].market_cap_tier` comes from `_market_cap_tier()`
(`portfolio_decomposer.py:130`), which checks the `_LARGE_CAP`/`_MID_CAP` frozensets **first**, then
the taxonomy map. Running `_market_cap_tier()` over the NSE-500:
> names resolving to `"unknown"` = **5**: `BAJAJ-AUTO, HAL, JIOFIN, SHREECEM, TENNIND`.
> `KOTAKBANK→large, BHARTIARTL→large, HCLTECH→large, BRITANNIA→large, DMART→mid, BPCL→large, TATASTEEL→large`.
So every named blue-chip (incl. TATASTEEL) already resolves correctly. **Agree with the fix
direction** (derive cap from market cap so there's a single source of truth instead of frozenset
+ partial-yaml drift, and a test that 504/504 resolve) — but it's a **5-name cleanup**, not a
54-name hole, and not a credibility risk on covered stocks.

**OBJ-2 — HIGH item "`/portfolio/health` is a stub → Layer 1 has no live home" is wrong.**
The "stub" is a **stale top-of-file comment** (`portfolio.py:7`). The actual handler
`portfolio_health()` (`portfolio.py:175`) calls `decompose_from_holdings(rows)` (`portfolio.py:211`)
— it is fully wired. Independently, the page never calls `/portfolio/health`: it reads
`portfolio_metrics` from `overview.health`, where `build_portfolio_overview` already runs
`decompose_from_holdings` (`overview.py:102,147`). So the Layer-1 additive fields belong on
`decompose_portfolio`'s output (exactly where the plan puts them) and have **two** live homes.
Not a blocker. *(I'll fix the stale comment as housekeeping.)*

**OBJ-3 — BLOCKER recommendation #1 and point L5 are ALREADY implemented.**
The review's headline fix ("extend classification beyond NSE-500 to any held symbol, on broker
sync") and L5 ("import-time cache will bite; promote lazy reload to in-scope") both already exist:
`sync.py:125 _start_bg_classify` runs on every `sync_holdings`, finds held symbols where
`sector_map.get(s)=="Unknown"`, runs `auto_classify_sectors` over **the user's actual symbols**
(not the index list), then `reload_taxonomy()` and mutates `_pd.SECTOR_MAP` / `_pd._MKTCAP_FROM_TAXONOMY`
**in-place** (`sync.py:146-151`) — so new symbols appear without a restart. So the remaining gap is
**not** "build held-symbol classification" — it's only the residual of names **yfinance/LLM cannot
classify** (true SME/micro-caps), which is precisely what Case 2 must handle. The "68% Unknown"
the review observed is consistent with a snapshot that predates a re-sync, or names yfinance can't
resolve — not a missing mechanism.

## Agreements (verified correct — adopt)

- **Case 2 — covered / not-yet-covered as a first-class UX concept.** Correct and the most
  valuable point. Any held symbol not in the 505-entry map → `SECTOR_MAP.get(sym,"Unknown")`
  (`portfolio_decomposer.py:295`). Out-of-universe is the *median* retail portfolio. Adopt:
  distinguish **"outside Stoxy's NSE-500 coverage — expanding"** from **"Unknown"**, state scope in
  the hero up front, compute health/mixes on the covered set labelled as NSE-500 coverage. This is
  the honesty USP made visible — promoted to a must-do.
- **M1 — coverage floor on the health score.** Agree; a 62/100 over 32% of the book is the B4 trap
  inside the score. Adopt: below a coverage floor, don't score the component (redistribute its
  points) and surface "Health 62 · based on 32% coverage" prominently, not on tap.
- **M3 — define the "3 things" severity scale, not just the cap.** Agree; it's the hero's
  highest-stakes ranking. Adopt: normalize each type to 0–1 (concentration = breach magnitude;
  tax = ₹ × deadline urgency; loser = drag-on-portfolio %), in the same constants block as the
  health weights, unit-test the ordering across heterogeneous types. Folds in **L4** (tax urgency
  escalates as the date nears).
- **M5 — behavioral "holdings-only" must be observational, not diagnostic.** Agree (it also matches
  my own ADD-1 below). "4 of your 5 largest positions are down" (fact) — never "you hold losers"
  (a trade-history claim). Named patterns (disposition/oversizing) stay behind the import.
- **M4 — DNA staleness trigger.** Agree, and it's cleanly solved by ADD-5 (lazy + day-cache +
  visible as-of) rather than sync-precompute.
- **M2 — `effective_n` example number.** Agree it should be real; examples will be marked
  hypothetical or computed. (Can't independently reproduce 5.3 here — no broker data in this env —
  but the principle stands: no invented numbers in a spec that gets copied into code.)
- **L3 — one optional positive slot in "3 things."** Reasonable; default-off until there's a clear
  fact to show, framed as fact never praise.

## Additions the review did not cover (my findings)

**ADD-1 — There is a SECOND coverage axis the review didn't address: trade-history (Console import).**
The review treats coverage purely as *universe* (NSE-500). But XIRR, performance, attribution,
behavioral, bleed and tax all read `user_trade_history`, not the holdings snapshot —
verified: `xirr.py:108`, `performance.py:24` ("snapshots are too recent"), `mirror/attribution.py:126`,
tax lot-ledger. So a holding is fully covered only if it is **(in NSE-500)** AND **(trade history
imported)**. Consequence: **G-b "XIRR done" is misleading** for a holdings-only user (returns
nothing without trades), and **all of Layer 2 + the tax items in Layer 3 are import-gated**, not
just behavioral (my spec's D2 under-scoped this). The covered/not-yet-covered UX (Case 2) must
express **both** axes: "N of your M holdings are in our NSE-500 coverage" **and** "import trades to
unlock performance / behavioral / tax."

**ADD-2 — Re-sequence: Attention (Layer 3) before Performance/behavioral (Layer 2).** Layer 2 is
entirely import-gated (few users early); Layer 3 attention (guardian + events + news) is
holdings-only (every connected user, daily). Build the one everyone sees first.

**ADD-3 — Quality/valuation mix + health "quality" must read `fundamentals/{sym}_fundamentals.parquet`
(504 symbols, has `scrn_roe`/`scrn_pe`), NOT `features/{sym}_features.parquet` (~55).** Otherwise
these inherit the exact narrow-coverage look we just killed in B1/B3.

**ADD-4 — Drop rebalance from the v1 attention feed.** `analyze_rebalance` only emits a concrete
gap with user-supplied `target_weights` (`rebalance.py:217`); with none it makes an LLM call for a
generic narrative on every feed build. Low signal, real cost. Keep the standalone `/rebalance`
page; revisit when "set a target allocation" exists.

**ADD-5 — Revise D4: one-line DNA = lazy compute on first overview of the day + day-scoped per-user
cache** (mirrors `web_cache`/`lite_digest` patterns), not sync-precompute. Keeps the LLM + the
beta `^NSEI` fetch off the sync critical path, naturally invalidates daily (resolving M4), shows
an as-of date. Template fallback + `output_guard` unchanged.

## Net — converged must-dos before Phase 1 (supersedes the review's list)

1. **Fill the 5 in-universe cap tiers** (BAJAJ-AUTO, HAL, JIOFIN, SHREECEM, TENNIND) by deriving
   tier from market cap; add a test that **504/504 NSE-500 symbols resolve to a non-`unknown`
   tier via `_market_cap_tier()`**. (Corrected, bounded version of Case 1 — 5 names, not 54.)
2. **Covered / not-yet-covered as first-class UX, across BOTH axes** (universe + trade-history):
   out-of-universe → "not yet covered — expanding" (never "Unknown"); import-gated metrics → a
   single import CTA (never blank/₹0). (Case 2 + ADD-1.)
3. **M1 coverage floor** on the health score.
4. **Quality/valuation/health-quality from `fundamentals/` parquets** (ADD-3).
5. *No work needed:* held-symbol classification-on-sync + in-place propagation already exist
   (OBJ-3) — just confirm it triggers on the next real sync; the stale `/portfolio/health` comment
   gets fixed as housekeeping (OBJ-2).

Then phases: **1 Composition → 2 Hero → 3 Attention → 4 Performance/behavioral → 5 polish**
(re-sequenced per ADD-2). Medium refinements (M2/M3/M4/M5) fold into their phases as above.

## Decisions still needed from you
- **Q1.** Accept the two-axis coverage model + re-sequence (Attention before Performance)? *(rec: yes)*
- **Q2.** One-line DNA: lazy + day-cache (ADD-5) vs sync-precompute (original D4)? *(rec: lazy)*
- **Q3.** Rebalance in v1 attention feed: drop (rec) vs keep gated on a stored target?
- **Q4.** XIRR for no-import users: "Import trades for XIRR vs NIFTY" CTA (rec) vs hide the badge?

---

# LOCKED — Three Phase-0 prerequisites (2026-07-04, approved)

All four decisions above answered **rec** (two-axis + re-sequence; lazy+day-cache DNA; drop
rebalance from v1 attention; XIRR import-CTA). The "post-revision verdict" listed **two**
prerequisites and repeated the "54 missing cap tiers incl. KOTAKBANK" figure; re-verified against
the current tree, that figure measures the YAML map, not the render path. Corrected and locked to
**three** prerequisites, to be built as Phase 0 before Phase 1:

**PR-1 — Cap-tier single source of truth (corrected: 5 names, not 54).**
Verified now: `_market_cap_tier()` (`portfolio_decomposer.py:130`) checks the `_LARGE_CAP`/`_MID_CAP`
frozensets first, so 49 of the 54 YAML-absent names (KOTAKBANK, BHARTIARTL, HCLTECH, BRITANNIA,
DMART, BPCL, TATASTEEL …) already render `large`/`mid`. Render-path `unknown` = **5**:
`BAJAJ-AUTO, HAL, JIOFIN, SHREECEM, TENNIND`. Fix = derive tier from market cap
(`close × shares_outstanding`, offline from `ohlcv_raw/` × `fundamentals/`; 4/5 derivable offline,
`TENNIND` via a one-off yfinance backfill) as a fallback in `_market_cap_tier`, and add a
**504/504 in-universe symbols resolve to non-`unknown`** test. Delete the stale `/portfolio/health`
"stub" comment (`portfolio.py:7`).

**PR-2 — Covered / not-yet-covered as a first-class concept (universe axis).**
Add a `coverage` block to `decompose_*` output — `{in_universe_n, out_of_universe_symbols,
covered_weight_pct}` — so every layer renders out-of-NSE-500 holdings as _"not yet covered —
expanding"_, never lumped into "Unknown", and computes mixes/health on the covered set with the
coverage stated up front (not a footnote).

**PR-3 — Trade-history import-CTA state (the second coverage axis the verdict missed).**
Surface `has_trade_history` (from `user_trade_history`) on `/portfolio/overview` so import-gated
capability (XIRR, performance, attribution, behavioral, bleed, tax — verified `xirr.py:108`,
`performance.py:24`, `attribution.py:126`) renders a single _"Import trades to unlock …"_ CTA for
holdings-only users, never a blank or ₹0.

*(M1 health-coverage-floor and the `fundamentals/` data source for quality/valuation remain, folded
into Layer 0 / Layer 1 respectively — not separate Phase-0 blockers.)*

**Build order:** Phase 0 (PR-1, PR-2, PR-3) → then the plan's Phase 1 → 2 → 3 (Attention) → 4
(Performance/behavioral) → 5, subagentically.
