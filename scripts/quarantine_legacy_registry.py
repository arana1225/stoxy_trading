#!/usr/bin/env python3
"""
Phase 0 — Quarantine Legacy Registry
--------------------------------------
Marks all registry entries trained before the leakage-guard era as
"quarantined" so that honest new models no longer compete against
inflated legacy benchmarks.

What this does:
  1. Loads model_registry.json.
  2. For every entry with status != "quarantined":
       - Sets status = "quarantined"
       - Clears accepted_metrics (was based on leaky diagnostics)
       - Clears last_good_version (prevents fallback to a leaky artifact)
       - Adds quarantine_reason and quarantined_at timestamps.
  3. Writes the updated registry atomically.
  4. Prints a summary.

After running this script:
  - _resolve_current_serving_version() returns None for every entry.
  - Inference falls back to NO_TRADE for all (symbol, horizon) pairs.
  - The beats_previous gate passes by default for the first honest model
    trained for each pair (previous_dir_acc is None).

Usage:
  python -m scripts.quarantine_legacy_registry
  python -m scripts.quarantine_legacy_registry --dry-run
"""

import argparse
import datetime as dt
import json
import os
import sys


REGISTRY_FILE = os.getenv("MODEL_REGISTRY_FILE", "model_registry.json")
QUARANTINE_REASON = (
    "pre_leakage_guard: trained before services/learning/leakage_guard.py "
    "was introduced; metrics are unreliable and cannot serve as honest baselines"
)


def _atomic_write(path: str, data: dict) -> None:
    tmp = f"{path}.tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2, sort_keys=True)
    os.replace(tmp, path)


def quarantine_registry(dry_run: bool = False) -> dict:
    if not os.path.exists(REGISTRY_FILE):
        print(f"[QUARANTINE] Registry not found at {REGISTRY_FILE}. Nothing to do.")
        return {}

    with open(REGISTRY_FILE) as f:
        reg = json.load(f)

    ts = dt.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    stats = {"total": 0, "already_quarantined": 0, "newly_quarantined": 0, "skipped": 0}

    for key, entry in reg.items():
        stats["total"] += 1
        if not isinstance(entry, dict):
            stats["skipped"] += 1
            continue

        current_status = entry.get("status", "unknown")
        if current_status == "quarantined":
            stats["already_quarantined"] += 1
            continue

        if not dry_run:
            entry["status"] = "quarantined"
            entry["accepted_metrics"] = None
            entry["last_good_version"] = None
            entry["quarantine_reason"] = QUARANTINE_REASON
            entry["quarantined_at"] = ts
            # Keep version intact so we know what was latest if we ever want
            # to inspect artifacts for forensics.

        stats["newly_quarantined"] += 1

    if not dry_run:
        _atomic_write(REGISTRY_FILE, reg)
        print(
            f"[QUARANTINE] Done. "
            f"total={stats['total']} "
            f"quarantined={stats['newly_quarantined']} "
            f"already_quarantined={stats['already_quarantined']} "
            f"skipped={stats['skipped']}"
        )
    else:
        print(
            f"[QUARANTINE DRY-RUN] Would quarantine: "
            f"total={stats['total']} "
            f"would_quarantine={stats['newly_quarantined']} "
            f"already_quarantined={stats['already_quarantined']} "
            f"skipped={stats['skipped']}"
        )

    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Quarantine legacy Stoxy model registry entries.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview changes without writing to disk.",
    )
    args = parser.parse_args()

    stats = quarantine_registry(dry_run=args.dry_run)
    if stats.get("newly_quarantined", 0) == 0 and stats.get("total", 0) > 0:
        print("[QUARANTINE] Nothing to quarantine — all entries already quarantined.")


if __name__ == "__main__":
    main()
