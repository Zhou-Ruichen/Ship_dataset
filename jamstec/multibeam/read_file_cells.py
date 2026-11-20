"""Read a manifest-selected set of JAMSTEC file-cell Parquet tables."""

import logging
from pathlib import Path

import pandas as pd


def read_file_cells(
    manifest: pd.DataFrame,
    root: Path,
    logger: logging.Logger,
    *,
    columns: list[str] | None = None,
    include_manifest_entries: bool = False,
    missing_label: str = "file not found",
) -> tuple[pd.DataFrame, list[dict], list[dict]]:
    frames = []
    entries = []
    errors = []
    total_rows = 0
    for index, row in enumerate(manifest.itertuples(index=False), start=1):
        path = root / row.output_path
        entry = {
            "file_id": row.file_id, "input_path": row.output_path, "n_cells_in": 0,
            "n_points_in": 0, "status": "ok", "notes": "",
        }
        try:
            if not path.exists():
                raise FileNotFoundError(f"{missing_label}: {path}")
            frame = pd.read_parquet(path, columns=columns)
            entry["n_cells_in"] = len(frame)
            if include_manifest_entries and len(frame):
                entry["n_points_in"] = int(frame["n_points"].sum())
            frames.append(frame)
            total_rows += len(frame)
            if index % 500 == 0:
                logger.info(f"  Read {index}/{len(manifest)} files, {total_rows:,} file-cell rows")
        except Exception as error:
            entry["status"] = "error"
            entry["notes"] = str(error)
            errors.append(entry.copy() if include_manifest_entries else {"file_id": row.file_id, "error": str(error)})
            logger.warning(f"  SKIP {path}: {error}")
        if include_manifest_entries:
            entries.append(entry)
    logger.info(f"  Read complete: {len(frames)}/{len(manifest)} files, {total_rows:,} file-cell rows")
    result = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    return result, entries, errors
