# Portfolio Page — Value Gaps & USP-Differentiator Improvements (2026-07-05)

Round-2 analysis focused on **value**, not just bugs: what's missing that would make this page the reason a user never opens Screener/Perplexity/their broker again. Grounded in (a) the live captures from this session's earlier valid-token pass (full page text of every section + API payloads), and (b) a fresh inventory of backend intelligence that exists but **isn't surfaced**.

> **Session note:** the browser test token chain expired after a multi-hour session, so this round is analysis-from-captured-data + backend inventory, not a fresh click-through. A live re-click pass is pending a fresh login — the *product* is up; only my test session lapsed.

Open UI bugs (BUG 1/3/4/5/6/8) are already tracked in `2026-07-05-portfolio-dna-browser-test.md` — not repeated here. This doc is about **value**.

---

## The frame: the page answers "what IS my portfolio" but barely "what could I DO"

The implemented page is genuinely strong at **describing** the portfolio (DNA hero, health, composition, attribution, behavioral). The value ceiling is that it stops at *description*. The differentiator — the thing that makes a portfolio-aware product irreplaceable — is turning description into **forward-looking, personalized, actionable** intelligence. Most of the machinery for that already exists in the backend and isn't wired to the page.

---

## 🟢 HIGH-VALUE: intelligence that EXISTS in the backend but isn't surfaced

### V1. Portfolio scenario simulator — "what could my portfolio do next month?"
`services/scenarios/portfolio_sim.py` (P3.1) already computes **portfolio-level calibrated return bands** (q10/q25/q50/q75/q90), **P(portfolio gain > 2%)** and **P(loss > 2%)** over 1/5/21/63-day horizons, aggregating per-symbol quantile models. **It has no route and isn't on the page.** This is the single biggest unsurfaced differentiator: no competitor can show *your specific portfolio's* probability cone. It directly answers the most emotionally relevant question ("how much could I lose/gain?") with calibrated, honest bands — perfectly on-brand for the honesty USP. **Add:** `GET /portfolio/scenario` + a "Range of outcomes (next month)" card in the DNA/Performance area. HIGH value, backend already done.

### V2. Rebalance drift — "your portfolio has drifted; here's the gap"
`services/assistant/rebalance.py::analyze_rebalance` computes drift vs target weights (decision-support, never executes, guard-wrapped). It was **intentionally dropped from the v1 attention feed** — reasonable for v1, but it's a high-value "what could I do" surface. **Add (post-v1):** a "Drift & rebalance" section — "your top-5 are 77.6% vs a balanced ~50%; here's the gap" — as neutral decision-support. Turns the concentration *finding* into an actionable *lever*.

### V3. Behavioral DNA is Mirror-gated — surface a teaser inline (the moat, hidden)
The behavioral fingerprint (Oversizer, disposition effect, 41 bps/yr drag) is the **single hardest thing for any competitor to copy** — it needs the user's trade history, which only a connected-broker product has. Today it lives inside the Mirror sub-report. Per spec D2 it should have a **holdings-only inline teaser + 1-tap import upgrade** on the main page. Verify this teaser actually renders for a no-trade-history user (in my capture it appeared only via the cached Mirror block). **This is the moat — it should be visible on first open, not one click away.**

### V4. Hidden-edge finder — "where you actually have skill"
`services/mirror/edge_finder.py::find_edges` surfaces where the user has a genuine statistical edge (e.g. the captured Mirror narrative already found "2.16% mean return, 69% win rate in 143 trades" in one segment). Surfacing "here's where you're actually good" is rare, motivating, and differentiated — most tools only tell users what they did wrong. **Add** an "Your edge" line to the behavioral strip.

---

## 🟡 MEDIUM-VALUE: value gaps in the current implementation

### V5. The DNA has no TIME dimension — no reason to come back daily
Health score, one-line DNA, and composition are all **point-in-time snapshots**. There's no "your health was 42 a month ago, now 34 — concentration rose as MPL ran up." A **trend on the health score** (and on concentration/diversification) is what makes a dashboard *sticky* — a reason to open it every morning. Right now nothing changes between visits, so there's no habit loop. **Add:** store daily health snapshots; show a sparkline + "▲/▼ since last week" on the health badge. High stickiness, modest build (the components are already computed each load).

### V6. The health score isn't ACTIONABLE — it's a number, not a lever
"34 Portfolio Health" tells the user they're unhealthy but not **the single highest-impact fix**. The differentiator is: "Your score is 34. The biggest lever: MPL is 37% of your book — bringing it under 20% would raise concentration from 6/25 toward ~15/25." That converts a passive score into a decision. The inputs already exist (component breakdown + weights). **Add:** a "biggest lever" line under the score. This is what turns "intelligence" into "decision-support."

