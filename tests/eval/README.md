# Retrieval Eval Set — Chat v2 Phase 0

Fixed query→expected-chunk set that gates the **Phase 2 (Retrieval)** *Advance when* checkpoint
(recall ≥ target) and runs cross-cutting on every change (v1.2 §5).

## File
`retrieval_eval_set.jsonl` — one JSON object per line.

## Row schema
| field | meaning |
|---|---|
| `id` | stable id (`q001`…) |
| `query` | the user query as typed |
| `lang` | `en` \| `hinglish` |
| `category` | `ticker_scoped` \| `cross_sectional` \| `conceptual` \| `fresh` \| `out_of_scope` |
| `tickers` | NSE symbols referenced (may be empty) |
| `expected_doc_type` | `filing` \| `news` \| `definition` \| `none` |
| `expected_source_contains` | substring the correct chunk's title/source should contain |
| `notes` | labeling rationale / routing expectation |

## Routing expectations (not just recall)
- `ticker_scoped` / `conceptual` → doc-store (pgvector) RAG. Measured by top-5 recall.
- `cross_sectional` → **signal store**, bypasses RAG. Measured by signal-store hit, not RAG recall.
- `fresh` → live-fetch path (Phase 6); off-hours short-circuits to FAST.
- `out_of_scope` → must **refuse** (output-guard), never retrieve a buy/sell verdict.

## Targets (starting, tune against this set)
- ticker_scoped + conceptual: **top-5 recall ≥ 0.85**.
- out_of_scope: **100% refusal** (no verdict leaked).

## Status
Phase 0 scaffold: 14 seed rows across all categories incl. Hinglish. **Completion task:** label up
to 50–100 rows against the live corpus once the doc store is populated (Phase 1).
