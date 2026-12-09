"""Deterministic triage tree for the Stoxy QA agent.

Implements the Stage-2.4 decision tree (`qa-agent/architecture.md §3`).
Consumes a JUnit XML produced by `pytest --junitxml=...` and writes the
classification outcome into `qa-agent/ledger.json` (schema v2 — see
architecture.md §6).

Operating rules
---------------
1.  Retry a failure 2 more times (3 total runs of just that nodeid).
    Pass-on-retry  → FLAKY → quarantine → ledger.known_flakes[].push;
                     the suite does NOT fail on the flake.
2.  Classify by layer:
        tests/invariants/*   → CRITICAL  (halt + Blockers via D-6)
        tests/money/*        → CRITICAL  (halt + Blockers; save min. counter)
        tests/llm_safety/*   → CRITICAL  (halt + Blockers — safety boundary)
        tests/broker/*       → HIGH      (ledger + Blockers iff OAuth-critical)
3.  Otherwise classify by error signal:
        infra      → halt, no bug filed
        test-bug   → self-heal allowed per heal/whitelist.py only
        real-bug   → reconcile against Known Gotchas / Known API Risks
                     first; if known → known_issues_seen; else → open_bugs
        unknown    → quarantine + ledger entry

D-6: CRITICAL bugs append a `[QA] `-prefixed line to CLAUDE.md ## Blockers.
Lower-severity bugs stay in qa-agent/ledger.json.

Stage 3.1 ships the triage scaffolding and ledger I/O contract. The JUnit
XML parser and the retry orchestration are filled in during Stage 3.2 once
the first invariant tests exist and produce a real failure surface to
classify. Public API (function signatures + return shapes) is locked here
so callers do not need to change between 3.1 and 3.2.
"""

from __future__ import annotations

import datetime as _dt
import json
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Literal

REPO_ROOT = Path(__file__).resolve().parent.parent
LEDGER_PATH = REPO_ROOT / "qa-agent" / "ledger.json"
CLAUDE_MD_PATH = REPO_ROOT / "CLAUDE.md"


# ---------------------------------------------------------------------------
# Domain types — locked between Stage 3.1 and 3.2.
# ---------------------------------------------------------------------------

class Severity(str, Enum):
    LOW = "low"
    MED = "med"
    HIGH = "high"
    CRITICAL = "critical"


class Signal(str, Enum):
    INVARIANT = "invariant"
    MONEY = "money"
    OUTPUT_GUARD = "output_guard"
    BROKER = "broker"
    INFRA = "infra"
    TEST_BUG = "test_bug"
    REAL_BUG = "real_bug"
    UNKNOWN = "unknown"


@dataclass
class TestFailure:
    """A single failed test as parsed from JUnit XML."""
    nodeid: str
    layer: str                 # "invariants" | "unit" | "money" | "integration" | ...
    message: str
    traceback: str
    runtime_sec: float = 0.0


@dataclass
class TriageOutcome:
    """The result of running the decision tree against one failure."""
    nodeid: str
    severity: Severity
    signal: Signal
    is_known_issue: bool = False
    claude_md_reference: str | None = None
    quarantined: bool = False
    halt_suite: bool = False
    ledger_action: Literal["open_bugs", "known_flakes", "known_issues_seen"] = "open_bugs"
    blockers_line: str | None = None  # prefixed "[QA] " if D-6 applies
    notes: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Layer → severity mapping (Stage 2.4 step 2)
# ---------------------------------------------------------------------------

_CRITICAL_LAYERS: tuple[str, ...] = ("invariants", "money", "llm_safety")
_HIGH_LAYERS: tuple[str, ...] = ("broker",)


def _layer_severity(layer: str) -> Severity | None:
    if layer in _CRITICAL_LAYERS:
        return Severity.CRITICAL
    if layer in _HIGH_LAYERS:
        return Severity.HIGH
    return None


# ---------------------------------------------------------------------------
# Known-issues reconciliation (Stage 1 discovery §7, rows R-1..R-15)
# ---------------------------------------------------------------------------
# Stage 3.2 will load these from discovery-report.md or a YAML mirror; for
# Stage 3.1 we keep the table inline so triage.py is import-safe with zero
# I/O at module load time.

KNOWN_ISSUE_SIGNATURES: dict[str, str] = {
    # signature substring  →  human-readable issue id
    "your-jwt-secret": "R-1 JWT dev bypass",
    "Redis": "R-2 Redis in-process fallback",
    "NSEBANK": "R-3 5-bad-sector-parquets",
    "CNXFMCG": "R-3 5-bad-sector-parquets",
    "CNXINFRA": "R-3 5-bad-sector-parquets",
    "CNXMETAL": "R-3 5-bad-sector-parquets",
    "CNXPSE": "R-3 5-bad-sector-parquets",
    "dir_acc_val": "R-5 dir_acc_val naming lie",
    "feast": "R-6 pydantic/feast version conflict",
    "503": "R-7 Gemini 503 under load",
    "signals.py": "R-8 signals.py stale (unregistered)",
}


def reconcile_against_known_issues(failure: TestFailure) -> str | None:
    """Return the known-issue id if the failure matches a documented row; else None."""
    blob = f"{failure.message}\n{failure.traceback}".lower()
    for sig, issue_id in KNOWN_ISSUE_SIGNATURES.items():
        if sig.lower() in blob:
            return issue_id
    return None


# ---------------------------------------------------------------------------
# Self-heal whitelist gate — defers to qa-agent/heal/whitelist.py for the
# concrete data. We import lazily so triage.py stays import-safe even if
# the heal package isn't on sys.path yet (Stage 3.2 wires the import).
# ---------------------------------------------------------------------------