### V7. The out-of-universe 68% is a dead zone — turn it into an expansion hook
23 of 27 holdings get **zero intelligence** (correctly labeled "not yet covered"). But the page *does* have their price/return (gainers/laggards work). Two improvements: (a) show what you *can* for them (price, P&L, 52-wk) so they don't feel abandoned; (b) make "we're expanding coverage" a **concrete hook** — "vote to prioritize MPL" or "we cover these when they enter the NSE-500" — turning a limitation into engagement. Right now 68% of the user's money is an apology.

### V8. Attention feed's "events" strand is globally empty (dead on arrival)
Verified: `portfolio_events` table has **0 rows across ALL users**, not just this one. So the earnings/ex-div/board-meeting strand of the "never leave" feed can never fire at beta. The tax strand works; guardian/news degrade honestly. **Populate the events pipeline** (holdings-scoped earnings/ex-div calendar) or the feed is 80% empty for most users. This is a data-population task, but without it the "never leave" promise is thin.

### V9. No benchmark/peer context — "is 27 names normal? is 68% concentration bad?"
The page states facts (effective 5.25, top-5 77.6%) but gives no **reference frame**. "Effective 5 names — most balanced portfolios sit at 12-15" or "a diversified NSE-500 index returned X over your holding period vs your Y" makes the numbers *mean* something. The XIRR-vs-NIFTY does this for returns; extend the pattern to composition/diversification. Privacy-safe aggregate peer context ("users with your risk profile hold ~18 names") would be a genuine differentiator, but even a static "healthy range" reference closes most of the gap.

---

## 🟠 LOWER: polish that compounds value

