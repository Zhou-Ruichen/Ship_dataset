"""Build per-track and MRAR quadrant file cells."""

from __future__ import annotations

import logging
import os
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from _common.cells import aggregate_points
from _common.cells import attach_constant_cols as attach_cell_metadata
from _common.file_io import atomic_write_parquet

from .quality_inputs import repo_path

REPO_ROOT = Path(__file__).resolve().parents[2]


AGGREGATION_VERSION = "ncei_cells_v0.1.0"


SELECTION_POLICIES = (
    "basic", "basic_native_good", "basic_native_good_valid_ping_navigation",
    "basic_source_quality",
)


MRAR_BATCH_SIZE = 500_000


OUTPUT_COLUMNS: list[str] = [
    "track_id",
    "source_type",
    "source_completeness",
    "instrument_class_pred",
    "branch",
    "cell_id",
    "lon_bin",
    "lat_bin",
    "lon_center",
    "lat_center",
    "n_points_pass",
    "n_unique_triples",
    "duplicate_ratio",
    "median_depth_m",
    "mean_depth_m",
    "std_depth_m",
    "min_depth_m",
    "max_depth_m",
    "range_depth_m",
    "iqr_depth_m",
    "manual_review_flag",
    "median_depth_m_all_points",
    "median_depth_m_unique_triples",
]


def selection_columns(selection_policy: str) -> list[str]:
    """Columns required by the explicit point-selection policy."""
    if selection_policy not in SELECTION_POLICIES:
        raise ValueError(f"unknown selection policy: {selection_policy}")
    columns = ["lon", "lat", "depth_m_positive_down", "point_check_pass_basic"]
    if selection_policy in {"basic_native_good", "basic_native_good_valid_ping_navigation"}:
        columns.append("native_quality_state")
    if selection_policy == "basic_native_good_valid_ping_navigation":
        columns.append("valid_ping_navigation")
    if selection_policy == "basic_source_quality":
        columns.append("source_quality_usable")
    return columns


def point_selection_mask(points: pd.DataFrame, selection_policy: str = "basic") -> np.ndarray:
    """Keep the legacy basic check unless native-good selection is requested."""
    required = selection_columns(selection_policy)
    missing = set(required) - set(points.columns)
    if missing:
        raise ValueError(f"{selection_policy} selection requires columns: {sorted(missing)}")
    mask = points["point_check_pass_basic"].to_numpy(dtype=bool)
    if selection_policy in {"basic_native_good", "basic_native_good_valid_ping_navigation"}:
        mask = mask & points["native_quality_state"].eq("good").fillna(False).to_numpy(dtype=bool)
    if selection_policy == "basic_native_good_valid_ping_navigation":
        mask = mask & points["valid_ping_navigation"].fillna(False).to_numpy(dtype=bool)
    if selection_policy == "basic_source_quality":
        mask = mask & points["source_quality_usable"].fillna(False).to_numpy(dtype=bool)
    return mask


def record_exclusion_mask(points: pd.DataFrame, exclusions: pd.DataFrame | None) -> np.ndarray:
    """Locate diagnosed records by their unchanged staging-record keys."""
    mask = np.zeros(len(points), dtype=bool)
    if exclusions is None or exclusions.empty:
        return mask
    for (filekey, ordinal), group in exclusions.groupby(["filekey", "file_ordinal"]):
        mask |= (
            points["filekey"].eq(filekey).to_numpy()
            & points["file_ordinal"].eq(ordinal).to_numpy()
            & points["staging_row"].isin(group["staging_row"]).to_numpy()
        )
    return mask


def attach_constant_cols(
    cell_df: pd.DataFrame,
    *,
    track_id: str,
    source_type: str,
    source_completeness: str,
    instrument_class_pred: str,
    branch: str,
    manual_review_flag: bool,
) -> pd.DataFrame:
    """Add the constant identification columns and order to the brief schema."""
    return attach_cell_metadata(
        cell_df,
        columns=OUTPUT_COLUMNS,
        track_id=str(track_id),
        source_type=str(source_type),
        source_completeness=str(source_completeness),
        instrument_class_pred=str(instrument_class_pred),
        branch=str(branch),
        manual_review_flag=bool(manual_review_flag),
    )


