# Beta-Readiness Final Check (2026-06-25)

Targeted verification of the HIGH + MEDIUM weaknesses from the comprehensive benchmark, focused on the load/concurrency items that only surface under stress. Verified by direct measurement, not inference.

## HIGH items — both FIXED

### #1 Concurrency / head-of-line blocking — FIXED
Fired **5 chat requests simultaneously** (different intents) + a `/strategies` probe in parallel:
- Individual times: 8.5s, 9.4s, 12.8s, 12.8s, 27.8s (sum ≈ 71s)
- **Wall-clock total: 27.8s** — i.e. they ran *concurrently*, not serialized. Fast queries returned while the slow news query was still running.
- Verdict: a slow request no longer freezes the others. The single-worker head-of-line stall from last session is gone. All 5 returned 200, grounded (TCS PE 14.5, Reliance ₹1324.2, portfolio 27 positions).

### #2 `/strategies` hang — FIXED
Returned in **1.15s / 200** (was hanging indefinitely and ignoring client abort last session). Timeout/caching fix confirmed.

## MEDIUM items

### #4 Multi-turn context loss — FIXED
The exact G16 failure is resolved. 3-turn chain held the antecedent:
- "Tell me about Maruti Suzuki" → Maruti data
- "How does **it** compare to its sector?" → Maruti P/E 29.4 vs Consumer-Discretionary median 29.4 (last run: asked "which stock?")
- "Is **it** cheaper than TCS?" → "TCS cheaper, 14.5 vs 29.4" — pronoun carried across all three turns.

### #3 News latency — IMPROVED (not fully)
News-query latency down to **14–18s** (was 25–35s). Still cited. Caveat: a repeated identical query (pass2) wasn't faster than pass1, so the per-(query,day) cache may not be keying on repeats yet — minor, worth a look but not blocking.

## Verdict: READY for a controlled beta

The two HIGH items that actually gate a multi-user beta — concurrency and the `/strategies` hang — are verified fixed by direct measurement. Multi-turn is fixed. Grounding, news+citations, concall, portfolio/behavioral moat, tax, and advice-discipline all continue to hold from the prior comprehensive round.

**Remaining, all fast-follow (non-blocking):**
- News latency 14–18s — fine for beta; finish the per-query cache and add a "searching…" affordance for polish.
- Concall coverage still partial (TCS yes, INFY no) — ingest the top ~50 names during beta.
- Low-priority polish: fake-ticker phrasing consistency, price-freshness vs Perplexity (few days), store-vs-web news hedging.

**Recommendation:** GO for closed/controlled beta now. The blockers are cleared. Watch real-user concurrency and news latency via logs during the beta, and burn down the fast-follow list in parallel. This is a different, materially better product than where the QA cycle started.

### Notes
- Concurrency proven by wall-clock (27.8s) ≪ sum-of-individual (71s).
- All measurements live against the running stack; ground truth cross-checked against parquets (TCS 14.5–14.7, Reliance 1324.2, Maruti 29.4).
