"""Compare matched cells across the three NCEI depth branches."""

from __future__ import annotations

import argparse
import logging
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.dataset as ds

from _common.file_io import atomic_write_parquet, atomic_write_text, atomic_write_tsv
from _common.overlap_residuals import (
    residuals_to_cell_reference,
    safe_quantile,
    safe_rmse,
)
from _common.script_utils import ensure_columns, setup_logging

from .overlap_io import (
    CELLS_MANIFEST,
    CROSS_OVERLAP_VERSION,
    DERIVED_DIR,
    DOCS_DIR,
    DUPLICATE_RATIO_BINS,
    EXPECTED_PAIR_LABELS,
    LOG_DIR,
    atomic_write_parquet_frames,
    branch_cell_total,
    coerce_cross_cell_dtypes,
    read_branch_cells,
    select_branches,
)
from .overlap_report import branch_make_report
from .quality_inputs import branch_cells_dir
from .run_labels import suffix_for_run

STREAMING_ROW_THRESHOLD = 5_000_000


# Fixed canonical pair ordering. The left/right ordering makes the
# residual sign unambiguous: residual_m = left - right.
PAIR_SPECS = [
    ("mb_vs_mrar", "multibeam_ncei", "regional_mrar"),
    ("mb_vs_sb", "multibeam_ncei", "singlebeam"),
    ("mrar_vs_sb", "regional_mrar", "singlebeam"),
]


CROSS_CELL_COLUMNS = [
    "pair_label",
    "left_branch",
    "right_branch",
    "cell_id",
    "lon_bin",
    "lat_bin",
    "lon_center",
    "lat_center",
    "left_median_depth_m",
    "right_median_depth_m",
    "residual_m",
    "abs_residual_m",
    "left_n_track_cells",
    "right_n_track_cells",
    "left_n_tracks",
    "right_n_tracks",
    "left_n_unique_triples_total",
    "right_n_unique_triples_total",
    "left_duplicate_ratio_cell",
    "right_duplicate_ratio_cell",
    "left_manual_review_any",
    "right_manual_review_any",
    "left_iqr_of_track_medians",
    "right_iqr_of_track_medians",
    "cross_analysis_version",
]


PAIR_SUMMARY_COLUMNS = [
    "pair_label",
    "left_branch",
    "right_branch",
    "n_left_cells_total",
    "n_right_cells_total",
    "n_overlap_cells",
    "overlap_share_of_left",
    "overlap_share_of_right",
    "residual_p01",
    "residual_p05",
    "residual_p25",
    "residual_p50",
    "residual_p75",
    "residual_p95",
    "residual_p99",
    "abs_residual_p50",
    "abs_residual_p95",
    "abs_residual_p99",
    "rmse_pair_m",
    "n_overlap_both_flagged",
    "n_overlap_either_flagged",
    "cross_analysis_version",
    "runtime_seconds",
]


CROSS_BREAKDOWN_COLUMNS = [
    "breakdown_type",
    "pair_label",
    "group_value",
    "n_overlap_cells",
    "residual_p50",
    "abs_residual_p50",
    "abs_residual_p95",
    "abs_residual_p99",
    "rmse",
]


# Audit-time estimates from ncei/docs/step04_aggregation_design_audit.md.
AUDIT_OVERLAP_ESTIMATES = {
    "mb_vs_mrar": 4_015,
    "mb_vs_sb": 4_127,
    "mrar_vs_sb": 1_888_543,
}


CROSS_DUPLICATE_RATIO_BIN_LABELS = ["[0, 0.01)", "[0.01, 0.1)", "[0.1, 0.5)", "[0.5, 1.0]"]


def cross_overlap_dir(run_label: str) -> Path:
    return DERIVED_DIR / f"cross_branch_overlap_1min{suffix_for_run(run_label)}"


def cross_overlap_paths(run_label: str) -> dict[str, Path]:
    suffix = suffix_for_run(run_label)
    out_dir = cross_overlap_dir(run_label)
    return {
        "out_dir": out_dir,
        "cells_pq": out_dir / "cross_overlap_cells.parquet",
        "pair_summary_pq": out_dir / "cross_overlap_pair_summary.parquet",
        "breakdowns_tsv": out_dir / "cross_overlap_breakdowns.tsv",
        "report_md": DOCS_DIR / f"step05b_cross_branch_overlap_audit_report{suffix}.md",
        "log": LOG_DIR / f"10_cross_branch_overlap_audit{suffix}.log",
    }


