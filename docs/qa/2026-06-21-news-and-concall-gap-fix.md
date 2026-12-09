# Why Stoxy Lags on News + How to Add Concall Data (2026-06-21)

Both answers are grounded in the **actual current state of the code and DB**, not assumptions. The short version: the news gap is **much smaller and more specific than "we have no news"** — the pipeline runs and is fresh; the problem is one missing step (entity tagging). Concall is a genuine new build, but a contained one.

---

## PART 1 — Why we lag Perplexity on news (the real reason)

### What I expected vs what I found
The earlier rounds said "news store unseeded." **That's no longer true.** The DB right now:
- `news_items`: **165 rows, latest published 2026-06-21 (yesterday)** — the daily poller (`services/news_pipeline/daily_poller.py`) is running, pulling MoneyControl, ET Markets, LiveMint, BusinessLine RSS + NSE/BSE announcements + Finnhub.
- `filings`: 80 rows, ticker-tagged correctly (e.g. `["JUBLFOOD"]`, `["IRCTC"]`).

So the pipeline works and the data is fresh. **We are not missing a news feed.**

### The actual root cause: news isn't tagged to stocks
I checked every news row's `tickers` field:
- **Only 9 of 165 items (5%) are ticker-tagged.** The other 95% have `tickers: []`.
- The 4 most-recent items are all generic/global: "Jamie Dimon warns…", "Super El Niño", "US minimum wage", "Iran/Hezbollah" — none tagged to any NSE stock.

**This is the entire news lag.** When a user asks "why is TCS falling," the retrieval query looks for TCS-tagged news, finds nothing (because the TCS-relevant items weren't tagged), and the chat correctly falls back to price mechanics ("down 10%, sector down 6%"). Perplexity, by contrast, does a live web search per query and pulls TCS-specific articles on demand. So the gap is two compounding issues:

1. **Weak entity extraction.** The poller's tagging step is either not matching company names to tickers, or the RSS feeds it uses are *market-level* feeds (marketsnews.xml, /markets/rss) that carry macro/global stories more than single-stock news. 95% untagged means the extractor is the bottleneck, not the volume.
2. **Pull-vs-poll model.** We poll 4 RSS feeds once daily and store; Perplexity searches the whole web at query time. For a long-tail "why is *this specific stock* moving today" question, on-demand web search structurally beats a daily RSS poll — there will always be a fresh article we didn't poll.

### How to fix it — in priority order

**Fix 1 (cheap, biggest win): make entity tagging actually work.**
The fix is in the poller's tagging step. Three concrete improvements:
- Match against the **NSE-500 company-name → ticker map** (you already have `config/nse500_symbols.json`) with alias handling (e.g. "Infosys"→INFY, "Tata Consultancy"/"TCS"→TCS, "HDFC Bank"→HDFCBANK). Fuzzy + alias, not exact-string.
- Tag on **title + excerpt**, not just title.
- Backfill the existing 165 rows once with the improved tagger.
Target: go from 5% → 40%+ tagged. This alone makes "any news on X" work for the names users actually ask about.

**Fix 2 (medium): add single-stock news feeds, not just market feeds.**
The current RSS list is market-level. Add per-company sources: MoneyControl/ET company-news RSS (they have per-stock feeds), and use **Finnhub's `company-news` endpoint** (you already have `FINNHUB_API_KEY` wired and `fetch_finnhub_general_news` — add `fetch_company_news(symbol)` for the watchlist/portfolio universe). This raises the supply of taggable, stock-specific stories.

**Fix 3 (the real parity move): on-demand web search for "why is X moving."**
The prompt already routes "why is X falling / any news on X" to `web_search` when available (Pro+). The issue is web_search is **gated to Pro+ and may not be reliably wired**. To match Perplexity on this query class, web search needs to fire for the news intent whenever the local store comes up empty — for the entire tiers you want competitive, not just Pro+. This is the single change that closes the D4-type gap, because it makes Stoxy pull fresh per-query like Perplexity does. (Cost control: only trigger it for the news/why-moving intent on a covered symbol, cache the result for the day.)

**Honest framing:** we will likely never *beat* Perplexity at raw web-news breadth — that's their core engine and a search-index arms race we shouldn't fight. The goal is **"good enough that a user never feels Stoxy is blind to news,"** combined with the thing Perplexity can't do (tie that news to *the user's holdings*: "this TCS news matters to you because TCS is 8% of your portfolio"). Fix 1 + Fix 3 get us to "good enough"; the portfolio tie-in is where we actually win.