def aggregate_track_file(
    *,
    input_path: Path,
    output_path: Path,
    track_id: str,
    source_type: str,
    source_completeness: str,
    instrument_class_pred: str,
    branch: str,
    manual_review_flag: bool,
    overwrite: bool,
    selection_policy: str = "basic",
    batch_size: int | None = None,
    excluded_records: pd.DataFrame | None = None,
) -> dict:
    """Aggregate checked points, optionally reading selected rows in batches."""
    if not input_path.exists():
        raise FileNotFoundError(f"input parquet not found: {input_path}")
    if output_path.exists() and not overwrite:
        raise FileExistsError(
            f"output exists; pass --overwrite to replace: {output_path}"
        )

    start = datetime.now()
    columns = selection_columns(selection_policy)
    if excluded_records is not None and not excluded_records.empty:
        columns += ["filekey", "file_ordinal", "staging_row"]
    missing = set(columns) - set(pq.read_schema(input_path).names)
    if missing:
        raise ValueError(f"{input_path}: {selection_policy} selection missing {sorted(missing)}")
    if batch_size is None:
        frames = [pd.read_parquet(input_path, columns=columns)]
    else:
        frames = (batch.to_pandas() for batch in pq.ParquetFile(input_path).iter_batches(
            batch_size=batch_size, columns=columns
        ))
    pieces = []
    n_input = n_basic = n_selected = n_excluded = 0
    for df in frames:
        mask = point_selection_mask(df, selection_policy)
        excluded = record_exclusion_mask(df, excluded_records)
        n_input += len(df)
        n_basic += int(df["point_check_pass_basic"].sum())
        n_excluded += int((mask & excluded).sum())
        mask &= ~excluded
        n_selected += int(mask.sum())
        pieces.append(df.loc[mask, ["lon", "lat", "depth_m_positive_down"]])
    valid = pd.concat(pieces, ignore_index=True) if pieces else pd.DataFrame(
        columns=["lon", "lat", "depth_m_positive_down"]
    )
    del pieces, frames

    cell_df = aggregate_points(valid)
    del valid
    out_df = attach_constant_cols(
        cell_df,
        track_id=track_id,
        source_type=source_type,
        source_completeness=source_completeness,
        instrument_class_pred=instrument_class_pred,
        branch=branch,
        manual_review_flag=manual_review_flag,
    )
    atomic_write_parquet(out_df, output_path)

    elapsed = (datetime.now() - start).total_seconds()
    n_cells = int(len(out_df))
    n_points_total = int(out_df["n_points_pass"].sum()) if n_cells else 0
    if n_points_total != n_selected:
        raise AssertionError(f"L1 selected {n_selected} != L2 points {n_points_total}")
    n_unique_total = int(out_df["n_unique_triples"].sum()) if n_cells else 0
    overall_dup = (
        0.0
        if n_points_total == 0
        else 1.0 - n_unique_total / n_points_total
    )
    return {
        "track_id": track_id,
        "branch": branch,
        "source_type": source_type,
        "instrument_class_pred": instrument_class_pred,
        "input_path": os.path.relpath(input_path, REPO_ROOT),
        "output_path": os.path.relpath(output_path, REPO_ROOT),
        "n_cells": n_cells,
        "n_points_pass_total": n_points_total,
        "n_unique_triples_total": n_unique_total,
        "duplicate_ratio_overall": float(overall_dup),
        "manual_review_flag": bool(manual_review_flag),
        "runtime_seconds": float(elapsed),
        "aggregation_version": AGGREGATION_VERSION,
        "selection_policy": selection_policy,
        "n_input_rows": n_input,
        "n_pass_basic": n_basic,
        "n_selected": n_selected,
        "n_excluded_selected_records": n_excluded,
    }