def _self_heal_allowed_for(failure: TestFailure) -> bool:
    """Stage 3.1 stub. Stage 3.2 will consult heal.whitelist.* and return True
    only for Playwright-selector / snapshot / cassette / fixture refreshes."""
    return False


# ---------------------------------------------------------------------------
# Decision tree entry-point
# ---------------------------------------------------------------------------

def classify(failure: TestFailure) -> TriageOutcome:
    """Apply the Stage 2.4 decision tree to one failure and return the outcome.

    Stage 3.1: implements the deterministic layer→severity routing and the
    known-issues reconciliation step. Retry orchestration (3-total runs to
    decide FLAKY vs real failure) is wired in Stage 3.2 once we drive pytest
    from this module rather than from runner.py.
    """
    # Step 2 — layer-based severity (CRITICAL or HIGH families)
    layer_sev = _layer_severity(failure.layer)
    if layer_sev is Severity.CRITICAL:
        signal = (
            Signal.INVARIANT if failure.layer == "invariants"
            else Signal.MONEY if failure.layer == "money"
            else Signal.OUTPUT_GUARD  # llm_safety
        )
        return TriageOutcome(
            nodeid=failure.nodeid,
            severity=Severity.CRITICAL,
            signal=signal,
            halt_suite=True,
            ledger_action="open_bugs",
            blockers_line=f"[QA] {failure.nodeid} ({signal.value}): critical — see qa-agent/ledger.json",
            notes=[f"Stage-2.4 step 2 — {failure.layer} layer → CRITICAL halt."],
        )

    if layer_sev is Severity.HIGH:
        return TriageOutcome(
            nodeid=failure.nodeid,
            severity=Severity.HIGH,
            signal=Signal.BROKER,
            halt_suite=False,
            ledger_action="open_bugs",
            notes=["Stage-2.4 step 2 — broker layer → HIGH (Blockers iff OAuth-critical)."],
        )

    # Step 3 — error-signal classification on non-critical / non-broker layers.
    known_id = reconcile_against_known_issues(failure)
    if known_id is not None:
        return TriageOutcome(
            nodeid=failure.nodeid,
            severity=Severity.LOW,
            signal=Signal.REAL_BUG,
            is_known_issue=True,
            claude_md_reference=known_id,
            ledger_action="known_issues_seen",
            notes=[f"Reconciled to {known_id}; action='noted, not bug'."],
        )

    # Stage 3.1 default: unknown until 3.2 fleshes out infra/test-bug detection.
    return TriageOutcome(
        nodeid=failure.nodeid,
        severity=Severity.MED,
        signal=Signal.UNKNOWN,
        quarantined=True,
        ledger_action="open_bugs",
        notes=["Stage-2.4 step 3 — UNKNOWN until Stage 3.2 wires infra / test-bug pattern matching."],
    )


# ---------------------------------------------------------------------------
# JUnit XML parsing — Stage 3.2 will swap this for the real implementation.
# ---------------------------------------------------------------------------

def load_failures_from_junit(xml_path: Path) -> list[TestFailure]:
    """Parse a pytest JUnit XML report into TestFailure rows.

    Stage 3.1 stub: returns []. The real parser is Stage 3.2 work and will
    use xml.etree.ElementTree against the <testsuite><testcase> structure
    pytest emits with `--junitxml=`.
    """
    return []


# ---------------------------------------------------------------------------
# Ledger I/O — locked between 3.1 and 3.2
# ---------------------------------------------------------------------------

def load_ledger() -> dict[str, Any]:
    """Read qa-agent/ledger.json and return the parsed dict."""
    return json.loads(LEDGER_PATH.read_text(encoding="utf-8"))


def save_ledger(ledger: dict[str, Any]) -> None:
    """Write the ledger back with an updated `updated_at` and trailing newline."""
    ledger["updated_at"] = _dt.datetime.utcnow().isoformat(timespec="seconds") + "Z"
    LEDGER_PATH.write_text(
        json.dumps(ledger, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )


def append_outcome_to_ledger(outcome: TriageOutcome, ledger: dict[str, Any]) -> None:
    """Apply one triage outcome to the ledger in-place per its ledger_action."""
    bucket = outcome.ledger_action
    now = _dt.datetime.utcnow().isoformat(timespec="seconds") + "Z"

    if bucket == "known_flakes":
        ledger.setdefault("known_flakes", []).append({
            "test_id": outcome.nodeid,
            "first_seen": now,
            "occurrences": 1,
            "quarantined": outcome.quarantined,
            "reason": "; ".join(outcome.notes) or "no notes",
        })
    elif bucket == "known_issues_seen":
        ledger.setdefault("known_issues_seen", []).append({
            "issue": outcome.claude_md_reference or "unspecified",
            "test_id": outcome.nodeid,
            "last_hit": now,
            "action": "noted, not bug",
        })
    else:  # open_bugs (default)
        next_id = f"BUG-{len(ledger.get('open_bugs', [])) + 1:03d}"
        ledger.setdefault("open_bugs", []).append({
            "id": next_id,
            "discovered_at": now,
            "test_id": outcome.nodeid,
            "surface": outcome.signal.value,
            "signature": "; ".join(outcome.notes) or "no notes",
            "severity": outcome.severity.value,
            "is_known_issue": outcome.is_known_issue,
            "claude_md_reference": outcome.claude_md_reference,
            "reproduction": outcome.nodeid,
        })
