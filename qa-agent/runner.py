"""Stoxy QA agent — CLI entry for the five execution modes.

Thin argparse wrapper around `pytest`. Business logic stays in `triage.py`,
the test code itself, and the fixtures in `tests/conftest.py`. This module
only translates execution modes into pytest argv lists and shells out.

Modes (architecture.md §2)
--------------------------
- qa invariants            — invariant suite only             (< 45s)
- qa pre-commit            — invariants + unit + money fast   (< 90s)
- qa pr-check              — + integration + contract + broker +
                             llm_safety + dashboard smoke     (< 10min)
- qa nightly               — full suite + E2E + pipeline +
                             deep hypothesis (10k examples)   (< 60min)
- qa on-demand <surface>   — single surface or test path

Per Decision D-7: no CI. All modes run locally.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
VENV_PYTEST = REPO_ROOT / "venv311" / "bin" / "pytest"


def _pytest_argv(extra: list[str]) -> list[str]:
    """Return [pytest, *extra]. Prefer the project venv binary if present."""
    if VENV_PYTEST.exists():
        return [str(VENV_PYTEST), *extra]
    return [sys.executable, "-m", "pytest", *extra]


def _run(extra: list[str]) -> int:
    """Shell out to pytest with the supplied extra argv. Return its exit code."""
    cmd = _pytest_argv(extra)
    print("[qa] $", " ".join(cmd), flush=True)
    return subprocess.call(cmd, cwd=str(REPO_ROOT))


# ---------------------------------------------------------------------------
# Mode handlers — each returns the pytest extra-argv list (no business logic).
# ---------------------------------------------------------------------------

def _argv_invariants() -> list[str]:
    return ["tests/invariants/", "-m", "invariant", "--tb=short", "-q"]


def _argv_pre_commit() -> list[str]:
    return [
        "tests/invariants/",
        "tests/unit/",
        "tests/money/",
        "-m", "not nightly and not live and not slow",
        "--tb=short",
        "-q",
    ]


def _argv_pr_check() -> list[str]:
    return [
        "tests/",
        "-m", "not nightly and not live",
        "--ignore=tests/pipeline",  # pipeline smoke runs in nightly only
        "--tb=short",
        "-q",
    ]


def _argv_nightly() -> list[str]:
    return [
        "tests/",
        "-m", "not live",
        "--tb=short",
    ]


def _argv_on_demand(surface_or_path: str) -> list[str]:
    """A surface alias (e.g. 'auth', 'broker') or a literal pytest node id."""
    surface_dirs = {
        "invariants": "tests/invariants/",
        "unit": "tests/unit/",
        "money": "tests/money/",
        "integration": "tests/integration/",
        "contract": "tests/contract/",
        "broker": "tests/broker/",
        "llm_safety": "tests/llm_safety/",
        "pipeline": "tests/pipeline/",
    }
    target = surface_dirs.get(surface_or_path, surface_or_path)
    return [target, "--tb=short", "-q"]


# ---------------------------------------------------------------------------
# Argparse entry-point
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="qa", description="Stoxy QA runner")
    sub = parser.add_subparsers(dest="mode", required=True)

    sub.add_parser("invariants", help="invariant suite only (< 45s)")
    sub.add_parser("pre-commit", help="invariants + unit + money fast (< 90s)")
    sub.add_parser("pr-check", help="full functional suite, no nightly/live (< 10min)")
    sub.add_parser("nightly", help="full suite + E2E + deep hypothesis (< 60min)")

    on_demand = sub.add_parser("on-demand", help="single surface or pytest node id")
    on_demand.add_argument("surface", help="surface name or pytest node id")

    args = parser.parse_args(argv)

    if args.mode == "invariants":
        return _run(_argv_invariants())
    if args.mode == "pre-commit":
        return _run(_argv_pre_commit())
    if args.mode == "pr-check":
        return _run(_argv_pr_check())
    if args.mode == "nightly":
        return _run(_argv_nightly())
    if args.mode == "on-demand":
        return _run(_argv_on_demand(args.surface))

    parser.error(f"unknown mode: {args.mode}")
    return 2  # unreachable; parser.error sys.exits


if __name__ == "__main__":
    sys.exit(main())