def aggregate_mrar(
    *,
    entries: pd.DataFrame,
    overwrite: bool,
    output_paths: dict[str, Path],
    manual_reviews: dict[str, bool],
    logger: logging.Logger,
    selection_policy: str = "basic",
) -> list[dict]:
    """Stream the M.rar combined parquet and write ONE output per quadrant.

    Partitioning by the in-parquet `track_id` column (NOT by file). All 3
    quadrant rows in `entries` point at the same `input_path` shared
    parquet; we read it once and split in-memory.

    Approach: accumulate per-quadrant DataFrames of (lon, lat, depth)
    pass-basic rows across all batches, then run the same
    `aggregate_points` per quadrant. M.rar per-quadrant point counts are
    ~25–50M; each (lon, lat, depth) DataFrame is ~600MB at 25M float64 ×
    3 cols, ~1.2GB for the worst 50M quadrant. Acceptable for a
    machine with ~30+GB free (`/mnt/data2` host) and avoids the
    streaming-groupby complexity of multi-batch aggregation that would
    re-sort cell_id keys across batches.
    """
    if entries.empty:
        return []

    # All 3 rows should point at the same Step-03A output parquet
    # (`points_checked/bathymetry_points.parquet`); assert that.
    # Reading from `points_checked/` is mandatory per the Step 04A
    # brief (the PR-F raw `archive/zhoushuai_processed_M/bathymetry_points.parquet`
    # is explicitly rejected — that one has not been point-checked).
    checked_paths = entries["output_path"].astype(str).unique().tolist()
    if len(checked_paths) != 1:
        raise ValueError(
            f"regional_mrar entries do not share a single output_path: {checked_paths}"
        )
    checked_rel = checked_paths[0]
    if "/points_checked/" not in checked_rel:
        raise ValueError(
            f"regional_mrar output_path must point at points_checked/: {checked_rel}"
        )
    input_path = repo_path(checked_rel)
    if not input_path.exists():
        raise FileNotFoundError(f"M.rar points_checked parquet not found: {input_path}")

    # Pre-check each output exists / overwrite.
    quadrant_meta: dict[str, dict] = {}
    for _, e in entries.iterrows():
        tid = str(e["track_id"])
        out_path = output_paths[tid]
        if out_path.exists() and not overwrite:
            raise FileExistsError(
                f"output exists; pass --overwrite to replace: {out_path}"
            )
        quadrant_meta[tid] = {
            "entry": e,
            "output_path": out_path,
            "lon": [],
            "lat": [],
            "depth": [],
            "n_total_pass": 0,
        }

    pf = pq.ParquetFile(input_path)
    selected_ids = set(quadrant_meta.keys())
    n_batches = 0
    n_rows_total = 0
    start_stream = datetime.now()
    for batch in pf.iter_batches(
        batch_size=MRAR_BATCH_SIZE,
        columns=["track_id", *selection_columns(selection_policy)],
    ):
        n_batches += 1
        bdf = batch.to_pandas()
        n_rows_total += len(bdf)
        if bdf.empty:
            continue

        # Apply pass-basic + selected-track filter in pyarrow-friendly order.
        bdf = bdf[point_selection_mask(bdf, selection_policy)]
        if bdf.empty:
            continue
        for tid, sub in bdf.groupby("track_id", sort=False):
            tid_str = str(tid)
            if tid_str not in selected_ids:
                continue
            meta = quadrant_meta[tid_str]
            meta["lon"].append(sub["lon"].to_numpy(dtype=np.float64))
            meta["lat"].append(sub["lat"].to_numpy(dtype=np.float64))
            meta["depth"].append(sub["depth_m_positive_down"].to_numpy(dtype=np.float64))
            meta["n_total_pass"] += int(len(sub))

        if n_batches % 20 == 0 or n_batches == 1:
            logger.info(
                "  mrar batch %d: cum_rows_read=%d", n_batches, n_rows_total
            )
    stream_elapsed = (datetime.now() - start_stream).total_seconds()
    logger.info(
        "  mrar streaming done: %d batches, %d rows, %.1fs",
        n_batches,
        n_rows_total,
        stream_elapsed,
    )

    results: list[dict] = []
    for tid, meta in quadrant_meta.items():
        entry = meta["entry"]
        agg_start = datetime.now()
        if meta["n_total_pass"] == 0:
            valid_df = pd.DataFrame(columns=["lon", "lat", "depth_m_positive_down"])
        else:
            valid_df = pd.DataFrame(
                {
                    "lon": np.concatenate(meta["lon"]),
                    "lat": np.concatenate(meta["lat"]),
                    "depth_m_positive_down": np.concatenate(meta["depth"]),
                }
            )
        # Free the per-batch lists ASAP — the concat made a copy.
        meta["lon"].clear()
        meta["lat"].clear()
        meta["depth"].clear()

        cell_df = aggregate_points(valid_df)
        mrf = manual_reviews[tid]
        out_df = attach_constant_cols(
            cell_df,
            track_id=tid,
            source_type=str(entry["source_type"]),
            source_completeness=str(entry["source_completeness"]),
            instrument_class_pred=str(entry["instrument_class_pred"]),
            branch="regional_mrar",
            manual_review_flag=mrf,
        )
        atomic_write_parquet(out_df, meta["output_path"])

        n_cells = int(len(out_df))
        n_points_total = int(out_df["n_points_pass"].sum()) if n_cells else 0
        n_unique_total = int(out_df["n_unique_triples"].sum()) if n_cells else 0
        overall_dup = (
            0.0
            if n_points_total == 0
            else 1.0 - n_unique_total / n_points_total
        )
        elapsed = (datetime.now() - agg_start).total_seconds()
        # Charge the streaming wall time to the first quadrant only so
        # the manifest reflects total Step-04A work for the corpus.
        # (Simpler: spread evenly.) We pick "spread evenly" so the
        # manifest stays additive without per-row gymnastics.
        share = stream_elapsed / max(1, len(quadrant_meta))
        results.append(
            {
                "track_id": tid,
                "branch": "regional_mrar",
                "source_type": str(entry["source_type"]),
                "instrument_class_pred": str(entry["instrument_class_pred"]),
                "input_path": str(input_path.relative_to(REPO_ROOT)),
                "output_path": str(meta["output_path"].relative_to(REPO_ROOT)),
                "n_cells": n_cells,
                "n_points_pass_total": n_points_total,
                "n_unique_triples_total": n_unique_total,
                "duplicate_ratio_overall": float(overall_dup),
                "manual_review_flag": bool(mrf),
                "runtime_seconds": float(elapsed + share),
                "aggregation_version": AGGREGATION_VERSION,
            }
        )
    return results
