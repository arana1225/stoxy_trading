# NSE-500 Ingestion — Automation Runbook (Claude Cowork / schedulers)

Step-by-step instructions to run Stoxy's daily data ingestion for the **NSE-500**
universe in **batches** (so we never trip yfinance / Screener / NSE rate limits)
and in the **correct dependency order**. Written so an automation agent can run it
deterministically with clear success gates.

> Companion doc: [`daily-pipeline-cron.md`](daily-pipeline-cron.md) (crontab form).
> This doc is the agent/manual form with do's & don'ts.

- **Repo:** `/Users/jigyasaraghav/stoxy-model-training`
- **Wrapper (use for everything):** `scripts/run_pipeline.sh -m <module> <args>`
  — it `cd`s to the repo, loads `.env`, and runs with the project venv.
- **Golden rule:** run a command → **wait for it to finish** → **check the exit
  code**. `0` = success → proceed. Non-zero → inspect the log, retry that one
  step, and **do not advance** to the next stage.

---

## 0. One-time setup

```bash
cd /Users/jigyasaraghav/stoxy-model-training
mkdir -p stocks/outputs/logs/cron
chmod +x scripts/run_pipeline.sh
# sanity check — prints help, runs nothing:
scripts/run_pipeline.sh -m pipelines.daily_eod_pipeline --help
```

---

## 1. The command surface

| Stage | Command | Chunkable? | Notes |
|-------|---------|-----------|-------|
| Fetch | `... -m pipelines.daily_eod_pipeline --phase fetch --chunk K/M` | **Yes** | rate-limited external pulls |
| Build | `... -m pipelines.daily_eod_pipeline --phase build` | **No — full** | local; cross-sectional features need all symbols |
| Signals | `... -m pipelines.signal_ingestion_pipeline` | **No — full** | reads parquets; percentile baseline needs all |
| Citation store | `... -m pipelines.daily_ingestion_pipeline --chunk K/M` | **Yes** (fundamentals) | news poller self-batches |
| Verify | `... -m stocks.data_ingestion.fundamentals_freshness_monitor` | n/a | prints coverage % |

`--chunk K/M` = chunk `K` of `M` as a deterministic contiguous slice of the sorted
universe. Chunks are disjoint and cover the whole universe across `K = 1..M`.
A bad spec (e.g. `9/5`) fails loud.

---

## 2. First-time backfill (heaviest — run ONCE before enabling daily cron)

Populates parquets + signals + citation store for the ~450 currently-uncovered
symbols. Use **M=10** (small batches), strictly **sequential**.

```bash
# STAGE 1 — fetch, 10 chunks. One at a time; each must exit 0 before the next.
for K in $(seq 1 10); do
  scripts/run_pipeline.sh -m pipelines.daily_eod_pipeline --phase fetch --chunk $K/10
done

# STAGE 2 — build once, FULL universe (only after all fetch chunks succeed)
scripts/run_pipeline.sh -m pipelines.daily_eod_pipeline --phase build

# STAGE 3 — signals, FULL (after build)
scripts/run_pipeline.sh -m pipelines.signal_ingestion_pipeline

# STAGE 4 — citation store, chunked fundamentals (independent of 1-3)
for K in $(seq 1 10); do
  scripts/run_pipeline.sh -m pipelines.daily_ingestion_pipeline --chunk $K/10
done
```

- Each backfill fetch chunk (~50 symbols pulling history) can take **5–15 min** —
  set generous timeouts.
- If a chunk hits heavy 429s/timeouts: wait ~30 min and re-run that **same** chunk
  (idempotent), or split finer (`--chunk K/20`).

---

## 3. Daily incremental (the recurring sequence you automate)

Same order; **M=5** is enough (incremental is light). Start only after EOD data is
available (**NSE closes 15:30 IST; data ready ~18:00 IST**).

```bash
# 1) fetch — 5 chunks, sequential
for K in 1 2 3 4 5; do
  scripts/run_pipeline.sh -m pipelines.daily_eod_pipeline --phase fetch --chunk $K/5
done
# 2) build (full) — ONLY after all fetch chunks succeed
scripts/run_pipeline.sh -m pipelines.daily_eod_pipeline --phase build
# 3) signals (full) — after build
scripts/run_pipeline.sh -m pipelines.signal_ingestion_pipeline
# 4) citation store — independent track
for K in 1 2 3 4 5; do
  scripts/run_pipeline.sh -m pipelines.daily_ingestion_pipeline --chunk $K/5
done
```

---

## 4. Verify coverage (after backfill, and after each daily run)

