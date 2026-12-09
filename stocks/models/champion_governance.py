import json
import logging
from pathlib import Path

from services.learning.model_registry import load_registry

logger = logging.getLogger("stoxy.champion_governance")


def _latest_report_path() -> Path:
    logs_dir = Path("stocks/outputs/logs")
    return logs_dir / "xgb_promotion_report_latest.json"


def load_latest_promotion_report():
    report_path = _latest_report_path()
    if not report_path.exists():
        return None
    with open(report_path) as f:
        return json.load(f)


def summarize_registry_state():
    registry = load_registry()
    specialized_entries = {
        key: value for key, value in registry.items()
        if "_xgb_t+" in key and isinstance(value, dict)
    }
    ready = sum(1 for value in specialized_entries.values()
                if value.get("status") == "ready")
    candidate = sum(1 for value in specialized_entries.values()
                    if value.get("status") == "candidate")
    return {
        "total_specialized_entries": len(specialized_entries),
        "ready": ready,
        "candidate": candidate,
    }


def run_champion_governance():
    logger.info("===== CHAMPION GOVERNANCE COMPATIBILITY START =====")
    logger.info(
        "Promotion is trainer-driven. This module is now read-only and only reports the latest promotion summary."
    )

    report = load_latest_promotion_report()
    if report is not None:
        summary = report.get("summary", {})
        logger.info(
            "Latest promotion report | promoted=%s rejected=%s skipped=%s failed=%s",
            summary.get("promoted", 0),
            summary.get("rejected", 0),
            summary.get("skipped", 0),
            summary.get("failed", 0),
        )
    else:
        logger.info("No latest promotion report found.")

    registry_summary = summarize_registry_state()
    logger.info(
        "Registry state | total=%s ready=%s candidate=%s",
        registry_summary["total_specialized_entries"],
        registry_summary["ready"],
        registry_summary["candidate"],
    )
    logger.info("===== CHAMPION GOVERNANCE COMPATIBILITY END =====")


if __name__ == "__main__":
    run_champion_governance()
