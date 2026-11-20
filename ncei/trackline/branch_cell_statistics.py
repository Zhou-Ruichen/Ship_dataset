"""Compute track-balanced bathymetry and source counts per cell."""

from __future__ import annotations

import logging
from datetime import datetime

import numpy as np
import pandas as pd

from _common.cell_merge import merge_cells as merge_file_cells
from _common.cells import compute_lat_band

from .quality_inputs import read_parquet_schema, repo_path

MERGE_VERSION = "ncei_cells_merge_v0.1.0"


REQUIRED_FILE_CELL_COLUMNS = [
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
    "median_depth_m",
    "manual_review_flag",
]


OUTPUT_COLUMNS = [
    "branch",
    "cell_id",
    "lon_bin",
    "lat_bin",
    "lon_center",
    "lat_center",
    "n_track_cells",
    "n_tracks",
    "n_points_pass_total",
    "n_unique_triples_total",
    "duplicate_ratio_cell",
    "median_depth_m",
    "mean_of_track_medians",
    "std_of_track_medians",
    "iqr_of_track_medians",
    "min_track_median",
    "max_track_median",
    "range_track_median",
    "n_source_ncei_nc",
    "n_source_ncei_xyz",
    "n_source_mrar_zhoushuai",
    "n_completeness_nc_xyz_intersect",
    "n_completeness_xyz_only",
    "n_completeness_nc_only",
    "n_instrument_singlebeam",
    "n_instrument_multibeam",
    "manual_review_any",
    "manual_review_track_cell_count",
    "manual_review_unique_triples",
    "manual_review_unique_triples_share",
    "manual_review_reasons",
]


OUTPUT_COLUMNS_WITH_PARTITION = OUTPUT_COLUMNS + ["lat_band_10deg"]


FALLBACK_REVIEW_REASON = "step03b_flag"


MRAR_SOURCE_TYPE_VALUES = frozenset({"mrar_zhoushuai", "mrar_processed", "ncei_mrar"})


def normalize_bool_series(s: pd.Series) -> pd.Series:
    if s.dtype == bool:
        return s.fillna(False)
    return s.fillna(False).astype(bool)


def is_mrar_source_type(series: pd.Series) -> pd.Series:
    values = series.fillna("").astype(str)
    return values.isin(MRAR_SOURCE_TYPE_VALUES) | values.str.contains("mrar", case=False, regex=False)


def load_branch_rows(rows: pd.DataFrame, reason_col: str | None, logger: logging.Logger) -> pd.DataFrame:
    """Read all Step 04A per-file-cell parquets for one branch."""
    frames: list[pd.DataFrame] = []
    n_files = len(rows)
    for i, (_, manifest_row) in enumerate(rows.iterrows(), start=1):
        rel = str(manifest_row["output_path"])
        path = repo_path(rel)
        if not path.exists():
            raise FileNotFoundError(f"per-file-cell parquet not found: {path}")

        schema_cols = read_parquet_schema(path)
        missing = [c for c in REQUIRED_FILE_CELL_COLUMNS if c not in schema_cols]
        if missing:
            raise ValueError(f"{path} missing required Step 04A columns: {missing}")

        cols = list(REQUIRED_FILE_CELL_COLUMNS)
        if reason_col and reason_col in schema_cols:
            cols.append(reason_col)
        df = pd.read_parquet(path, columns=cols)
        frames.append(df)

        if i == 1 or i % 250 == 0 or i == n_files:
            logger.info("  loaded %d/%d file-cell parquets", i, n_files)

    if not frames:
        return pd.DataFrame(columns=REQUIRED_FILE_CELL_COLUMNS)

    out = pd.concat(frames, ignore_index=True, copy=False)
    return out


def sorted_reason_join(values: pd.Series) -> str:
    toks = sorted({str(v) for v in values.dropna().tolist() if str(v)})
    return ";".join(toks)


