"""Shared branch-cell inputs and output helpers for overlap stages."""

from __future__ import annotations

import logging
import os
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.dataset as ds
import pyarrow.parquet as pq

from _common.cells import compute_lat_band

from .quality_inputs import BRANCHES, branch_cells_dir, read_parquet_schema, repo_path

SCRIPT_DIR = Path(__file__).parent.resolve()


ROOT_DIR = SCRIPT_DIR.parent          # ncei/


REPO_ROOT = ROOT_DIR.parent           # ship/


MANIFEST_DIR = ROOT_DIR / "manifests"


DOCS_DIR = ROOT_DIR / "docs"


LOG_DIR = ROOT_DIR / "output" / "logs"


DERIVED_DIR = ROOT_DIR / "derived"


CELLS_MANIFEST = MANIFEST_DIR / "cells_1min_manifest.parquet"


OVERLAP_VERSION = "ncei_overlap_v0.1.0"


EXPECTED_PAIR_LABELS = {"mb_vs_mrar", "mb_vs_sb", "mrar_vs_sb"}


CROSS_OVERLAP_VERSION = "ncei_cross_overlap_v0.1.0"


DUPLICATE_RATIO_BINS = [0.0, 0.01, 0.1, 0.5, 1.0]


def select_branches(cells_manifest: pd.DataFrame) -> list[str]:
    if "branch" not in cells_manifest.columns:
        raise ValueError("cells_1min manifest missing required column: branch")
    branches = [b for b in BRANCHES if b in set(cells_manifest["branch"].astype(str))]
    missing = [b for b in BRANCHES if b not in branches]
    if missing:
        raise ValueError(f"cells_1min manifest missing expected branches: {missing}")
    return branches


def branch_cell_total(cells_manifest: pd.DataFrame, branch: str, derived_dir: Path) -> int:
    row = cells_manifest[cells_manifest["branch"].astype(str) == branch]
    if row.empty:
        raise ValueError(f"cells manifest has no row for {branch}")
    for col in ("n_cells_total", "n_branch_cells_total"):
        if col in row.columns and pd.notna(row.iloc[0][col]):
            return int(row.iloc[0][col])
    dataset = ds.dataset(str(branch_cells_dir(branch, derived_dir)), format="parquet", partitioning="hive")
    return int(dataset.count_rows())


