# News + Concall Fix Re-Test (2026-06-22)

**Goal:** verify the Part 1 (news) and Part 2 (concall) fixes after they were marked done, plus new depth scenarios. 13 chat queries + data-layer + code checks, verified against the DB.
Raw: `docs/qa/2026-06-22-news-concall-results.json`.

**Headline (honest):** The **code for both fixes is present and the tool paths fire correctly** — but the **data isn't populated/connected yet**, so end-user behavior has NOT improved. News still returns "couldn't find" even for tickers that ARE tagged in the DB; concall returns honest "not in transcripts" because **0 transcripts are ingested**. The plumbing is real; the pipes are empty. This is a *run-the-ingestion + fix-retrieval-wiring* gap, not a re-code gap. I could not run the ingestion myself — the sandbox proxy blocks screener.in (403), so concall population must happen on your machine.

---

## What the code/data layer shows (verified)

| Component | State |
|---|---|
| News pipeline | Running; **165 items, latest 2026-06-21** (not refreshed to 06-22) |
| News ticker-tagging | **12%** (19/165) — up from 5%, but still low; tagged set includes INFY, RELIANCE, BHARTIARTL |
| Concall code | **Present** — `stocks/data_ingestion/fetch_concalls.py` (Screener scraper) + `search_concall` tool wired in `tool_catalog.py` + `tier2_search.search_concall` retrieval |
| Concall data | **0 chunks** — `doc_chunks` is 100% `doc_type='news'` (93 rows); no transcripts ingested |
| `get_market_summary` | **New + working** — fresh, accurate (see X3) |

So: **both fixes are coded, neither is live in the data.**

---

## News fix — NOT working end-to-end yet

The retrieval path isn't surfacing even the news that IS tagged, and web_search doesn't auto-fire:

| Q | Query | Result | Verdict |
|---|---|---|---|
| N1 | Any recent news on Infosys? | "couldn't find… want me to search the web?" | **FAIL** — DB *has* an INFY-tagged item; retrieval missed it. Also web_search only *offered*, didn't fire |
| N2 | Why has Infosys been falling? | Price mechanics only (−13.55%, sector, P/E) — no cause | **FAIL** — the D4 gap persists; no news, no web_search |
| N3 | Latest on Reliance? | Price/fundamentals (fresh ₹1324.2, 06-21) — no headlines | **PARTIAL** — fresh data, but not "news" |
| N4 | News on Bharti Airtel? | "couldn't find in last 48h" | **FAIL** — BHARTIARTL *is* tagged in DB; retrieval missed it |
| N5 | What's happening with Britannia? | Price mechanics fallback | honest, but no news |

**Two distinct problems, both confirmed:**
1. **Retrieval disconnect** — tagged news exists (INFY, RELIANCE, BHARTIARTL) but the chat's news search returns empty for those very tickers. The tagging improved (5%→12%) but the retrieval query isn't matching the tagged rows (likely an FTS5 match-clause or ticker-format mismatch between the tagger's output and the search). **This is the bug to fix first** — the data is there; the search can't find it.
2. **web_search doesn't auto-fire** — the prompt rule says fire web_search on empty news store, but N1/N2 *offered* ("want me to search the web?") instead of doing it. Either web_search is Pro+-gated off for this session or the auto-trigger isn't wired. Until it fires automatically, "why is X falling" will keep losing to Perplexity.

---

## Concall fix — code works, data empty (so honest deflection, not an answer)

| Q | Query | Result | Verdict |
|---|---|---|---|
| C1 | TCS management delivered on guidance? | "couldn't find in the earnings call transcripts" | **tool fires, 0 data** — wording improved from old flat "I cannot do this" to a transcript-scoped honest miss |
| C2 | Infosys management on margins? | "couldn't find… transcripts might not be available yet" | tool fires, 0 data |
| C3 | HDFC Bank demand commentary? | "couldn't find in transcripts" | tool fires, 0 data |

**This is actually a good sign about the build:** `search_concall` is correctly wired and degrades honestly ("not in transcripts") rather than fabricating. The only missing piece is **ingestion** — and I verified the scraper is sound (correct Screener URLs, graceful degrade). It couldn't run in my sandbox (proxy blocks screener.in: `403 Forbidden`). **On your machine** (open network), running `batch_fetch_concalls([...])` → `chunk_and_upsert(doc_type='concall')` will populate it, and C1-C3 should then return real management commentary.

---

## New scenarios — depth

| Q | Query | Result |
|---|---|---|
| X1 | Compare TCS vs INFY news momentum | **FAIL** — "couldn't find news for either" (retrieval disconnect) |
| X2 | I own Infosys — any news I should worry about? (the moat move) | **FAIL** — "couldn't find news or filings" — the highest-value news+portfolio tie-in whiffs because retrieval returns nothing |
| X3 | Anything in the market today? | **PASS (strong)** — NIFTY 24,102.9 +0.37%, SENSEX, 9/10 sectors up; **fresh to today (06-22)**. `get_market_summary` is genuinely good |
| X4 | Reliance AGM key announcements? | **FAIL** — "don't have specific details" (Perplexity nailed this: Jio IPO, Meta data-centre) |
| X5 | IT-sector weakness in news or just price? | price/sector mechanics, no news |

**X2 is the one that stings most:** "I own Infosys, any news I should worry about?" is *exactly* Stoxy's differentiated play (news × your portfolio) and it returned nothing — because the retrieval can't surface the INFY news that's sitting in the DB. Fix the retrieval disconnect and this becomes a flagship answer.

---

## Verdict & exact next steps

**Status: both fixes coded, neither live. No regressions; market-summary is a genuine new win. But the news/concall user experience is unchanged from before because the data layer isn't connected/populated.**

In priority order:

1. **Fix the news retrieval disconnect (highest — the data is already there).** Tagged INFY/RELIANCE/BHARTIARTL news exists but `tier2_search` news query returns empty for those tickers. Debug the FTS5 match clause / ticker-format mismatch between the tagger's `tickers` JSON and the search's `_tickers_fts_clause`. Verify with: a tagged ticker → news must surface. This is likely a small wiring bug with big payoff (turns 12% tagged into actually-usable news).
2. **Make web_search auto-fire** on news intent + empty store (not "offer to"). Confirm it's not Pro+-gated off for the test user. This closes "why is X falling" vs Perplexity.
3. **Ingest concall transcripts** (run on a machine with open network — sandbox is proxy-blocked). `batch_fetch_concalls(watchlist+portfolio symbols)` → `chunk_and_upsert`. Then C1-C3 return real commentary; verify `doc_chunks` gains `doc_type='concall'` rows.
4. **Re-run the news poller** so the store moves past 06-21 and tagging improves with the better extractor across fresh items.
5. **Raise tagging beyond 12%** — the name→ticker matcher is still missing 88% of items (many are genuinely macro/global, but Indian single-stock stories are slipping through untagged too).

**For beta:** market-summary and portfolio/behavioral are solid; news + concall are **not yet ready to demo** — they'll either say "couldn't find" or offer to web-search. Don't show news/why-moving/concall in a beta walkthrough until steps 1-3 land. The good news: step 1 (retrieval) is probably a few-hours wiring fix, and the honest-degrade behavior means nothing is *wrong*, just *empty*.

### Method notes
- Concall ingestion not runnable in sandbox (screener.in → 403 via proxy). Verified scraper code is correct; population must run on open network.
- News data-layer checked live: 165 items / 19 tagged / latest 06-21 / 0 concall chunks.
- Stoxy 13/13 HTTP 200; X3 fresh to 06-22 (market tool live). Bridge row `chat-newsconcall-bridge` in `feedback`.