---

## PART 2 — How to add concall (earnings-call) data

### Current state: we have nothing here
- No `concall` / `transcript` / `earnings_call` table exists (verified).
- This is why D3 ("management guidance vs delivery") got an honest deflection while Screener (332 docs/company incl. concall transcripts + AI summaries) and Perplexity (12-quarter scorecard from web) both answered.

### Why it matters
"Has management delivered on guidance?", "what did they say about margins?", "management commentary" are high-value research questions, and concall transcripts are the source. Screener has made this a headline feature. It's a real capability gap.

### How to build it — staged, contained

**Stage A — ingestion (the data).** Concall transcripts for Indian companies are available from:
- **Screener.in** itself exposes transcript PDFs + AI summaries per company (you already scrape Screener for fundamentals via `fetch_screener_fundamentals.py` — extend the same scraper to grab the concall transcript/PPT links from the Documents/Concalls section).
- **BSE/NSE announcements** — companies file earnings-call transcripts as regulatory attachments (your `daily_poller` already hits NSE/BSE corporate-announcements; concall transcripts come through there as PDFs).
- Store raw PDFs immutably (the Chat-v2 spec already calls for Supabase Storage for raw docs), then extract text.

**Stage B — chunk + embed (the retrieval).** This is exactly what the Chat-v2 `doc_chunks` + pgvector design is *already built for* — `doc_chunks` table exists (92 rows today) with a `doc_type` field. Add `doc_type='concall'` chunks: split each transcript into passages, embed with Gemini `text-embedding-004` (already the chosen embedder), tag with ticker + quarter + date. No new infrastructure — it reuses the doc store that's already scaffolded.

**Stage C — a tool + prompt rule.** Add a `search_concall(symbol, query)` tool to `tool_catalog.py` that does vector search over `doc_chunks` filtered to `doc_type='concall'` and the ticker. Add a prompt rule: for "guidance vs delivery", "management commentary", "what did they say about X" → call `search_concall`, quote with `[src:chunk_id]` citations. The citation + retrieval plumbing already exists; this is wiring, not greenfield.

**Stage D (optional, high-value): a guidance-vs-actual scorecard.** The differentiated version of Perplexity's answer: cross-reference concall *guidance* statements against your *actual* quarterly results (you have the quarterly P&L data). "They guided 26-28% margin; delivered 24.2%" — computed, not just retrieved. This would match or beat Perplexity's scorecard *and* be grounded in your own numbers.

### Effort honesty
- Stage A (scrape transcripts): ~moderate — extends an existing scraper, but PDF text extraction is fiddly and concall formats vary.
- Stage B (chunk+embed): ~low — reuses `doc_chunks`/pgvector that's already designed.
- Stage C (tool+prompt): ~low — same pattern as existing tools.
- Stage D (scorecard): ~moderate — the value-add, do after A-C prove out.

---

## Recommended sequencing (both gaps)

For beta, **news Fix 1 + Fix 3** are higher ROI than concall, because "any news on X" is asked far more often than "guidance vs delivery," and Fix 1 is cheap:

1. **News Fix 1** — repair entity tagging + backfill (cheap, 5%→40%+ tagged, makes existing data useful).
2. **News Fix 3** — fire web_search on news-intent + empty-store, cache daily (closes the Perplexity D4 gap for the query class users actually ask).
3. **News Fix 2** — add per-company feeds (raises taggable supply).
4. **Concall A→B→C** — build the document layer (closes the Screener D3 gap), reusing the pgvector doc store.
5. **Concall D** — guidance-vs-actual scorecard (the move that beats both rivals, grounded in our own quarterlies).

**The reframe for you as co-founder:** the news "lag" isn't a missing pipeline — it's 95% of fresh news going untagged plus a poll-vs-search model. Fix 1 is a few hours and recovers most of it. Concall is a real build but it's *additive on infrastructure you already scaffolded* (doc_chunks/pgvector/citations), not from scratch. Neither is a tax on the behavioral/portfolio core that already wins its lane.

### Verification notes
- News state verified live in `storage/stoxy.db`: 165 news_items (latest 2026-06-21), 9 ticker-tagged (5%), 80 filings (correctly tagged), 92 doc_chunks, 0 concall tables.
- Prompt already contains the web_search routing rule for news intent — confirm it's actually wired and not silently no-op'ing on the deployed build before relying on Fix 3.
