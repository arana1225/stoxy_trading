# Daily Pipeline Cron Sequence (NSE-500, batched)

How to run Stoxy's daily data pipelines for the **NSE-500** universe without
tripping yfinance / Screener / NSE rate limits, and in the correct dependency
order. This is the operational runbook for the beta launch.

> All commands go through `scripts/run_pipeline.sh`, which `cd`s to the repo,
> loads `.env`, and runs the module with the project venv. Times below are **IST**
> (set the server `TZ` or the crontab `CRON_TZ` accordingly).

---

## The three pipelines (run in this order)

| # | Pipeline | What it produces | Rate-limited? | Batched how |
|---|----------|------------------|---------------|-------------|
| 1 | `daily_eod_pipeline --phase fetch` | OHLCV + fundamentals + macro/sector raw pulls | **Yes** (external APIs) | `--chunk K/M` across staggered cron slots |
| 2 | `daily_eod_pipeline --phase build` | feature parquets + predictions | No (local compute) | **Full universe, once** (cross-sectional features need every symbol) |
| 3 | `signal_ingestion_pipeline` | `signal_scores` (Chat-v2 retrieval) | No (reads parquets) | Full, once — **after** build |
| — | `daily_ingestion_pipeline` | news/filings/fundamentals FTS5 citation store | Yes | fundamentals `--chunk K/M`; news self-batches by rotation |

**Why fetch is chunked but build is not:** the fetch steps make one external call
per symbol (the rate-limit pressure). The build steps are local and compute
**cross-sectional** features — sector ranks, breadth, dispersion, universe
percentiles — which require the *whole* universe in one pass. Chunking the build
would compute ranks against a partial universe (wrong). So: **chunk the fetch,
build on the full universe.**

