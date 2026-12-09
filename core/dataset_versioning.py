import os
import json
import hashlib
import datetime
import pandas as pd


def file_hash(path):
    """Compute file hash for reproducibility."""
    h = hashlib.md5()

    with open(path, "rb") as f:
        while chunk := f.read(8192):
            h.update(chunk)

    return h.hexdigest()


def create_dataset_version(features_dir: str, cfg: dict):
    """
    Creates dataset metadata describing the feature dataset
    used for model training.
    """

    dataset_version = f"dataset_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}"

    feature_files = [
        f for f in os.listdir(features_dir)
        if f.endswith(".parquet")
    ]

    symbols = []
    rows_total = 0
    file_hashes = {}

    for file in feature_files:

        symbol = file.split("_")[0]
        symbols.append(symbol)

        path = os.path.join(features_dir, file)

        df = pd.read_parquet(path)
        rows_total += len(df)

        file_hashes[file] = file_hash(path)

    metadata = {
        "dataset_version": dataset_version,
        "created_at": datetime.datetime.now().isoformat(),
        "symbols": symbols,
        "feature_files": len(feature_files),
        "rows_total": rows_total,
        "file_hashes": file_hashes
    }

    version_dir = os.path.join(cfg["output_dir"], "dataset_versions")
    os.makedirs(version_dir, exist_ok=True)

    meta_path = os.path.join(version_dir, f"{dataset_version}.json")

    with open(meta_path, "w") as f:
        json.dump(metadata, f, indent=2)

    return dataset_version