def summarize_distribution(sub: pd.DataFrame) -> dict[str, float | int]:
    if sub.empty:
        return {
            "n_overlap_cells": 0,
            "residual_p50": float("nan"),
            "abs_residual_p50": float("nan"),
            "abs_residual_p95": float("nan"),
            "abs_residual_p99": float("nan"),
            "rmse": float("nan"),
        }
    return {
        "n_overlap_cells": int(len(sub)),
        "residual_p50": safe_quantile(sub["residual_m"], 0.50),
        "abs_residual_p50": safe_quantile(sub["abs_residual_m"], 0.50),
        "abs_residual_p95": safe_quantile(sub["abs_residual_m"], 0.95),
        "abs_residual_p99": safe_quantile(sub["abs_residual_m"], 0.99),
        "rmse": safe_rmse(sub["residual_m"]),
    }


def default_limit_for_run(run_label: str, user_limit: int | None) -> int | None:
    if run_label == "full":
        return None
    if user_limit is not None:
        if user_limit <= 0:
            raise ValueError("--limit-rows-per-pair must be positive when provided")
        return user_limit
    return 50_000 if run_label == "sample" else 200_000


def prefix_branch_columns(df: pd.DataFrame, side: str) -> pd.DataFrame:
    return df.rename(
        columns={
            "branch": f"{side}_branch",
            "lon_bin": f"{side}_lon_bin",
            "lat_bin": f"{side}_lat_bin",
            "lon_center": f"{side}_lon_center",
            "lat_center": f"{side}_lat_center",
            "lat_band_10deg": f"{side}_lat_band_10deg",
            "median_depth_m": f"{side}_median_depth_m",
            "n_track_cells": f"{side}_n_track_cells",
            "n_tracks": f"{side}_n_tracks",
            "n_unique_triples_total": f"{side}_n_unique_triples_total",
            "duplicate_ratio_cell": f"{side}_duplicate_ratio_cell",
            "manual_review_any": f"{side}_manual_review_any",
            "iqr_of_track_medians": f"{side}_iqr_of_track_medians",
        }
    )