```bash
scripts/run_pipeline.sh -m stocks.data_ingestion.fundamentals_freshness_monitor
```

Read: `[FUND-FRESHNESS] 504 symbols | covered=N (X%) fresh=.. stale=.. missing=..`

- **`covered` should climb toward 504 / 100%** as the backfill completes.
- **`stale`** = data existed and rotted → the real alarm; investigate the symbol.
- **`missing`** = not yet fetched → expected mid-backfill; tells you which slices
  to re-run.

---

## 5. Automation spec (hand this to the Cowork agent)

```
TASK: Run Stoxy daily ingestion in dependency order with success gates.
CWD:  /Users/jigyasaraghav/stoxy-model-training
RUN(cmd): execute; SUCCESS = exit code 0.
ON_FAIL(step): retry the SAME step up to 2x (steps are idempotent). If still
  failing, STOP and report the tail of the matching log under
  stocks/outputs/logs/cron/.

SEQUENCE (never advance a stage until all its commands succeed):
  STAGE 1 (fetch):   for K in 1..5: RUN run_pipeline.sh -m pipelines.daily_eod_pipeline --phase fetch --chunk K/5
  STAGE 2 (build):   RUN run_pipeline.sh -m pipelines.daily_eod_pipeline --phase build      # requires STAGE 1 done
  STAGE 3 (signals): RUN run_pipeline.sh -m pipelines.signal_ingestion_pipeline             # requires STAGE 2 done
  STAGE 4 (citation, independent): for K in 1..5: RUN run_pipeline.sh -m pipelines.daily_ingestion_pipeline --chunk K/5
  VERIFY: RUN run_pipeline.sh -m stocks.data_ingestion.fundamentals_freshness_monitor
          PARSE "covered=N (X%)"; report X% and any 'stale' symbols.

TIMEOUTS: >=20 min/fetch chunk on first backfill, >=10 min daily; >=15 min for build.
TUNING:   on heavy rate-limit errors in a fetch chunk, increase M (K/10) and re-run that slice.
```

---

## ✅ DO

- **DO** run everything through `scripts/run_pipeline.sh` (it loads `.env` + venv).
- **DO** keep the order **fetch → build → signals**. Build reads what fetch wrote;
  signals read what build wrote.
- **DO** wait for each command's **exit 0** before starting the next stage.
- **DO** re-run a failed chunk — every step is **idempotent** (that's your
  retry/resume mechanism).
- **DO** start fetch only **after ~18:00 IST** (EOD data must exist).
- **DO** use **more, smaller chunks** (raise `M`) if you see 429s/timeouts —
  smaller batches + wider spacing is the reliable fix.
- **DO** check the freshness monitor after runs to confirm coverage climbed and
  nothing is `stale`.
- **DO** redirect output to per-stage logs under `stocks/outputs/logs/cron/`.

## ❌ DON'T

- **DON'T** pass `--chunk` to the **build** phase or to **signals**. They need the
  **full** universe (cross-sectional ranks, breadth, dispersion, percentiles); a
  chunk would compute them against a partial universe = **wrong data**. (The build
  phase ignores `--chunk` defensively, but never make it a habit.)
- **DON'T** run **build before all fetch chunks finish** — you'd build features on
  partial/stale data.
- **DON'T** run **signals before build** — `signal_scores` would be derived from
  stale parquets.
- **DON'T** advance a stage when a command exited non-zero — fix/retry first.
- **DON'T** hammer a rate-limited chunk in a tight loop — back off (~30 min) or
  split finer. Re-hitting Screener/NSE while throttled extends the block.
- **DON'T** shrink the spacing between fetch chunks just to finish faster — the
  gaps let in-chunk backoff/retries settle.
- **DON'T** confuse this with **training** — model training stays on the focused
  subset and is **not** part of this daily sequence (separate weekly retrain).
- **DON'T** edit or print `.env`; the wrapper loads it for you.
- **DON'T** expect live freshness for everything — only **price** is realtime
  (`get_live_price` → Kite LTP); the rest is served from the EOD layer these
  pipelines build.

---

## Failure handling / resume

- A non-zero exit names the failed module in the log. Re-run the **same** command
  (idempotent). Fetch chunks resume cleanly; build/signals recompute safely.
- If only some fetch chunks landed, the freshness monitor's `missing` list tells
  you which slices to re-run before the build.
- Critical fetch failure (OHLCV) stops the fetch run with exit 1 — fix the source
  (network / token) and re-run that chunk. Enrichment fetches are non-critical and
  won't fail the run.
