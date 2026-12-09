# Stoxy × Zerodha — Implementation Playbook

The full build spec for the Stoxy decision-support platform, split into session-sized files.
The monolithic source is archived at `/Users/jigyasaraghav/.claude/plans/role-you-are-sequential-stallman.md`
— **do not edit that; this directory is now canonical.**

---

## Files

| File | What's in it | Mutates? |
|---|---|---|
| [`PROGRESS.md`](PROGRESS.md) | Phase status table, Resume-From pointer, blockers, per-phase handoff log | **Yes — every phase** |
| [`00-strategy.md`](00-strategy.md) | Why we build this: strategic wedge, pain inventory, roadmap, compliance, metrics | No (read once) |
| [`00-reference.md`](00-reference.md) | **Single source of truth for interfaces** — architecture, DB schema, API contract, tool catalog, frontend arch, infra | Rarely (only on deliberate contract change) |
| [`wave-0-foundations.md`](wave-0-foundations.md) | P0.1–P0.4 — auth, storage, broker interface, LLM tooling | Checkboxes + handoff only |
| [`wave-1-mvp.md`](wave-1-mvp.md) | P1.1–P1.13 — connect, import, Mirror, Chat, Coach, Journal, Health, hardening | Checkboxes + handoff only |
| [`wave-1.5-fastfollow.md`](wave-1.5-fastfollow.md) | P1.5.1–P1.5.2 — sell-side coach, learned behavioral classifier | Checkboxes + handoff only |
| [`wave-2-guardian.md`](wave-2-guardian.md) | P2.1–P2.6 — Guardian, tax engine, LTCG, brief, calendar, XIRR | Checkboxes + handoff only |
| [`wave-3-moonshots.md`](wave-3-moonshots.md) | P3.1–P3.6 — scenario sim, rebalancing copilot, SIP review, drift, family view, Upstox | Checkboxes + handoff only |

---

## Session Protocol — follow this every session

1. **Read [`PROGRESS.md`](PROGRESS.md)** — find the `Resume From` pointer and the `Blockers` list.
2. **Pick the phase.** The lowest-numbered phase whose status is ⬜ and whose dependencies are all ✅,
   unless `Resume From` says otherwise.
3. **Open that phase's wave file** and read the phase block in full, plus **every `00-reference.md`
   section it cites** (e.g. `§2.6`, `§2.7`). If a phase and `00-reference.md` disagree, **`00-reference.md` wins** — fix the phase.
4. **Read the `Handoff` notes** of any phase this one depends on (in the same or earlier wave file) —
   that's where contract drift and gotchas from completed work are recorded.
5. **Implement.** Honor `CLAUDE.md` coding rules: module-mode imports, additive migrations,
   preserve the 6 promotion gates and leakage guards, never commit generated artifacts.
6. **Verify** — run the phase's `Verification` block. Confirm every `Exit criteria` line.
7. **Update state — three edits, always together:**
   - Check the `- [x]` task boxes in the wave file.
   - Fill in the phase's **`Handoff`** block (what landed, files touched, anything the next phase
     must know that wasn't in the original spec).
   - In `PROGRESS.md`: flip the phase status to ✅, advance `Resume From`, update `Blockers`.
8. **Update [`docs/session_state.md`](../session_state.md)** per the repo compaction protocol.
9. **Stop.** Do not start the next phase in the same session unless explicitly asked.

**Status legend:** ⬜ not started · 🟦 in progress · ✅ done · ⛔ blocked

---

## Frontend rule (applies to every phase with `Frontend tasks:`)

**Before planning or editing any frontend code, invoke the `ui-ux-pro-max` skill.** This is mandated by
`~/.claude/CLAUDE.md` and the project `CLAUDE.md`. Use it as the default design quality checklist —
layouts, typography, colors, interaction states, accessibility, responsive behavior, component patterns.
Re-consult it whenever you start a new component or page.

This applies to: P0.1 (auth screens), P1.1, P1.2, P1.7, P1.8, P1.10, P1.11, P1.12, P1.13, P1.5.1, P2.x
frontend pieces, P3.x frontend pieces.

---

## Build order (dependency-driven)

Phases are pre-sorted into waves; within a wave, follow dependency order (see `Depends on` in `PROGRESS.md`).

- **Wave 0 — Foundations** (~4.5 wk): must land before any broker data. P0.4 can run parallel to P0.2/P0.3.
- **Wave 1 — MVP** (~14.5 wk): data spine (P1.1→P1.2→P1.3), then the Mirror track and Assistant
  track run largely in parallel; P1.13 hardening gates the beta.
- **Wave 1.5 / 2 / 3**: contracts are **provisional** past Wave 1 — re-confirm against the codebase at wave entry.

**Frontend strategy:** P0.1 is full-stack (auth is a handshake). P0.2/P0.3/P0.4 are backend-only.
For Wave 1, build all backend tasks of a wave first, then do one focused frontend pass against the
now-live endpoints — `00-reference.md §2.7/§2.8` is the frozen contract the frontend builds to.