def merge_branch(
    branch: str,
    branch_manifest: pd.DataFrame,
    *,
    reason_col: str | None,
    logger: logging.Logger,
) -> tuple[pd.DataFrame, dict]:
    """Merge one source branch from per-file-cells to global cells."""
    start = datetime.now()
    logger.info("Merging branch %s from %d per-file-cell parquets", branch, len(branch_manifest))

    raw = load_branch_rows(branch_manifest, reason_col, logger)
    n_input_rows = len(raw)
    if raw.empty:
        empty = pd.DataFrame(columns=OUTPUT_COLUMNS_WITH_PARTITION)
        summary = {
            "branch": branch,
            "n_cells_total": 0,
            "n_track_cells_total": 0,
            "n_tracks_total": 0,
            "n_points_pass_grand_total": 0,
            "n_unique_triples_grand_total": 0,
            "n_lat_bands_occupied": 0,
            "n_manual_review_cells": 0,
            "manual_review_cell_share": np.nan,
            "runtime_seconds": (datetime.now() - start).total_seconds(),
            "merge_version": MERGE_VERSION,
        }
        return empty, summary

    # Contract checks on Step 04A input rows.
    if raw["n_unique_triples"].isna().any():
        raise ValueError(f"{branch}: n_unique_triples has null values")
    if (pd.to_numeric(raw["n_points_pass"], errors="coerce") <= 0).any():
        raise ValueError(f"{branch}: found non-positive n_points_pass in Step 04A rows")
    branch_values = sorted(raw["branch"].astype(str).unique().tolist())
    if branch_values != [branch]:
        raise ValueError(f"{branch}: cross-branch contamination in input rows: {branch_values}")

    raw["manual_review_flag"] = normalize_bool_series(raw["manual_review_flag"])
    raw["_n_source_ncei_nc"] = (raw["source_type"].astype(str) == "ncei_nc").astype("int64")
    raw["_n_source_ncei_xyz"] = (raw["source_type"].astype(str) == "ncei_xyz").astype("int64")
    raw["_n_source_mrar_zhoushuai"] = is_mrar_source_type(raw["source_type"]).astype("int64")
    raw["_n_completeness_nc_xyz_intersect"] = (raw["source_completeness"].astype(str) == "nc_xyz_intersect").astype("int64")
    raw["_n_completeness_xyz_only"] = (raw["source_completeness"].astype(str) == "xyz_only").astype("int64")
    raw["_n_completeness_nc_only"] = (raw["source_completeness"].astype(str) == "nc_only").astype("int64")
    raw["_n_instrument_singlebeam"] = (raw["instrument_class_pred"].astype(str) == "singlebeam").astype("int64")
    raw["_n_instrument_multibeam"] = (raw["instrument_class_pred"].astype(str) == "multibeam").astype("int64")
    raw["_manual_review_flag_i"] = raw["manual_review_flag"].astype("int64")
    raw["_manual_review_unique_triples"] = np.where(
        raw["manual_review_flag"].to_numpy(dtype=bool),
        raw["n_unique_triples"].to_numpy(dtype=np.int64),
        0,
    ).astype(np.int64)

    out = merge_file_cells(
        raw,
        value_col="median_depth_m",
        id_cols={"n_tracks": "track_id"},
        row_count="n_track_cells",
        sort=False,
        std=lambda values: values.std(ddof=1) if len(values) > 1 else np.nan,
        extra_aggs={
            "branch": ("branch", "first"),
            "lon_bin": ("lon_bin", "first"),
            "lat_bin": ("lat_bin", "first"),
            "lon_center": ("lon_center", "first"),
            "lat_center": ("lat_center", "first"),
            "n_points_pass_total": ("n_points_pass", "sum"),
            "n_unique_triples_total": ("n_unique_triples", "sum"),
            "min_track_median": ("median_depth_m", "min"),
            "max_track_median": ("median_depth_m", "max"),
            "n_source_ncei_nc": ("_n_source_ncei_nc", "sum"),
            "n_source_ncei_xyz": ("_n_source_ncei_xyz", "sum"),
            "n_source_mrar_zhoushuai": ("_n_source_mrar_zhoushuai", "sum"),
            "n_completeness_nc_xyz_intersect": ("_n_completeness_nc_xyz_intersect", "sum"),
            "n_completeness_xyz_only": ("_n_completeness_xyz_only", "sum"),
            "n_completeness_nc_only": ("_n_completeness_nc_only", "sum"),
            "n_instrument_singlebeam": ("_n_instrument_singlebeam", "sum"),
            "n_instrument_multibeam": ("_n_instrument_multibeam", "sum"),
            "manual_review_track_cell_count": ("_manual_review_flag_i", "sum"),
            "manual_review_unique_triples": ("_manual_review_unique_triples", "sum"),
        },
    ).rename(columns={"median": "median_depth_m", "mean": "mean_of_track_medians", "std": "std_of_track_medians"})
    out["iqr_of_track_medians"] = out.pop("q75") - out.pop("q25")

    out["duplicate_ratio_cell"] = np.where(
        out["n_points_pass_total"] > 0,
        1.0 - out["n_unique_triples_total"] / out["n_points_pass_total"],
        np.nan,
    )
    out["range_track_median"] = out["max_track_median"] - out["min_track_median"]
    out["manual_review_any"] = out["manual_review_track_cell_count"] > 0
    out["manual_review_unique_triples_share"] = np.where(
        out["n_unique_triples_total"] > 0,
        out["manual_review_unique_triples"] / out["n_unique_triples_total"],
        np.nan,
    )

    if reason_col and reason_col in raw.columns:
        raw["_review_reason"] = np.where(
            raw["manual_review_flag"].to_numpy(dtype=bool),
            raw[reason_col].fillna("").astype(str),
            "",
        )
    else:
        raw["_review_reason"] = np.where(
            raw["manual_review_flag"].to_numpy(dtype=bool),
            FALLBACK_REVIEW_REASON,
            "",
        )
    reason_by_cell = raw.loc[raw["manual_review_flag"], ["cell_id", "_review_reason"]]
    if reason_by_cell.empty:
        out["manual_review_reasons"] = ""
    else:
        joined = reason_by_cell.groupby("cell_id")["_review_reason"].agg(sorted_reason_join)
        out = out.merge(joined.rename("manual_review_reasons"), on="cell_id", how="left")
        out["manual_review_reasons"] = out["manual_review_reasons"].fillna("")

    out["lat_band_10deg"] = compute_lat_band(out["lat_center"])

    # Stable user-facing ordering and dtypes.
    int_cols = [
        "lon_bin",
        "lat_bin",
        "n_track_cells",
        "n_tracks",
        "n_points_pass_total",
        "n_unique_triples_total",
        "n_source_ncei_nc",
        "n_source_ncei_xyz",
        "n_source_mrar_zhoushuai",
        "n_completeness_nc_xyz_intersect",
        "n_completeness_xyz_only",
        "n_completeness_nc_only",
        "n_instrument_singlebeam",
        "n_instrument_multibeam",
        "manual_review_track_cell_count",
        "manual_review_unique_triples",
        "lat_band_10deg",
    ]
    for col in int_cols:
        out[col] = pd.to_numeric(out[col], errors="raise").astype("int64")
    out["manual_review_any"] = out["manual_review_any"].astype(bool)
    out["manual_review_reasons"] = out["manual_review_reasons"].astype(str)
    out = out[OUTPUT_COLUMNS_WITH_PARTITION].sort_values("cell_id").reset_index(drop=True)

    # Self-reporting sanity checks.
    nc_only_cells = int((out["n_completeness_nc_only"] > 0).sum())
    if nc_only_cells:
        logger.warning("%s: n_completeness_nc_only present in %d merged cells", branch, nc_only_cells)
    else:
        logger.info("%s: n_completeness_nc_only assertion OK (0 cells)", branch)

    # Find one multi-contributor cell with differing per-file medians for
    # a median-of-medians sanity spot-check. The full `groupby(...).filter`
    # path materializes every matching group and is wasteful on the M.rar
    # branch (9M+ rows). Restrict the search to the small multi-contributor
    # subset (typically <200 cells even on the 9M-cell M.rar output) and
    # short-circuit on the first qualifying cell.
    spot_cell: str | None = None
    multi_mask = out["n_track_cells"] > 1
    if multi_mask.any():
        multi_cells = set(out.loc[multi_mask, "cell_id"].tolist())
        subset = raw[raw["cell_id"].isin(multi_cells)]
        nunique = subset.groupby("cell_id")["median_depth_m"].nunique(dropna=True)
        differ_cells = nunique[nunique > 1].index.tolist()
        if differ_cells:
            spot_cell = str(differ_cells[0])

    if spot_cell is not None:
        medians = raw.loc[raw["cell_id"] == spot_cell, "median_depth_m"].to_numpy(dtype=float)
        expected = float(np.median(medians))
        observed = float(out.loc[out["cell_id"] == spot_cell, "median_depth_m"].iloc[0])
        if not np.isclose(expected, observed, rtol=0.0, atol=0.0):
            raise ValueError(
                f"{branch}: median-of-medians sanity failed for {spot_cell}: "
                f"expected {expected}, observed {observed}"
            )
        logger.info(
            "%s: median-of-medians sanity OK on %s (n_track_cells=%d, median=%.3f)",
            branch,
            spot_cell,
            len(medians),
            observed,
        )
    else:
        logger.info("%s: no multi-track differing-median cell available for spot-check", branch)

    high_dup_cells = int((out["duplicate_ratio_cell"] > 0.5).sum())
    if branch == "multibeam_ncei":
        if high_dup_cells:
            logger.info("%s: duplicate_ratio_cell>0.5 sanity OK (%d cells)", branch, high_dup_cells)
        else:
            logger.warning("%s: no duplicate_ratio_cell>0.5 cells found in this run", branch)

    logger.info(
        "%s: merged %d per-file-cell rows -> %d cells; manual_review_cells=%d; runtime=%.1fs",
        branch,
        n_input_rows,
        len(out),
        int(out["manual_review_any"].sum()),
        (datetime.now() - start).total_seconds(),
    )

    elapsed = (datetime.now() - start).total_seconds()
    summary = {
        "branch": branch,
        "n_cells_total": int(len(out)),
        "n_track_cells_total": int(out["n_track_cells"].sum()),
        "n_tracks_total": int(raw["track_id"].nunique()),
        "n_points_pass_grand_total": int(out["n_points_pass_total"].sum()),
        "n_unique_triples_grand_total": int(out["n_unique_triples_total"].sum()),
        "n_lat_bands_occupied": int(out["lat_band_10deg"].nunique()),
        "n_manual_review_cells": int(out["manual_review_any"].sum()),
        "manual_review_cell_share": float(out["manual_review_any"].mean()) if len(out) else np.nan,
        "runtime_seconds": float(elapsed),
        "merge_version": MERGE_VERSION,
    }
    return out, summary