**Dependency order:** fetch (all chunks) → build → signals. The citation-store
ingestion (#4) is independent and can run on its own track.

---

## Chunking model

`--chunk K/M` selects chunk `K` of `M` as a deterministic contiguous slice of the
sorted universe (`core.config.get_universe`). It sets `STOXY_UNIVERSE_CHUNK` for
the run, which every fetch module's `get_universe()` honours — no per-module flags
needed. Chunks are disjoint and cover the whole universe across `K = 1..M`.

- **More chunks = smaller batches = gentler on rate limits, longer wall-clock.**
  Start with `M=5` (~100 symbols/chunk for NSE-500); raise to `M=10` if you still
  see 429s/timeouts.
- A malformed spec (e.g. `9/5`) fails loud so a bad cron line is visible.

---

## Recommended crontab (IST, M=5)

```cron
CRON_TZ=Asia/Kolkata
# Repo wrapper handles cd + .env + venv. Logs go under stocks/outputs/logs/cron/.
# --- 1. EOD FETCH, 5 staggered chunks (market closes 15:30; EOD ready ~18:00) ---
0  18 * * 1-5  /path/to/repo/scripts/run_pipeline.sh -m pipelines.daily_eod_pipeline --phase fetch --chunk 1/5 >> /path/to/repo/stocks/outputs/logs/cron/eod_fetch.log 2>&1
45 18 * * 1-5  /path/to/repo/scripts/run_pipeline.sh -m pipelines.daily_eod_pipeline --phase fetch --chunk 2/5 >> /path/to/repo/stocks/outputs/logs/cron/eod_fetch.log 2>&1
30 19 * * 1-5  /path/to/repo/scripts/run_pipeline.sh -m pipelines.daily_eod_pipeline --phase fetch --chunk 3/5 >> /path/to/repo/stocks/outputs/logs/cron/eod_fetch.log 2>&1
15 20 * * 1-5  /path/to/repo/scripts/run_pipeline.sh -m pipelines.daily_eod_pipeline --phase fetch --chunk 4/5 >> /path/to/repo/stocks/outputs/logs/cron/eod_fetch.log 2>&1
0  21 * * 1-5  /path/to/repo/scripts/run_pipeline.sh -m pipelines.daily_eod_pipeline --phase fetch --chunk 5/5 >> /path/to/repo/stocks/outputs/logs/cron/eod_fetch.log 2>&1

# --- 2. EOD BUILD (full universe) — after all fetch chunks land ---
45 21 * * 1-5  /path/to/repo/scripts/run_pipeline.sh -m pipelines.daily_eod_pipeline --phase build >> /path/to/repo/stocks/outputs/logs/cron/eod_build.log 2>&1

# --- 3. SIGNALS (full) — after build ---
30 22 * * 1-5  /path/to/repo/scripts/run_pipeline.sh -m pipelines.signal_ingestion_pipeline >> /path/to/repo/stocks/outputs/logs/cron/signals.log 2>&1

# --- 4. CITATION STORE ingestion — independent; fundamentals chunked, news self-batches ---
0  22 * * 1-5  /path/to/repo/scripts/run_pipeline.sh -m pipelines.daily_ingestion_pipeline --chunk 1/5 >> /path/to/repo/stocks/outputs/logs/cron/ingestion.log 2>&1
0  23 * * 1-5  /path/to/repo/scripts/run_pipeline.sh -m pipelines.daily_ingestion_pipeline --chunk 2/5 >> /path/to/repo/stocks/outputs/logs/cron/ingestion.log 2>&1
0   0 * * 2-6  /path/to/repo/scripts/run_pipeline.sh -m pipelines.daily_ingestion_pipeline --chunk 3/5 >> /path/to/repo/stocks/outputs/logs/cron/ingestion.log 2>&1
0   1 * * 2-6  /path/to/repo/scripts/run_pipeline.sh -m pipelines.daily_ingestion_pipeline --chunk 4/5 >> /path/to/repo/stocks/outputs/logs/cron/ingestion.log 2>&1
0   2 * * 2-6  /path/to/repo/scripts/run_pipeline.sh -m pipelines.daily_ingestion_pipeline --chunk 5/5 >> /path/to/repo/stocks/outputs/logs/cron/ingestion.log 2>&1
```

Replace `/path/to/repo` with the absolute repo path. Create the log dir once:
`mkdir -p stocks/outputs/logs/cron`.

> **Spacing:** the gaps between fetch chunks (≈45 min) are deliberate — they let
> any in-chunk backoff/retries settle before the next batch. Tighten only if you
> never see rate limits.

---

## First-time backfill (one-off, heaviest)

The initial NSE-500 backfill (full history + fundamentals for ~450 new symbols) is
far heavier than the daily incremental. Run it **manually, spread over a day or
two**, before enabling the daily cron:

```bash
# One chunk at a time; wait for each to finish before the next.
for k in 1 2 3 4 5 6 7 8 9 10; do
  scripts/run_pipeline.sh -m pipelines.daily_eod_pipeline --phase fetch --chunk $k/10
done
# Then a single full build + signals:
scripts/run_pipeline.sh -m pipelines.daily_eod_pipeline --phase build
scripts/run_pipeline.sh -m pipelines.signal_ingestion_pipeline
```

Use `M=10` (or higher) for the backfill to keep each batch small. Screener.in in
particular throttles aggressively; `polite_get` retries with backoff, but smaller
chunks + wider spacing are the reliable path.

---

## Verifying coverage

After runs, check how much of the universe now has data (the freshness monitor
reports coverage and flags stale/uncovered symbols):

```bash
scripts/run_pipeline.sh -m stocks.data_ingestion.fundamentals_freshness_monitor
# → "[FUND-FRESHNESS] 504 symbols | covered=N (X%) fresh=.. stale=.. missing=.."
```

Coverage climbs toward 100% as the backfill completes. `stale` (data existed and
rotted) is the real alarm; `missing` (not yet covered) is expected during rollout.

---

## Notes

- **`--phase all`** (the default, no args) runs fetch+build on the **full**
  universe in one shot — fine for dev / a single symbol, not for the NSE-500 cron.
- **`--chunk` is ignored by the build phase** (it always uses the full universe);
  passing it there logs a warning.
- **Training is separate** and stays on the focused subset (`training_symbols` /
  `underlyings`) — it is *not* part of this daily sequence (weekly retrain).
- Only **price** is fetched live per request (`get_live_price` → Kite LTP);
  everything else is served from the precomputed EOD layer these pipelines build.
