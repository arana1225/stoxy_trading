"""Self-heal whitelist — declarative data, no logic.

Mirrors `qa-agent/architecture.md §6` (formerly §4 self-heal). The runner
consults these constants before attempting any auto-fix. Anything not listed
here is forbidden. Auto-heal of application source code is NEVER allowed —
the whitelist covers test fixtures, snapshots, selectors, and recorded
cassettes only.

Stage 3.2 wires `qa-agent/runner.py` and `qa-agent/triage.py` against these
constants. This module deliberately exposes only Python constants so it can
be imported anywhere without pulling in pytest / hypothesis.
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# MAY auto-update — agent-driven heal allowed under documented conditions
# ---------------------------------------------------------------------------

#: Playwright selector auto-update — allowed only when role+name uniquely
#: identifies the element (single match in the live DOM, zero ambiguity).
PLAYWRIGHT_SELECTORS_UPDATABLE: bool = True

#: Snapshot files refreshable for purely cosmetic diffs (whitespace,
#: image hash with no pixel diff above threshold).
SNAPSHOT_COSMETIC_REFRESH: bool = True

#: Recorded external-data fixtures (yfinance / Finnhub / NSE / Screener.in)
#: may be refreshed when schema changes but the contract test still passes
#: against the new shape.
EXTERNAL_FIXTURE_DIRS_REFRESHABLE: tuple[str, ...] = (
    "tests/fixtures/external/yfinance",
    "tests/fixtures/external/finnhub",
    "tests/fixtures/external/nse",
    "tests/fixtures/external/screener",
)

#: Recorded LLM cassettes (Anthropic / Gemini) under qa-agent/cassettes/llm/
#: refreshable only when the prompt is byte-identical and the new response
#: still passes the output guard.
LLM_CASSETTE_DIR_REFRESHABLE: str = "qa-agent/cassettes/llm"


# ---------------------------------------------------------------------------
# MUST NOT modify — auto-heal forbidden (human review required)
# ---------------------------------------------------------------------------

#: Application source trees: never auto-heal anything here.
APPLICATION_SOURCE_TREES_FORBIDDEN: tuple[str, ...] = (
    "services/",
    "api/",
    "stocks/",
    "pipelines/",
    "storage/",
    "core/",
    "feature_store/",
    "intraday/",
    "FnO/",
    "dashboard-ui/src/",
)

#: Config files that influence runtime behavior: never auto-heal.
CONFIG_FILES_FORBIDDEN: tuple[str, ...] = (
    "stocks/config/",
    "config/",
    "sector_map.yaml",
)

#: Migrations are versioned forward-only by humans; never auto-heal.
MIGRATIONS_FORBIDDEN: str = "storage/migrations/"

#: Output guard patterns are the safety boundary. Even if a test "needs"
#: relaxation, that requires deliberate human review.
OUTPUT_GUARD_FORBIDDEN: str = "services/llm/output_guard.py"

#: CLAUDE.md is append-only under `## Blockers` with the `[QA]` prefix
#: for CRITICAL bugs (D-6). Nothing else in CLAUDE.md is touched by QA.
CLAUDE_MD_BLOCKERS_APPEND_ONLY: bool = True
CLAUDE_MD_BLOCKERS_PREFIX: str = "[QA]"

#: Documentation that QA never writes to (under any circumstances).
DOCS_FORBIDDEN: tuple[str, ...] = (
    "docs/session_state.md",
    "docs/playbook/PROGRESS.md",
)

#: Generated artefacts and secrets — never auto-heal.
ARTIFACTS_FORBIDDEN_EXT: tuple[str, ...] = (
    ".env",
    "model_registry.json",
    ".db",
    ".parquet",
    ".joblib",
    ".png",
    ".csv",
)

#: Dependency manifests — propose only, never install or pin from heal.
DEPENDENCY_MANIFESTS_FORBIDDEN: tuple[str, ...] = (
    "package.json",
    "pyproject.toml",
    "requirements.txt",
    "requirements-dev.txt",
)


# ---------------------------------------------------------------------------
# Heal-log contract — every self-heal action must append to ledger.fix_history
# ---------------------------------------------------------------------------

#: Required fields for any entry the heal logic writes to
#: qa-agent/ledger.json fix_history[]. The runner enforces these.
HEAL_LOG_REQUIRED_FIELDS: tuple[str, ...] = (
    "ts",
    "actor",          # always "qa-agent.self_heal" for auto-heal
    "test_id",
    "kind",           # selector_update | snapshot_refresh | cassette_refresh | fixture_refresh
    "before",
    "after",
    "reason",
)

HEAL_KINDS_ALLOWED: tuple[str, ...] = (
    "selector_update",
    "snapshot_refresh",
    "cassette_refresh",
    "fixture_refresh",
)