def make_pair_overlap(
    *,
    pair_label: str,
    left_branch: str,
    right_branch: str,
    left_cells: pd.DataFrame,
    right_cells: pd.DataFrame,
    limit_rows: int | None,
    logger: logging.Logger,
) -> tuple[pd.DataFrame, dict[str, int | bool]]:
    left = prefix_branch_columns(left_cells, "left")
    right = prefix_branch_columns(right_cells, "right")
    joined = residuals_to_cell_reference(
        left, right, "left_median_depth_m", "right_median_depth_m",
        how="inner", validate="one_to_one", residual_col="residual_m",
    )
    n_total_overlap = int(len(joined))
    if n_total_overlap == 0:
        raise ValueError(f"{pair_label}: no cross-branch overlap cells found")

    joined = joined.sort_values("cell_id", kind="mergesort").reset_index(drop=True)
    capped = False
    if limit_rows is not None and len(joined) > limit_rows:
        joined = joined.head(limit_rows).copy()
        capped = True

    geom_mismatch = int(
        (
            (joined["left_lon_bin"] != joined["right_lon_bin"])
            | (joined["left_lat_bin"] != joined["right_lat_bin"])
        ).sum()
    )
    lat_band_mismatch = int((joined["left_lat_band_10deg"] != joined["right_lat_band_10deg"]).sum())
    if geom_mismatch:
        # cell_id is f"1min_{lat_bin}_{lon_bin}" per spec §13.2 — a left/right
        # disagreement on lon_bin or lat_bin after joining on cell_id indicates
        # an upstream Step 04B violation of the deterministic cell_id formula.
        sample = joined[
            (joined["left_lon_bin"] != joined["right_lon_bin"])
            | (joined["left_lat_bin"] != joined["right_lat_bin"])
        ].head(5)[["cell_id", "left_lon_bin", "right_lon_bin", "left_lat_bin", "right_lat_bin"]]
        logger.error("%s: %d overlap rows have left/right lon_bin or lat_bin mismatch (first 5): %s",
                     pair_label, geom_mismatch, sample.to_dict("records"))
        raise ValueError(
            f"{pair_label}: {geom_mismatch} overlap rows violate the deterministic "
            f"cell_id geometry contract (§13.2); upstream Step 04B output is corrupted"
        )
    if lat_band_mismatch:
        logger.warning("%s: %d overlap rows have left/right lat_band_10deg mismatch", pair_label, lat_band_mismatch)

    out = pd.DataFrame(
        {
            "pair_label": pair_label,
            "left_branch": left_branch,
            "right_branch": right_branch,
            "cell_id": joined["cell_id"],
            "lon_bin": joined["left_lon_bin"],
            "lat_bin": joined["left_lat_bin"],
            "lon_center": joined["left_lon_center"],
            "lat_center": joined["left_lat_center"],
            "left_median_depth_m": joined["left_median_depth_m"],
            "right_median_depth_m": joined["right_median_depth_m"],
            "left_n_track_cells": joined["left_n_track_cells"],
            "right_n_track_cells": joined["right_n_track_cells"],
            "left_n_tracks": joined["left_n_tracks"],
            "right_n_tracks": joined["right_n_tracks"],
            "left_n_unique_triples_total": joined["left_n_unique_triples_total"],
            "right_n_unique_triples_total": joined["right_n_unique_triples_total"],
            "left_duplicate_ratio_cell": joined["left_duplicate_ratio_cell"],
            "right_duplicate_ratio_cell": joined["right_duplicate_ratio_cell"],
            "left_manual_review_any": joined["left_manual_review_any"],
            "right_manual_review_any": joined["right_manual_review_any"],
            "left_iqr_of_track_medians": joined["left_iqr_of_track_medians"],
            "right_iqr_of_track_medians": joined["right_iqr_of_track_medians"],
            "left_lat_band_10deg": joined["left_lat_band_10deg"],
            "right_lat_band_10deg": joined["right_lat_band_10deg"],
        }
    )
    out["residual_m"] = joined["residual_m"]
    out["abs_residual_m"] = out["residual_m"].abs()
    out["cross_analysis_version"] = CROSS_OVERLAP_VERSION

    # Exact residual self-check on sampled rows.
    sample = out.head(min(5000, len(out)))
    if not (sample["residual_m"] == (sample["left_median_depth_m"] - sample["right_median_depth_m"])).all():
        raise ValueError(f"{pair_label}: residual_m formula spot-check failed")

    out = coerce_cross_cell_dtypes(out)
    logger.info(
        "%s: overlap cells=%d retained=%d capped=%s geom_mismatch=%d lat_band_mismatch=%d",
        pair_label,
        n_total_overlap,
        len(out),
        capped,
        geom_mismatch,
        lat_band_mismatch,
    )
    meta = {
        "n_total_overlap": n_total_overlap,
        "capped": capped,
        "geom_mismatch": geom_mismatch,
        "lat_band_mismatch": lat_band_mismatch,
    }
    return out, meta


def summarize_pair(
    *,
    pair_label: str,
    left_branch: str,
    right_branch: str,
    pair_df: pd.DataFrame,
    n_left_cells_total: int,
    n_right_cells_total: int,
    runtime_seconds: float,
) -> dict:
    n_overlap = int(len(pair_df))
    return {
        "pair_label": pair_label,
        "left_branch": left_branch,
        "right_branch": right_branch,
        "n_left_cells_total": int(n_left_cells_total),
        "n_right_cells_total": int(n_right_cells_total),
        "n_overlap_cells": n_overlap,
        "overlap_share_of_left": float(n_overlap / n_left_cells_total) if n_left_cells_total else float("nan"),
        "overlap_share_of_right": float(n_overlap / n_right_cells_total) if n_right_cells_total else float("nan"),
        "residual_p01": safe_quantile(pair_df["residual_m"], 0.01),
        "residual_p05": safe_quantile(pair_df["residual_m"], 0.05),
        "residual_p25": safe_quantile(pair_df["residual_m"], 0.25),
        "residual_p50": safe_quantile(pair_df["residual_m"], 0.50),
        "residual_p75": safe_quantile(pair_df["residual_m"], 0.75),
        "residual_p95": safe_quantile(pair_df["residual_m"], 0.95),
        "residual_p99": safe_quantile(pair_df["residual_m"], 0.99),
        "abs_residual_p50": safe_quantile(pair_df["abs_residual_m"], 0.50),
        "abs_residual_p95": safe_quantile(pair_df["abs_residual_m"], 0.95),
        "abs_residual_p99": safe_quantile(pair_df["abs_residual_m"], 0.99),
        "rmse_pair_m": safe_rmse(pair_df["residual_m"]),
        "n_overlap_both_flagged": int((pair_df["left_manual_review_any"] & pair_df["right_manual_review_any"]).sum()),
        "n_overlap_either_flagged": int((pair_df["left_manual_review_any"] | pair_df["right_manual_review_any"]).sum()),
        "cross_analysis_version": CROSS_OVERLAP_VERSION,
        "runtime_seconds": float(runtime_seconds),
    }


