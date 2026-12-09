from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


DEFAULT_WEEKLY_TRAINING_DAY = "FRI"


@dataclass(frozen=True)
class DomainStatus:
    domain: str
    path: str
    file_count: int
    latest_mtime: datetime | None
    latest_age_days: float | None


def _domain_path(cfg: dict, domain: str) -> str:
    output_dir = cfg["output_dir"]
    mapping = {
        "fundamentals": os.path.join(output_dir, "fundamentals"),
        "corporate_actions": os.path.join(output_dir, "corporate_actions"),
        "insider_transactions": os.path.join(output_dir, "insider_transactions"),
        "news_sentiment": os.path.join(output_dir, "news_sentiment"),
        "ohlcv_raw": os.path.join(output_dir, "ohlcv_raw"),
    }
    if domain not in mapping:
        raise KeyError(f"Unknown refresh-policy domain: {domain}")
    return mapping[domain]


def _domain_files(domain_path: str) -> list[Path]:
    path = Path(domain_path)
    if not path.exists():
        return []
    return [candidate for candidate in path.rglob("*.parquet") if candidate.is_file()]


def get_domain_status(cfg: dict, domain: str, now: datetime | None = None) -> DomainStatus:
    now = now or datetime.now(timezone.utc)
    domain_path = _domain_path(cfg, domain)
    files = _domain_files(domain_path)
    if not files:
        return DomainStatus(
            domain=domain,
            path=domain_path,
            file_count=0,
            latest_mtime=None,
            latest_age_days=None,
        )

    latest_mtime_epoch = max(candidate.stat().st_mtime for candidate in files)
    latest_mtime = datetime.fromtimestamp(latest_mtime_epoch, tz=timezone.utc)
    latest_age_days = max((now - latest_mtime).total_seconds(), 0.0) / 86400.0
    return DomainStatus(
        domain=domain,
        path=domain_path,
        file_count=len(files),
        latest_mtime=latest_mtime,
        latest_age_days=latest_age_days,
    )


def _policy_for_domain(cfg: dict, domain: str) -> dict:
    refresh_policy = cfg.get("refresh_policy", {}) or {}
    domains = refresh_policy.get("domains", {}) or {}
    default_policy = {
        "cadence": "daily",
        "max_age_days": 1,
        "force_refresh_on_training_day": False,
    }
    if domain == "fundamentals":
        default_policy.update(
            {
                "cadence": "weekly",
                "max_age_days": 7,
                "force_refresh_on_training_day": True,
            }
        )
    return {**default_policy, **(domains.get(domain, {}) or {})}


def should_refresh_domain(cfg: dict, domain: str, now: datetime | None = None) -> tuple[bool, str, DomainStatus]:
    now = now or datetime.now(timezone.utc)
    policy = _policy_for_domain(cfg, domain)
    status = get_domain_status(cfg, domain, now=now)
    cadence = str(policy.get("cadence", "daily")).lower()
    max_age_days = float(policy.get("max_age_days", 1))
    weekly_training_day = str(
        (cfg.get("refresh_policy", {}) or {}).get(
            "weekly_training_day", DEFAULT_WEEKLY_TRAINING_DAY)
    ).upper()
    is_training_day = now.strftime(
        "%a").upper().startswith(weekly_training_day[:3])

    if status.file_count == 0:
        return True, "no cached files found", status

    if cadence == "daily":
        return True, "daily cadence", status

    latest_age_days = status.latest_age_days if status.latest_age_days is not None else float(
        "inf")
    if latest_age_days >= max_age_days:
        return True, f"stale cache ({latest_age_days:.2f}d >= {max_age_days:.2f}d)", status

    if policy.get("force_refresh_on_training_day", False) and is_training_day:
        return True, f"weekly training-day refresh ({weekly_training_day})", status

    return False, f"fresh cache ({latest_age_days:.2f}d < {max_age_days:.2f}d)", status


def build_weekly_readiness_report(cfg: dict, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    refresh_policy = cfg.get("refresh_policy", {}) or {}
    domains_cfg = refresh_policy.get("domains", {}) or {}
    report = {
        "generated_at": now.isoformat(),
        "weekly_training_day": str(refresh_policy.get("weekly_training_day", DEFAULT_WEEKLY_TRAINING_DAY)).upper(),
        "domains": {},
    }
    for domain in ["fundamentals", "corporate_actions", "insider_transactions", "news_sentiment", "ohlcv_raw"]:
        status = get_domain_status(cfg, domain, now=now)
        policy = _policy_for_domain(cfg, domain)
        max_age_days = float(policy.get("max_age_days", 1))
        ready = status.file_count > 0 and status.latest_age_days is not None and status.latest_age_days <= max_age_days
        report["domains"][domain] = {
            "cadence": str(policy.get("cadence", "daily")).lower(),
            "max_age_days": max_age_days,
            "path": status.path,
            "file_count": status.file_count,
            "latest_age_days": status.latest_age_days,
            "latest_mtime": status.latest_mtime.isoformat() if status.latest_mtime else None,
            "ready_for_weekend_training": ready,
            "configured": domain in domains_cfg,
        }
    return report