- **V10. Per-holding news on the card** — the chat news/web_search now works; wire it into the expandable holding card ("2 of your holdings had news today") so the user never leaves for news. (Also a known GAP.)
- **V11. Ask-Stoxy context handoff** — clicking Ask-Stoxy from a holding should pre-load chat with that symbol + the on-screen digest, connecting the two moats. (Spec Layer 4; verify it's wired.)
- **V12. "What changed since you last looked"** — a one-line diff on load ("since Monday: ZODIACVEN −8%, you crossed into LTCG on 2 holdings"). Cheap, sticky, and uniquely possible for a portfolio-aware product.

---

## Prioritized recommendation (value per unit effort)

| # | Improvement | Value | Effort | Why |
|---|---|---|---|---|
| **V1** | Portfolio scenario simulator card | ★★★ | Low (backend done, needs route+card) | Unmatched differentiator; answers "how much could I lose?" |
| **V6** | "Biggest lever" under health score | ★★★ | Low (inputs exist) | Turns the score from passive → actionable |
| **V3** | Behavioral teaser on main page | ★★★ | Low (verify/wire) | The moat, currently one click too deep |
| **V5** | Health-score trend (daily snapshots) | ★★★ | Med | The habit loop — reason to return daily |
| **V8** | Populate events pipeline | ★★ | Med (data) | Un-deads 1/4 of the attention feed |
| **V2** | Rebalance drift surface | ★★ | Med (backend done) | Concentration finding → actionable lever |
| **V7** | Out-of-universe → engagement hook | ★★ | Low | 68% of money currently an apology |
| **V9** | Benchmark/peer reference frames | ★★ | Med | Makes numbers *mean* something |
| **V4** | "Your edge" line | ★ | Low | Rare positive; motivating |
| **V10-12** | News-on-card, Ask handoff, "what changed" | ★★ | Low-Med | Compounding stickiness |

**The three I'd do first (all high-value, low-effort, backend already exists):** V1 (scenario cone), V6 (biggest lever), V3 (behavioral teaser). Together they move the page from "describes my portfolio well" to "tells me what could happen, what to do about it, and knows how I behave" — which *is* the USP.

---

## Strategic bottom line

The page currently **wins on description** — DNA, health, composition, attribution are genuinely best-in-class and honest. The value ceiling is that it's **backward- and present-looking**. The differentiator — and the reason a user would abandon every other tool — is the **forward-looking + actionable + personalized** layer: *what could my portfolio do (V1), what's the one thing to fix (V6), how do I behave (V3), and how is it trending (V5)*. Crucially, ~all of this already exists in the backend (`portfolio_sim`, `rebalance`, `behavioral_clf`, `edge_finder`) — the remaining work is **surfacing and framing**, not building intelligence. That's the same favorable position we found at the start of this project, and it's still true: the engine is there; the value is in showing it.

---

## Resolution round-1 (2026-07-06) — V1, V6, V3, V7, V12 shipped

Scope chosen: the "surface existing intelligence + actionable/sticky" cluster (no new data
pipeline or migration). Built inline, test-first for backend behaviour, dashboard build clean.

| # | What shipped | Notes |
|---|---|---|
| **V1** | "Range of outcomes · next month" card ([ScenarioOutcomeCard.tsx](../../dashboard-ui/src/components/portfolio/ScenarioOutcomeCard.tsx)) — q10–q90 band + mid + P(gain>2%)/P(loss>2%) + coverage caveat + disclaimer. | **Correction to the report:** the route was *not* missing — `GET /scenarios/portfolio` already exists and is registered. So V1 was frontend-only. Card **degrades honestly**: at <15% modelled coverage it says "not enough modelled holdings — we never show a made-up range" instead of a flat-zero band (this user is 0% modelled — all micro-caps). |
| **V6** | "Biggest lever" line under the health score. Backend `_biggest_lever` in [health_score.py](../../services/portfolio/health_score.py) picks the weakest scored component + a decision-support lever (no BUY/SELL/HOLD); rendered in DnaHero. | Live: _"Concentration is your lowest component (6/25): the top 5 are 78% of the book…"_ — exactly the report's V6 example. None when the portfolio is already healthy. 3 tests. |
| **V3** | Behavioral teaser now previews the moat (oversizing / holding losers / hidden edge) in the `insufficient_data` state, not a generic CTA. | Verified the section **is** mounted on the main page and renders for no-trade-history users (the report's "verify" ask). |
| **V7** | Out-of-universe banner is now a concrete hook: "they gain full signals, scenarios and quality/valuation as they enter NSE-500 — price & P&L still tracked below." | No fake "voting" backend (that's a product decision, deferred). |
| **V12** | "Today" line under the hero — the 1–2 biggest daily movers from existing `day_change`. | Honestly framed as **today** (no persistence), since the daily-snapshot store (V5) was out of the chosen scope. Not "since Monday". |

**Deferred (need product decisions or data/infra work — not built this round):** V2 (rebalance drift
surface), V4 ("your edge" line), V5 (health-score trend — needs a daily-snapshot table + migration),
V8 (populate `portfolio_events` — data pipeline), V9 (peer/benchmark reference — privacy design),
V10/V11 (news-on-card / Ask-Stoxy context handoff).

---

## Resolution round-2 (2026-07-10) — "fix everything that needs no business call"

Verified each remaining item against code (not the report's claims) and split by **must-fix /
fixable-now vs needs-a-business-decision**.

### Fixed now (no business decision required)
| # | What shipped | Notes / report correction |
|---|---|---|
| **V11** | Position-detail "Ask Stoxy" now hands off correctly. | **Was silently broken:** it passed `/chat?symbol=X`, but `/chat` reads only `?q=`, so it opened a blank chat. Now `/chat?q=Tell me about X` (matches the working holding-card entry). |
| **V4** | "Your edge" callout in the behavioural section — the strongest statistically-significant positive segment (dimension, avg return, win rate, trade count). | Surfaces existing `mirror.bleed.positive_edges`; descriptive stats about the user's own trades, not advice. |
| **V9 (static half)** | Reference frame on the Diversification card: "a diversified equity book typically runs 12–15 effective names, top-5 under ~40%." | Static heuristic — makes the number *mean* something. The **peer-aggregate** half (V9-peer) is deferred (privacy/data). |
| **V5** | **Health-score trend** — migration `0021_health_snapshots`, `health_history.py` (record + trend, 5 tests), opportunistic capture on overview load (no cron), sparkline + "▲/▼ since last week" delta in the health badge. | Backend attaches `dna.health.trend = {spark, delta_7d, as_of}` once ≥2 days exist. Failure-safe — a snapshot write never blocks the page. |
| **V10** | **Already wired** — no change. | The card's Block 11 "Recent news" already renders `digest.news_headlines` (the digest is fetched on expand). Degrades to empty for uncovered symbols. The report's aggregate "N holdings had news" is redundant with the V12 "Today" line. |

### Deferred — genuinely need a business/product decision (verified, not hand-waved)
| # | Why it's blocked on a decision |
|---|---|
| **V8** (events strand) | The builder code is **correct** and already degrades honestly (it explicitly skips undated earnings; `corp_actions_basis_map` has **0 future-dated** actions). The strand is empty because **no forward-dated calendar data source exists** — `earnings_calendar` returns `date: None, source: "unavailable"` (yfinance 404s on `.NS`). Fixing it = **acquiring a source (paid earnings/ex-div feed vs. building an NSE-announcements scraper)** — a cost/effort decision, not a code fix. Recommend: decide the source, or drop "events" from the advertised attention sources until one exists. |
| **V2** (rebalance drift) | `analyze_rebalance` needs **`target_weights`**; with none it just does concentration analysis (which overlaps the shipped V6 "biggest lever"). Surfacing "drift vs a *balanced* book" requires **defining the target model** (equal-weight? cap-weight? max-per-position? user-set?) — a product decision. |
| **V9-peer** | Peer/aggregate context ("users with your risk profile hold ~18 names") needs **real peer data + a privacy design** — a product/legal decision. The static reference frame (shipped above) closes most of the gap without it. |

### Founder decision (2026-07-10) — V8 / V2 / V9-peer: defer, with one "fix now" carve-out each

Reviewed the three deferred items against their stated blockers. **Verdict: defer all three, but ship the cheap honest win in each now.** The *way* we defer matters more than the defer.

**V8 (events) — DEFER the feed; FIX the false advertisement NOW.** The blocker is real (no forward-dated calendar source: yfinance `.NS` 404s; corp-map has 0 future actions). But the live risk is that the feed **advertises "events" as a merged source while it's empty for every user** — the one thing that contradicts the honesty USP (promising a capability that never fires). So do the cheap fix immediately: **stop advertising "events"** in the feed's described strands (keep the code wired but dormant), leaving an honest "tax + guardian + news" feed. Defer the source itself. When built, cheapest path is the **NSE corporate-events API the app already calls** (for FII/DII + corp-actions) — a fast-follow scraper, not a paid feed. Don't buy a feed pre-beta (budget-lean). _Confidence: 85%._

**V2 (rebalance drift) — DEFER outright; do NOT fake a target.** Two reasons converge: (1) it is **redundant with the shipped V6 "biggest lever"** for beta — both turn the concentration finding into an action, and V6 needs no target; (2) a real rebalance needs a target-weights model, and the only way to fake "balanced" (equal-weight / cap-weight) is arbitrary and edges toward prescriptive (SEBI risk). The honest version needs goal-based targets — a separate, larger surface (ties to the planning/onboarding theme). **Explicitly do not build a synthetic "balanced" target to fill the gap.** Defer until goal-setting exists. _Confidence: 90%._

**V9-peer — SPLIT (already done correctly): static frame shipped, peer data deferred.** The peer/cohort half is a genuine chicken-and-egg (no peers pre-beta) plus a privacy design — clear defer. The **static reference-frame half needs zero peer data** and was already shipped in round-2 ("a diversified book typically runs 12–15 effective names"), delivering ~80% of V9's "make the numbers *mean* something" value. Nothing more to do now; revisit peer-aggregate post-beta once there's a user base + privacy design. _Confidence: 88%._

**Through-line:** these three are exactly the items with real external dependencies — a data feed, a target model, a user base. Deferring them is correct; letting dependency-heavy work gate beta would be the mistake. Beta-critical portfolio work remains the UI bugs (BUG 1 especially) + the no-dependency differentiators already shipped (V1/V6/V3). _Overall confidence in this defer/fix call: 88%._

**Actioned (2026-07-10):** Agreed with all three. Implemented the V8 carve-out — the attention
feed's events strand is now **wired but dormant** (`_EVENTS_ENABLED = False` in `services/portfolio/attention.py`):
`_event_items` short-circuits (no wasted yfinance calls), the module docstring advertises only the
three live strands (guardian · tax · news), and a `test_events_dormant_by_default` locks it in while
the wired path stays covered via an `events_enabled` fixture. Source itself deferred (NSE
corp-events fast-follow — flip the one flag when it lands). V2 and V9-peer need no code — deferred
as decided, with **no synthetic target built** (V2) and the static reference frame already shipped (V9).
_(Note: the overview's own events call still runs, feeding the — always-empty — three_things "event"
candidate; it's honest-empty, not advertised. Gating it there too is a small perf follow-up, not part
of this carve-out.)_

### Verification notes
- ~~`services/scenarios/portfolio_sim.py` exists (P3.1, portfolio q10-q90 bands + P(gain/loss)), **no route**~~ — **corrected: the route exists** at `GET /scenarios/portfolio` (`api/routers/scenarios.py`, registered in `api/main.py`). V1 shipped as the missing frontend surface.
- V8 "portfolio_events = 0 rows" is a **symptom, not the cause** — `get_portfolio_events` computes live + persists; it returns 0 for large-caps too (RELIANCE/INFY/HDFCBANK), because the upstream dated-calendar source is unavailable.
- V10/V11 verified in code: card Block 11 already renders digest news; `/chat` reads only `?q=` (so the old `?symbol=` detail-page handoff was dead).
- `analyze_rebalance` exists, guard-wrapped, dropped from v1 attention per plan.
- `edge_finder.find_edges`, `behavioral_clf`, `bleed_report` all present in `services/mirror/`.
- `portfolio_events` = 0 rows globally (verified via DB).
- Current-state captures (DNA hero, health breakdown, composition, Mirror, attention) from this session's earlier valid-token pass, recorded in `2026-07-05-portfolio-dna-browser-test.md`.