def branch_build_breakdowns(all_internal: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict] = []
    for pair_label, pdf in all_internal.groupby("pair_label", sort=True):
        pdf = pdf.copy()
        pdf["manual_review_either"] = pdf["left_manual_review_any"] | pdf["right_manual_review_any"]
        pdf["dup_ratio_either"] = pdf[["left_duplicate_ratio_cell", "right_duplicate_ratio_cell"]].max(axis=1)

        for flag in (False, True):
            sub = pdf[pdf["manual_review_either"] == flag]
            rows.append(
                {
                    "breakdown_type": "manual_review_either",
                    "pair_label": pair_label,
                    "group_value": str(bool(flag)),
                    **summarize_distribution(sub),
                }
            )

        if pdf.empty:
            for label in CROSS_DUPLICATE_RATIO_BIN_LABELS:
                rows.append(
                    {
                        "breakdown_type": "dup_ratio_either_bin",
                        "pair_label": pair_label,
                        "group_value": label,
                        **summarize_distribution(pdf),
                    }
                )
        else:
            clipped = pdf["dup_ratio_either"].clip(lower=0.0, upper=1.0)
            bins = pd.cut(
                clipped,
                bins=DUPLICATE_RATIO_BINS,
                labels=CROSS_DUPLICATE_RATIO_BIN_LABELS,
                include_lowest=True,
                right=False,
            ).astype(object)
            bins[clipped >= 0.5] = "[0.5, 1.0]"
            for label in CROSS_DUPLICATE_RATIO_BIN_LABELS:
                sub = pdf[bins == label]
                rows.append(
                    {
                        "breakdown_type": "dup_ratio_either_bin",
                        "pair_label": pair_label,
                        "group_value": label,
                        **summarize_distribution(sub),
                    }
                )

        for band, sub in pdf.groupby("left_lat_band_10deg", dropna=False, sort=True):
            rows.append(
                {
                    "breakdown_type": "lat_band_10deg",
                    "pair_label": pair_label,
                    "group_value": str(int(band)) if pd.notna(band) else "NA",
                    **summarize_distribution(sub),
                }
            )

    out = pd.DataFrame(rows)
    return ensure_columns(out, CROSS_BREAKDOWN_COLUMNS)


def spot_check_pair_from_dataset(
    *,
    pair_label: str,
    left_branch: str,
    right_branch: str,
    pair_df: pd.DataFrame,
    run_label: str,
    logger: logging.Logger,
) -> dict[str, str | float]:
    row = pair_df.iloc[0]
    cell_id = str(row["cell_id"])

    def load_one(branch: str) -> pd.DataFrame:
        dataset = ds.dataset(str(branch_cells_dir(branch, DERIVED_DIR)), format="parquet", partitioning="hive")
        table = dataset.to_table(
            columns=["branch", "cell_id", "median_depth_m"],
            filter=(ds.field("cell_id") == cell_id),
        )
        return table.to_pandas()

    left = load_one(left_branch)
    right = load_one(right_branch)
    if len(left) != 1 or len(right) != 1:
        raise ValueError(
            f"{pair_label}: spot-check expected one row per side for {cell_id}; "
            f"got left={len(left)} right={len(right)}"
        )
    expected = float(left["median_depth_m"].iloc[0] - right["median_depth_m"].iloc[0])
    observed = float(row["residual_m"])
    if not np.isclose(expected, observed, rtol=0.0, atol=0.0):
        raise ValueError(
            f"{pair_label}: dataset spot-check failed for {cell_id}: expected {expected}, observed {observed}"
        )
    logger.info("%s: dataset spot-check OK on %s (residual_m=%.6f)", pair_label, cell_id, observed)
    return {"pair_label": pair_label, "cell_id": cell_id, "residual_m": observed, "status": "OK"}


