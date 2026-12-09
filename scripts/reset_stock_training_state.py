#!/usr/bin/env python3
from core.config import load_stocks_config
import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

# Add project root to path to allow absolute imports
PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))


def _backup_path(base_dir: Path) -> Path:
    timestamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    backup_dir = base_dir / "training_resets" / timestamp
    backup_dir.mkdir(parents=True, exist_ok=False)
    return backup_dir


def _copy_if_exists(source: Path, destination: Path) -> None:
    if not source.exists():
        return
    if source.is_dir():
        shutil.copytree(source, destination)
    else:
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)


def _remove_contents(path: Path, pattern: str | None = None) -> None:
    if not path.exists():
        return
    targets = path.glob(pattern) if pattern else path.iterdir()
    for target in list(targets):
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()


def _prune_registry(registry_path: Path) -> None:
    if not registry_path.exists():
        return
    with registry_path.open("r") as handle:
        registry = json.load(handle)

    keys_to_remove = [
        key for key in registry
        if "_xgb_t+" in key or key.startswith("xgboost_batch")
    ]
    for key in keys_to_remove:
        registry.pop(key, None)

    with registry_path.open("w") as handle:
        json.dump(registry, handle, indent=2, sort_keys=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Backup and reset active stock feature/model artifacts before clean retraining.")
    parser.add_argument("--apply", action="store_true",
                        help="Perform the reset. Without this flag the script only prints what it would do.")
    args = parser.parse_args()

    cfg = load_stocks_config()
    output_dir = Path(cfg["output_dir"])
    registry_path = Path("model_registry.json")
    models_dir = output_dir / "models"
    features_dir = output_dir / "features"
    logs_dir = output_dir / "logs"

    if not args.apply:
        print("Dry run:")
        print(f"- Backup registry: {registry_path}")
        print(f"- Backup models dir: {models_dir}")
        print(f"- Backup features dir: {features_dir}")
        print(f"- Clear models dir contents")
        print(f"- Clear features dir contents")
        print(f"- Clear logs dir contents")
        print("- Remove active XGBoost-related registry entries")
        return

    backup_dir = _backup_path(output_dir)
    _copy_if_exists(registry_path, backup_dir / registry_path.name)
    _copy_if_exists(models_dir, backup_dir / "models")
    _copy_if_exists(features_dir, backup_dir / "features")
    _copy_if_exists(logs_dir, backup_dir / "logs")

    _remove_contents(models_dir)
    _remove_contents(features_dir)
    _remove_contents(logs_dir)
    _prune_registry(registry_path)

    print(f"Reset complete. Backup stored at {backup_dir}")


if __name__ == "__main__":
    main()