def atomic_write_parquet_frames(frames: list[pd.DataFrame], target: Path, columns: list[str]) -> None:
    """Write multiple already-built frames with ParquetWriter if >5M rows.

    Expected production size is below the streaming threshold, but the
    writer path keeps the output stage bounded if future data expands.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".tmp")
    writer: pq.ParquetWriter | None = None
    try:
        for frame in frames:
            table = pa.Table.from_pandas(frame[columns], preserve_index=False)
            if writer is None:
                writer = pq.ParquetWriter(tmp, table.schema)
            writer.write_table(table)
    finally:
        if writer is not None:
            writer.close()
    os.replace(tmp, target)


REQUIRED_FILE_CELL_COLUMNS = [
    "branch",
    "cell_id",
    "lon_bin",
    "lat_bin",
    "lon_center",
    "lat_center",
    "track_id",
    "source_type",
    "source_completeness",
    "instrument_class_pred",
    "manual_review_flag",
    "n_points_pass",
    "n_unique_triples",
    "duplicate_ratio",
    "median_depth_m",
]


SOURCE_BRANCH_CELL_COLUMNS = [
    "branch",
    "cell_id",
    "lon_bin",
    "lat_bin",
    "lon_center",
    "lat_center",
    "n_track_cells",
    "median_depth_m",
    "duplicate_ratio_cell",
    "manual_review_any",
]


def coerce_common_dtypes(df: pd.DataFrame) -> pd.DataFrame:
    int_cols = [
        "lon_bin",
        "lat_bin",
        "n_points_pass",
        "n_unique_triples",
        "branch_cell_n_track_cells",
    ]
    for col in int_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="raise").astype("int64")
    for col in ("manual_review_flag", "branch_cell_manual_review_any"):
        if col in df.columns:
            df[col] = df[col].fillna(False).astype(bool)
    return df


def read_branch_overlap_cells(branch: str, logger: logging.Logger, derived_dir: Path) -> pd.DataFrame:
    """Read Step 04B cells for one branch, filtered to n_track_cells>=2."""
    path = branch_cells_dir(branch, derived_dir)
    if not path.exists():
        raise FileNotFoundError(f"Step 04B cells dataset not found for {branch}: {path}")

    dataset = ds.dataset(str(path), format="parquet", partitioning="hive")
    names = set(dataset.schema.names)
    missing = [c for c in SOURCE_BRANCH_CELL_COLUMNS if c not in names]
    if missing:
        raise ValueError(f"{path} missing Step 04B columns: {missing}")

    table = dataset.to_table(
        columns=SOURCE_BRANCH_CELL_COLUMNS,
        filter=ds.field("n_track_cells") >= 2,
    )
    df = table.to_pandas()
    if df.empty:
        logger.info("%s: no Step 04B cells with n_track_cells>=2", branch)
        return df

    df["branch"] = df["branch"].astype(str)
    branch_values = sorted(df["branch"].unique().tolist())
    if branch_values != [branch]:
        raise ValueError(f"{branch}: Step 04B hive read returned cross-branch rows: {branch_values}")
    if (pd.to_numeric(df["n_track_cells"], errors="coerce") < 2).any():
        raise ValueError(f"{branch}: n_track_cells<2 leaked into overlap-cell table")

    df = df.rename(
        columns={
            "median_depth_m": "branch_cell_median_depth_m",
            "n_track_cells": "branch_cell_n_track_cells",
            "duplicate_ratio_cell": "branch_cell_duplicate_ratio_cell",
            "manual_review_any": "branch_cell_manual_review_any",
        }
    )
    df = coerce_common_dtypes(df)
    logger.info("%s: loaded %d overlap branch cells (n_track_cells>=2)", branch, len(df))
    return df


def read_selected_file_cells(
    branch: str,
    manifest_rows: pd.DataFrame,
    overlap_cell_ids: set[str],
    logger: logging.Logger,
) -> pd.DataFrame:
    """Read selected Step 04A per-file-cell parquets for one branch.

    The manifest drives the file list. A per-file cell_id prefilter keeps
    memory bounded while preserving the mandated Step 04A-only input rule.

    Performance note: a Python `set` is passed in for clarity at the call
    site, but pandas' `isin(set)` against 2M+ elements is ~6× slower than
    `isin(Index)` because the set is re-converted internally per call. We
    materialize a single `pd.Index` once and reuse it across all files.
    """
    frames: list[pd.DataFrame] = []
    n_files = len(manifest_rows)
    overlap_cell_index = pd.Index(list(overlap_cell_ids)) if overlap_cell_ids else pd.Index([])
    for i, (_, manifest_row) in enumerate(manifest_rows.iterrows(), start=1):
        rel = str(manifest_row["output_path"])
        path = repo_path(rel)
        if not path.exists():
            raise FileNotFoundError(f"per-file-cell parquet not found: {path}")

        schema_cols = read_parquet_schema(path)
        missing = [c for c in REQUIRED_FILE_CELL_COLUMNS if c not in schema_cols]
        if missing:
            raise ValueError(f"{path} missing required Step 04A columns: {missing}")

        df = pd.read_parquet(path, columns=REQUIRED_FILE_CELL_COLUMNS)
        if not df.empty and len(overlap_cell_index):
            df = df[df["cell_id"].isin(overlap_cell_index)]
        if not df.empty:
            frames.append(df)

        if i == 1 or i % 250 == 0 or i == n_files:
            logger.info(
                "  %s loaded %d/%d per-file-cell parquets; retained_frames=%d",
                branch,
                i,
                n_files,
                len(frames),
            )

    if not frames:
        return pd.DataFrame(columns=REQUIRED_FILE_CELL_COLUMNS)

    out = pd.concat(frames, ignore_index=True, copy=False)
    out["branch"] = out["branch"].astype(str)
    branch_values = sorted(out["branch"].unique().tolist())
    if branch_values != [branch]:
        raise ValueError(f"{branch}: Step 04A file-cell read returned cross-branch rows: {branch_values}")
    out["manual_review_flag"] = out["manual_review_flag"].fillna(False).astype(bool)
    return out


CROSS_BRANCH_CELL_COLUMNS = [
    "branch",
    "cell_id",
    "lon_bin",
    "lat_bin",
    "lon_center",
    "lat_center",
    "n_track_cells",
    "n_tracks",
    "n_unique_triples_total",
    "duplicate_ratio_cell",
    "median_depth_m",
    "manual_review_any",
    "iqr_of_track_medians",
]


INTERNAL_BRANCH_CELL_COLUMNS = CROSS_BRANCH_CELL_COLUMNS + ["lat_band_10deg"]


def coerce_cross_cell_dtypes(df: pd.DataFrame) -> pd.DataFrame:
    int_cols = [
        "lon_bin",
        "lat_bin",
        "left_n_track_cells",
        "right_n_track_cells",
        "left_n_tracks",
        "right_n_tracks",
        "left_n_unique_triples_total",
        "right_n_unique_triples_total",
    ]
    for col in int_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="raise").astype("int64")
    for col in ("left_manual_review_any", "right_manual_review_any"):
        if col in df.columns:
            df[col] = df[col].fillna(False).astype(bool)
    return df


def read_branch_cells(branch: str, logger: logging.Logger, derived_dir: Path) -> pd.DataFrame:
    path = branch_cells_dir(branch, derived_dir)
    if not path.exists():
        raise FileNotFoundError(f"Step 04B cells dataset not found for {branch}: {path}")

    dataset = ds.dataset(str(path), format="parquet", partitioning="hive")
    names = set(dataset.schema.names)
    missing = [c for c in CROSS_BRANCH_CELL_COLUMNS if c not in names]
    if missing:
        raise ValueError(f"{path} missing Step 04B columns: {missing}")

    read_cols = list(CROSS_BRANCH_CELL_COLUMNS)
    include_lat_band = "lat_band_10deg" in names
    if include_lat_band:
        read_cols.append("lat_band_10deg")

    table = dataset.to_table(columns=read_cols)
    df = table.to_pandas()
    if df.empty:
        raise ValueError(f"{branch}: Step 04B cells dataset is empty")

    df["branch"] = df["branch"].astype(str)
    branch_values = sorted(df["branch"].unique().tolist())
    if branch_values != [branch]:
        raise ValueError(f"{branch}: Step 04B hive read returned cross-branch rows: {branch_values}")

    if not include_lat_band:
        df["lat_band_10deg"] = compute_lat_band(df["lat_center"])

    # Keep only the small sidecar set that Step 05B is allowed to consume.
    df = df[INTERNAL_BRANCH_CELL_COLUMNS]
    int_cols = ["lon_bin", "lat_bin", "n_track_cells", "n_tracks", "n_unique_triples_total", "lat_band_10deg"]
    for col in int_cols:
        df[col] = pd.to_numeric(df[col], errors="raise").astype("int64")
    df["manual_review_any"] = df["manual_review_any"].fillna(False).astype(bool)
    df["cell_id"] = df["cell_id"].astype(str)
    df = df.sort_values("cell_id").reset_index(drop=True)
    if df["cell_id"].duplicated().any():
        dup = df.loc[df["cell_id"].duplicated(), "cell_id"].head(5).tolist()
        raise ValueError(f"{branch}: duplicate cell_id values in Step 04B cells: {dup}")

    logger.info("%s: loaded %d Step 04B cells from %s", branch, len(df), path)
    return df