def make_cross_check_table(pair_meta: dict[str, dict[str, int | bool]], run_label: str) -> pd.DataFrame:
    rows = []
    for pair_label in sorted(EXPECTED_PAIR_LABELS):
        observed_total = int(pair_meta[pair_label]["n_total_overlap"])
        estimate = AUDIT_OVERLAP_ESTIMATES[pair_label]
        deviation = float((observed_total - estimate) / estimate) if estimate else float("nan")
        rows.append(
            {
                "pair_label": pair_label,
                "observed_total_overlap": observed_total,
                "audit_estimate": estimate,
                "deviation_pct": deviation * 100.0,
                "gt_5pct_deviation": bool(abs(deviation) > 0.05) if np.isfinite(deviation) else True,
                "run_label_note": "full comparable" if run_label == "full" else "sample/test observed_total is pre-cap; output rows may be capped",
            }
        )
    return pd.DataFrame(rows)


def branch_existing_outputs(paths: dict[str, Path]) -> list[Path]:
    keys = ["cells_pq", "pair_summary_pq", "breakdowns_tsv", "report_md"]
    return [paths[k] for k in keys if paths[k].exists()]


def run_branch_overlap(args: argparse.Namespace) -> int:
    paths = cross_overlap_paths(args.run_label)
    logger = setup_logging(paths["log"], "ncei_cross_branch_overlap")
    t0 = datetime.now()

    logger.info("=" * 60)
    logger.info("10_cross_branch_overlap_audit.py START")
    logger.info("Args: %s", vars(args))
    logger.info("Cross-overlap analysis version: %s", CROSS_OVERLAP_VERSION)

    if args.run_label == "full" and not args.confirm_full:
        logger.error("ABORTED: --run-label=full requires --confirm-full")
        return 2
    if args.run_label == "full" and args.limit_rows_per_pair is not None:
        logger.warning("--limit-rows-per-pair is ignored in full mode")

    limit_rows = default_limit_for_run(args.run_label, args.limit_rows_per_pair)
    if limit_rows is not None:
        logger.info("Per-pair overlap cap: %d rows by cell_id lexicographic order", limit_rows)

    if not CELLS_MANIFEST.exists():
        logger.error("ABORTED: required Step 04B manifest not found: %s", CELLS_MANIFEST)
        return 2

    if not args.overwrite:
        exists = branch_existing_outputs(paths)
        if exists:
            logger.error("ABORTED: outputs exist; use --overwrite. Existing: %s", exists)
            return 2

    try:
        cells_manifest = pd.read_parquet(CELLS_MANIFEST)
    except Exception as exc:  # noqa: BLE001 - pipeline stage top-level guard
        logger.exception("ABORTED loading Step 04B manifest: %r", exc)
        return 1

    try:
        logger.info("Loaded Step 04B cells manifest: %d rows x %d cols", len(cells_manifest), len(cells_manifest.columns))
        branches = select_branches(cells_manifest)
        branch_totals = {branch: branch_cell_total(cells_manifest, branch, DERIVED_DIR) for branch in branches}

        logger.info("Branch cell totals from manifest/dataset: %s", branch_totals)

        pair_labels = {label for label, _, _ in PAIR_SPECS}
        if pair_labels != EXPECTED_PAIR_LABELS:
            raise ValueError(f"pair label set drift: expected {EXPECTED_PAIR_LABELS}, got {pair_labels}")
        logger.info("Pair-label assertion OK: %s", sorted(pair_labels))

        branch_cells: dict[str, pd.DataFrame] = {}
        for branch in branches:
            branch_cells[branch] = read_branch_cells(branch, logger, DERIVED_DIR)

        pair_frames: list[pd.DataFrame] = []
        summary_rows: list[dict] = []
        pair_meta: dict[str, dict[str, int | bool]] = {}
        spot_checks: list[dict[str, str | float]] = []

        for pair_label, left_branch, right_branch in PAIR_SPECS:
            pair_t0 = datetime.now()
            logger.info("--- Pair %s: %s x %s ---", pair_label, left_branch, right_branch)
            pair_df, meta = make_pair_overlap(
                pair_label=pair_label,
                left_branch=left_branch,
                right_branch=right_branch,
                left_cells=branch_cells[left_branch],
                right_cells=branch_cells[right_branch],
                limit_rows=limit_rows,
                logger=logger,
            )
            pair_elapsed = (datetime.now() - pair_t0).total_seconds()
            summary_rows.append(
                summarize_pair(
                    pair_label=pair_label,
                    left_branch=left_branch,
                    right_branch=right_branch,
                    pair_df=pair_df,
                    n_left_cells_total=branch_totals[left_branch],
                    n_right_cells_total=branch_totals[right_branch],
                    runtime_seconds=pair_elapsed,
                )
            )
            pair_meta[pair_label] = meta
            spot_checks.append(
                spot_check_pair_from_dataset(
                    pair_label=pair_label,
                    left_branch=left_branch,
                    right_branch=right_branch,
                    pair_df=pair_df,
                    run_label=args.run_label,
                    logger=logger,
                )
            )
            pair_frames.append(pair_df)

        if len(pair_frames) != 3:
            raise ValueError(f"expected 3 pair frames, got {len(pair_frames)}")
        if any(frame.empty for frame in pair_frames):
            empty_labels = [str(frame["pair_label"].iloc[0]) if "pair_label" in frame and len(frame) else "unknown" for frame in pair_frames if frame.empty]
            raise ValueError(f"at least one pair is empty: {empty_labels}")

        all_internal = pd.concat(pair_frames, ignore_index=True, copy=False)
        observed_pair_labels = set(all_internal["pair_label"].astype(str).unique())
        if observed_pair_labels != EXPECTED_PAIR_LABELS:
            raise ValueError(f"output pair labels drift: expected {EXPECTED_PAIR_LABELS}, got {observed_pair_labels}")
        logger.info("Output pair-label assertion OK: %s", sorted(observed_pair_labels))

        all_public = ensure_columns(all_internal, CROSS_CELL_COLUMNS)
        summary = pd.DataFrame(summary_rows)
        summary = ensure_columns(summary, PAIR_SUMMARY_COLUMNS).sort_values("pair_label").reset_index(drop=True)
        breakdowns = branch_build_breakdowns(all_internal)

        elapsed_s = (datetime.now() - t0).total_seconds()
        cross_checks = make_cross_check_table(pair_meta, args.run_label)
        report_text = branch_make_report(
            run_label=args.run_label,
            elapsed_s=elapsed_s,
            pair_summary=summary,
            breakdowns=breakdowns,
            all_internal=all_internal,
            cross_checks=cross_checks,
            pair_meta=pair_meta,
            spot_checks=spot_checks,
            paths=paths,
        )

        total_rows = int(len(all_public))
        if total_rows > STREAMING_ROW_THRESHOLD:
            logger.info(
                "Writing cross-overlap cells with ParquetWriter streaming path (%d rows > %d)",
                total_rows,
                STREAMING_ROW_THRESHOLD,
            )
            public_frames = [ensure_columns(frame, CROSS_CELL_COLUMNS) for frame in pair_frames]
            atomic_write_parquet_frames(public_frames, paths["cells_pq"], CROSS_CELL_COLUMNS)
        else:
            atomic_write_parquet(all_public, paths["cells_pq"])
        atomic_write_parquet(summary, paths["pair_summary_pq"])
        atomic_write_tsv(breakdowns, paths["breakdowns_tsv"])
        atomic_write_text(report_text, paths["report_md"])

        bad_deviations = cross_checks[cross_checks["gt_5pct_deviation"]]
        if len(bad_deviations):
            logger.warning(
                "Observed overlap counts deviate >5%% from audit estimates: %s",
                bad_deviations[["pair_label", "observed_total_overlap", "audit_estimate", "deviation_pct"]].to_dict("records"),
            )
        else:
            logger.info("Observed overlap counts are within 5%% of Step 04 audit estimates")

        logger.info("Wrote %s (%d rows)", paths["cells_pq"], total_rows)
        logger.info("Wrote %s (%d rows)", paths["pair_summary_pq"], len(summary))
        logger.info("Wrote %s (%d rows)", paths["breakdowns_tsv"], len(breakdowns))
        logger.info("Wrote %s", paths["report_md"])
        logger.info("Elapsed: %.1fs", elapsed_s)
        logger.info("10_cross_branch_overlap_audit.py DONE")

        print("Cross-overlap rows by pair:", all_public["pair_label"].value_counts().sort_index().to_dict())
        print("Observed total overlaps before caps:", {k: int(v["n_total_overlap"]) for k, v in pair_meta.items()})
        print(f"Cross-overlap cells: {paths['cells_pq']}")
        print(f"Pair summary:        {paths['pair_summary_pq']}")
        print(f"Breakdowns:          {paths['breakdowns_tsv']}")
        print(f"Report:              {paths['report_md']}")
        return 0

    except Exception as exc:  # noqa: BLE001 - pipeline stage top-level guard
        logger.exception("ABORTED with error: %r", exc)
        return 1
