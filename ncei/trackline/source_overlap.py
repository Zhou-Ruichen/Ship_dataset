"""Compare file cells with their within-branch cell medians."""

from __future__ import annotations

import argparse
import logging
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from _common.file_io import atomic_write_parquet, atomic_write_text, atomic_write_tsv
from _common.overlap_residuals import (
    mad_raw,
    residuals_to_cell_reference,
    safe_quantile,
    safe_rmse,
)
from _common.script_utils import ensure_columns, setup_logging

from .overlap_io import (
    CELLS_MANIFEST,
    DERIVED_DIR,
    DOCS_DIR,
    DUPLICATE_RATIO_BINS,
    LOG_DIR,
    MANIFEST_DIR,
    OVERLAP_VERSION,
    branch_cell_total,
    coerce_common_dtypes,
    read_branch_overlap_cells,
    read_selected_file_cells,
    select_branches,
)
from .overlap_report import source_make_report
from .quality_inputs import BRANCHES
from .run_labels import suffix_for_run

FILE_CELLS_MANIFEST = MANIFEST_DIR / "file_cells_1min_manifest.parquet"


RESIDUAL_COLUMNS = [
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
    "track_cell_median_depth_m",
    "branch_cell_median_depth_m",
    "branch_cell_n_track_cells",
    "branch_cell_duplicate_ratio_cell",
    "branch_cell_manual_review_any",
    "residual_m",
    "abs_residual_m",
    "analysis_version",
]


TRACK_SUMMARY_COLUMNS = [
    "branch",
    "track_id",
    "source_type",
    "source_completeness",
    "instrument_class_pred",
    "manual_review_flag",
    "manual_review_reasons",
    "n_overlap_cells",
    "n_unique_triples_total",
    "median_residual_m",
    "mean_residual_m",
    "mad_residual_m",
    "iqr_residual_m",
    "rmse_residual_m",
    "p95_abs_residual_m",
    "max_abs_residual_m",
    "duplicate_ratio_summary",
    "manual_review_cell_share",
    "analysis_version",
]


BRANCH_SUMMARY_COLUMNS = [
    "branch",
    "n_branch_cells_total",
    "n_overlap_cells",
    "overlap_share",
    "n_overlap_track_cell_rows",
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
    "rmse_residual_m_branch",
    "analysis_version",
    "runtime_seconds",
]


MANUAL_REVIEW_SUMMARY_COLUMNS = [
    "branch",
    "manual_review_flag",
    "n_track_cells",
    "n_overlap_rows",
    "residual_p50",
    "abs_residual_p50",
    "abs_residual_p95",
    "abs_residual_p99",
    "rmse",
]


SOURCE_BREAKDOWN_COLUMNS = [
    "breakdown_type",
    "branch",
    "group_value",
    "n_track_cells",
    "n_overlap_rows",
    "residual_p50",
    "abs_residual_p50",
    "abs_residual_p95",
    "abs_residual_p99",
    "rmse",
]


SOURCE_DUPLICATE_RATIO_BIN_LABELS = ["[0,0.01)", "[0.01,0.1)", "[0.1,0.5)", "[0.5,1.0]"]


FALLBACK_REVIEW_REASON = "step03b_flag"


def source_overlap_dir(run_label: str) -> Path:
    return DERIVED_DIR / f"overlap_bias_1min{suffix_for_run(run_label)}"


def source_overlap_paths(run_label: str) -> dict[str, Path]:
    suffix = suffix_for_run(run_label)
    out_dir = source_overlap_dir(run_label)
    return {
        "out_dir": out_dir,
        "residuals_pq": out_dir / "source_specific_overlap_residuals.parquet",
        "track_summary_pq": out_dir / "track_bias_summary.parquet",
        "branch_summary_pq": out_dir / "branch_overlap_summary.parquet",
        "breakdowns_tsv": out_dir / "branch_overlap_breakdowns.tsv",
        "manual_review_tsv": out_dir / "manual_review_overlap_summary.tsv",
        "report_md": DOCS_DIR / f"step05a_source_specific_overlap_bias_report{suffix}.md",
        "log": LOG_DIR / f"09_source_specific_overlap_residuals{suffix}.log",
    }


def summarize_residual_distribution(sub: pd.DataFrame) -> dict[str, float | int]:
    if sub.empty:
        return {
            "n_track_cells": 0,
            "n_overlap_rows": 0,
            "residual_p50": float("nan"),
            "abs_residual_p50": float("nan"),
            "abs_residual_p95": float("nan"),
            "abs_residual_p99": float("nan"),
            "rmse": float("nan"),
        }
    return {
        "n_track_cells": int(len(sub)),
        "n_overlap_rows": int(len(sub)),
        "residual_p50": safe_quantile(sub["residual_m"], 0.50),
        "abs_residual_p50": safe_quantile(sub["abs_residual_m"], 0.50),
        "abs_residual_p95": safe_quantile(sub["abs_residual_m"], 0.95),
        "abs_residual_p99": safe_quantile(sub["abs_residual_m"], 0.99),
        "rmse": safe_rmse(sub["residual_m"]),
    }


def select_file_cell_manifest_rows(
    manifest: pd.DataFrame,
    *,
    run_label: str,
    limit_files_per_branch: int | None,
    logger: logging.Logger,
) -> pd.DataFrame:
    missing = {"branch", "track_id", "output_path"} - set(manifest.columns)
    if missing:
        raise ValueError(f"file-cell manifest missing required columns: {sorted(missing)}")

    work = manifest[manifest["branch"].isin(BRANCHES)].copy()
    work = work.sort_values(["branch", "track_id", "output_path"]).reset_index(drop=True)
    if run_label == "full":
        return work

    if limit_files_per_branch is not None and limit_files_per_branch <= 0:
        raise ValueError("--limit-files-per-branch must be positive when provided")
    default_limit = 50 if run_label == "sample" else 100
    n_take = limit_files_per_branch if limit_files_per_branch is not None else default_limit

    parts: list[pd.DataFrame] = []
    for branch in BRANCHES:
        pool = work[work["branch"] == branch]
        if branch == "regional_mrar":
            parts.append(pool)
        else:
            parts.append(pool.head(min(n_take, len(pool))))
    selected = pd.concat(parts, ignore_index=True) if parts else work.head(0).copy()
    logger.info(
        "%s workload selected with limit_files_per_branch=%s: %s",
        run_label,
        n_take,
        selected["branch"].value_counts().to_dict(),
    )
    return selected


def make_branch_residuals(
    branch: str,
    file_cells: pd.DataFrame,
    branch_cells: pd.DataFrame,
    logger: logging.Logger,
) -> pd.DataFrame:
    if branch_cells.empty or file_cells.empty:
        return pd.DataFrame(columns=RESIDUAL_COLUMNS)

    left = file_cells.rename(columns={"median_depth_m": "track_cell_median_depth_m"})
    join_cols = ["branch", "cell_id", "lon_bin", "lat_bin"]
    right_cols = [
        "branch",
        "cell_id",
        "lon_bin",
        "lat_bin",
        "branch_cell_median_depth_m",
        "branch_cell_n_track_cells",
        "branch_cell_duplicate_ratio_cell",
        "branch_cell_manual_review_any",
    ]
    joined = residuals_to_cell_reference(
        left, branch_cells[right_cols], "track_cell_median_depth_m", "branch_cell_median_depth_m",
        cell_cols=join_cols, how="inner", validate="many_to_one", residual_col="residual_m",
    )

    if joined.empty:
        logger.warning("%s: no residual rows after join", branch)
        return pd.DataFrame(columns=RESIDUAL_COLUMNS)

    branch_values = sorted(joined["branch"].astype(str).unique().tolist())
    if branch_values != [branch]:
        raise ValueError(f"{branch}: cross-branch rows after residual join: {branch_values}")
    if (pd.to_numeric(joined["branch_cell_n_track_cells"], errors="coerce") < 2).any():
        raise ValueError(f"{branch}: single-track cells entered residual analysis")

    joined["abs_residual_m"] = joined["residual_m"].abs()
    joined["analysis_version"] = OVERLAP_VERSION

    # Use branch-cell geometry in the final output to make the right side
    # of the join visibly authoritative after validating bins/cell_id.
    geom_cols = ["branch", "cell_id", "lon_bin", "lat_bin", "lon_center", "lat_center"]
    branch_geom = branch_cells[geom_cols].drop_duplicates(["branch", "cell_id", "lon_bin", "lat_bin"])
    joined = joined.drop(columns=["lon_center", "lat_center"]).merge(
        branch_geom,
        on=["branch", "cell_id", "lon_bin", "lat_bin"],
        how="left",
        validate="many_to_one",
    )

    joined = coerce_common_dtypes(joined)
    joined = joined[RESIDUAL_COLUMNS].sort_values(["branch", "cell_id", "track_id"]).reset_index(drop=True)

    # Exact spot-check requested by the brief. residual_m was assigned by
    # the same subtraction, so equality should be bit-exact for sampled rows.
    sample = joined.head(min(1000, len(joined)))
    if not (sample["residual_m"] == (sample["track_cell_median_depth_m"] - sample["branch_cell_median_depth_m"])).all():
        raise ValueError(f"{branch}: residual_m spot-check failed")
    logger.info(
        "%s: residual join produced %d rows; residual spot-check OK; single-track-cell leakage=0",
        branch,
        len(joined),
    )
    return joined


def summarize_tracks(residuals: pd.DataFrame) -> pd.DataFrame:
    if residuals.empty:
        return pd.DataFrame(columns=TRACK_SUMMARY_COLUMNS)

    rows: list[dict] = []
    group_cols = ["branch", "track_id", "source_type", "source_completeness", "instrument_class_pred"]
    for keys, sub in residuals.groupby(group_cols, sort=True):
        branch, track_id, source_type, source_completeness, instrument_class_pred = keys
        med = float(sub["residual_m"].median())
        q75 = safe_quantile(sub["residual_m"], 0.75)
        q25 = safe_quantile(sub["residual_m"], 0.25)
        n_points = float(pd.to_numeric(sub["n_points_pass"], errors="coerce").sum())
        n_unique = float(pd.to_numeric(sub["n_unique_triples"], errors="coerce").sum())
        manual_flag = bool(sub["manual_review_flag"].any())
        rows.append(
            {
                "branch": branch,
                "track_id": track_id,
                "source_type": source_type,
                "source_completeness": source_completeness,
                "instrument_class_pred": instrument_class_pred,
                "manual_review_flag": manual_flag,
                "manual_review_reasons": FALLBACK_REVIEW_REASON if manual_flag else "",
                "n_overlap_cells": int(sub[["branch", "cell_id"]].drop_duplicates().shape[0]),
                "n_unique_triples_total": int(n_unique),
                "median_residual_m": med,
                "mean_residual_m": float(sub["residual_m"].mean()),
                "mad_residual_m": mad_raw(sub["residual_m"]),
                "iqr_residual_m": float(q75 - q25) if np.isfinite(q75) and np.isfinite(q25) else float("nan"),
                "rmse_residual_m": safe_rmse(sub["residual_m"]),
                "p95_abs_residual_m": safe_quantile(sub["abs_residual_m"], 0.95),
                "max_abs_residual_m": float(sub["abs_residual_m"].max()),
                "duplicate_ratio_summary": float(1.0 - n_unique / n_points) if n_points > 0 else float("nan"),
                "manual_review_cell_share": float(sub["branch_cell_manual_review_any"].mean()) if len(sub) else float("nan"),
                "analysis_version": OVERLAP_VERSION,
            }
        )
    out = pd.DataFrame(rows)
    return out[TRACK_SUMMARY_COLUMNS].sort_values(["branch", "p95_abs_residual_m"], ascending=[True, False]).reset_index(drop=True)


def summarize_branch(
    branch: str,
    residuals: pd.DataFrame,
    *,
    n_branch_cells_total: int,
    n_overlap_cells: int,
    runtime_seconds: float,
) -> dict:
    overlap_share = float(n_overlap_cells / n_branch_cells_total) if n_branch_cells_total else float("nan")
    row = {
        "branch": branch,
        "n_branch_cells_total": int(n_branch_cells_total),
        "n_overlap_cells": int(n_overlap_cells),
        "overlap_share": overlap_share,
        "n_overlap_track_cell_rows": int(len(residuals)),
        "residual_p01": safe_quantile(residuals["residual_m"] if not residuals.empty else pd.Series(dtype=float), 0.01),
        "residual_p05": safe_quantile(residuals["residual_m"] if not residuals.empty else pd.Series(dtype=float), 0.05),
        "residual_p25": safe_quantile(residuals["residual_m"] if not residuals.empty else pd.Series(dtype=float), 0.25),
        "residual_p50": safe_quantile(residuals["residual_m"] if not residuals.empty else pd.Series(dtype=float), 0.50),
        "residual_p75": safe_quantile(residuals["residual_m"] if not residuals.empty else pd.Series(dtype=float), 0.75),
        "residual_p95": safe_quantile(residuals["residual_m"] if not residuals.empty else pd.Series(dtype=float), 0.95),
        "residual_p99": safe_quantile(residuals["residual_m"] if not residuals.empty else pd.Series(dtype=float), 0.99),
        "abs_residual_p50": safe_quantile(residuals["abs_residual_m"] if not residuals.empty else pd.Series(dtype=float), 0.50),
        "abs_residual_p95": safe_quantile(residuals["abs_residual_m"] if not residuals.empty else pd.Series(dtype=float), 0.95),
        "abs_residual_p99": safe_quantile(residuals["abs_residual_m"] if not residuals.empty else pd.Series(dtype=float), 0.99),
        "rmse_residual_m_branch": safe_rmse(residuals["residual_m"] if not residuals.empty else pd.Series(dtype=float)),
        "analysis_version": OVERLAP_VERSION,
        "runtime_seconds": float(runtime_seconds),
    }
    return row


def source_build_breakdowns(residuals: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    manual_rows: list[dict] = []
    breakdown_rows: list[dict] = []

    for branch in BRANCHES:
        bdf = residuals[residuals["branch"] == branch]

        for flag in (False, True):
            sub = bdf[bdf["manual_review_flag"] == flag]
            stats = summarize_residual_distribution(sub)
            row = {"branch": branch, "manual_review_flag": bool(flag), **stats}
            manual_rows.append(row)
            breakdown_rows.append(
                {
                    "breakdown_type": "manual_review_flag",
                    "branch": branch,
                    "group_value": str(bool(flag)),
                    **stats,
                }
            )

        for source_type, sub in bdf.groupby("source_type", dropna=False, sort=True):
            breakdown_rows.append(
                {
                    "breakdown_type": "source_type",
                    "branch": branch,
                    "group_value": str(source_type),
                    **summarize_residual_distribution(sub),
                }
            )

        if bdf.empty:
            for label in SOURCE_DUPLICATE_RATIO_BIN_LABELS:
                breakdown_rows.append(
                    {
                        "breakdown_type": "duplicate_ratio_cell_bin",
                        "branch": branch,
                        "group_value": label,
                        **summarize_residual_distribution(bdf),
                    }
                )
        else:
            bins = pd.cut(
                bdf["branch_cell_duplicate_ratio_cell"].clip(lower=0.0, upper=1.0),
                bins=DUPLICATE_RATIO_BINS,
                labels=SOURCE_DUPLICATE_RATIO_BIN_LABELS,
                include_lowest=True,
                right=False,
            )
            # Include the right edge value 1.0 in the last bin.
            bins = bins.astype(object)
            bins[bdf["branch_cell_duplicate_ratio_cell"] >= 0.5] = "[0.5,1.0]"
            for label in SOURCE_DUPLICATE_RATIO_BIN_LABELS:
                sub = bdf[bins == label]
                breakdown_rows.append(
                    {
                        "breakdown_type": "duplicate_ratio_cell_bin",
                        "branch": branch,
                        "group_value": label,
                        **summarize_residual_distribution(sub),
                    }
                )

    manual_df = pd.DataFrame(manual_rows)
    for col in MANUAL_REVIEW_SUMMARY_COLUMNS:
        if col not in manual_df.columns:
            manual_df[col] = pd.NA
    manual_df = manual_df[MANUAL_REVIEW_SUMMARY_COLUMNS]

    breakdown_df = pd.DataFrame(breakdown_rows)
    for col in SOURCE_BREAKDOWN_COLUMNS:
        if col not in breakdown_df.columns:
            breakdown_df[col] = pd.NA
    breakdown_df = breakdown_df[SOURCE_BREAKDOWN_COLUMNS]
    return manual_df, breakdown_df


def source_existing_outputs(paths: dict[str, Path]) -> list[Path]:
    keys = [
        "residuals_pq",
        "track_summary_pq",
        "branch_summary_pq",
        "breakdowns_tsv",
        "manual_review_tsv",
        "report_md",
    ]
    return [paths[k] for k in keys if paths[k].exists()]


def run_source_overlap(args: argparse.Namespace) -> int:
    paths = source_overlap_paths(args.run_label)
    logger = setup_logging(paths["log"], "ncei_overlap_residuals")
    t0 = datetime.now()

    logger.info("=" * 60)
    logger.info("09_source_specific_overlap_residuals.py START")
    logger.info("Args: %s", vars(args))
    logger.info("Overlap analysis version: %s", OVERLAP_VERSION)

    if args.run_label == "full" and not args.confirm_full:
        logger.error("ABORTED: --run-label=full requires --confirm-full")
        return 2
    if args.run_label == "full" and args.limit_files_per_branch is not None:
        logger.warning("--limit-files-per-branch is ignored in full mode")

    for input_path in (FILE_CELLS_MANIFEST, CELLS_MANIFEST):
        if not input_path.exists():
            logger.error("ABORTED: required input manifest not found: %s", input_path)
            return 2

    if not args.overwrite:
        exists = source_existing_outputs(paths)
        if exists:
            logger.error("ABORTED: outputs exist; use --overwrite. Existing: %s", exists)
            return 2

    try:
        file_manifest = pd.read_parquet(FILE_CELLS_MANIFEST)
        cells_manifest = pd.read_parquet(CELLS_MANIFEST)
        logger.info("Loaded file-cell manifest: %d rows x %d cols", len(file_manifest), len(file_manifest.columns))
        logger.info("Loaded branch-cell manifest: %d rows x %d cols", len(cells_manifest), len(cells_manifest.columns))

        work = select_file_cell_manifest_rows(
            file_manifest,
            run_label=args.run_label,
            limit_files_per_branch=args.limit_files_per_branch,
            logger=logger,
        )
        branches = select_branches(cells_manifest)
        input_counts = {branch: int((work["branch"] == branch).sum()) for branch in branches}
        logger.info("Selected Step 04A file-cell inputs by branch: %s", input_counts)

        residual_frames: list[pd.DataFrame] = []
        branch_summary_rows: list[dict] = []

        for branch in branches:
            branch_t0 = datetime.now()
            logger.info("--- Branch %s ---", branch)
            branch_cells = read_branch_overlap_cells(branch, logger, DERIVED_DIR)
            n_branch_cells_total = branch_cell_total(cells_manifest, branch, DERIVED_DIR)
            n_overlap_cells = int(len(branch_cells))

            branch_work = work[work["branch"] == branch].reset_index(drop=True)
            if branch_work.empty:
                logger.warning("%s: no Step 04A file-cell inputs selected", branch)
                branch_residuals = pd.DataFrame(columns=RESIDUAL_COLUMNS)
            elif branch_cells.empty:
                logger.warning("%s: no overlap cells in Step 04B output", branch)
                branch_residuals = pd.DataFrame(columns=RESIDUAL_COLUMNS)
            else:
                overlap_cell_ids = set(branch_cells["cell_id"].astype(str).tolist())
                file_cells = read_selected_file_cells(branch, branch_work, overlap_cell_ids, logger)
                logger.info("%s: retained %d Step 04A file-cell rows in overlap cells", branch, len(file_cells))
                branch_residuals = make_branch_residuals(branch, file_cells, branch_cells, logger)

            branch_elapsed = (datetime.now() - branch_t0).total_seconds()
            branch_summary_rows.append(
                summarize_branch(
                    branch,
                    branch_residuals,
                    n_branch_cells_total=n_branch_cells_total,
                    n_overlap_cells=n_overlap_cells,
                    runtime_seconds=branch_elapsed,
                )
            )
            residual_frames.append(branch_residuals)
            logger.info(
                "%s summary: n_branch_cells_total=%d n_overlap_cells=%d residual_rows=%d elapsed=%.1fs",
                branch,
                n_branch_cells_total,
                n_overlap_cells,
                len(branch_residuals),
                branch_elapsed,
            )

        residuals = pd.concat(residual_frames, ignore_index=True, copy=False) if residual_frames else pd.DataFrame(columns=RESIDUAL_COLUMNS)
        residuals = ensure_columns(residuals, RESIDUAL_COLUMNS)

        if len(residuals):
            # Global guardrails after concatenation; still no cross-branch product
            # is written beyond descriptive branch-keyed rows.
            if (pd.to_numeric(residuals["branch_cell_n_track_cells"], errors="coerce") < 2).any():
                raise ValueError("single-track cells entered residual analysis")
            residual_formula_ok = (
                residuals.head(min(5000, len(residuals)))["residual_m"]
                == (
                    residuals.head(min(5000, len(residuals)))["track_cell_median_depth_m"]
                    - residuals.head(min(5000, len(residuals)))["branch_cell_median_depth_m"]
                )
            ).all()
            if not residual_formula_ok:
                raise ValueError("global residual formula spot-check failed")
            logger.info("Global guardrails OK: 0 single-track cells; residual formula spot-check passed")

        track_summary = summarize_tracks(residuals)
        track_summary = ensure_columns(track_summary, TRACK_SUMMARY_COLUMNS)

        branch_summary = pd.DataFrame(branch_summary_rows)
        branch_summary = ensure_columns(branch_summary, BRANCH_SUMMARY_COLUMNS)
        branch_summary = branch_summary.sort_values("branch").reset_index(drop=True)

        manual_review_summary, breakdowns = source_build_breakdowns(residuals)
        manual_review_summary = ensure_columns(manual_review_summary, MANUAL_REVIEW_SUMMARY_COLUMNS)
        breakdowns = ensure_columns(breakdowns, SOURCE_BREAKDOWN_COLUMNS)

        elapsed_s = (datetime.now() - t0).total_seconds()
        report_text = source_make_report(
            run_label=args.run_label,
            elapsed_s=elapsed_s,
            branch_summary=branch_summary,
            track_summary=track_summary,
            breakdowns=breakdowns,
            manual_review_summary=manual_review_summary,
            paths=paths,
            input_counts=input_counts,
        )

        atomic_write_parquet(residuals, paths["residuals_pq"])
        atomic_write_parquet(track_summary, paths["track_summary_pq"])
        atomic_write_parquet(branch_summary, paths["branch_summary_pq"])
        atomic_write_tsv(breakdowns, paths["breakdowns_tsv"])
        atomic_write_tsv(manual_review_summary, paths["manual_review_tsv"])
        atomic_write_text(report_text, paths["report_md"])

        logger.info("Wrote %s (%d rows)", paths["residuals_pq"], len(residuals))
        logger.info("Wrote %s (%d rows)", paths["track_summary_pq"], len(track_summary))
        logger.info("Wrote %s (%d rows)", paths["branch_summary_pq"], len(branch_summary))
        logger.info("Wrote %s (%d rows)", paths["breakdowns_tsv"], len(breakdowns))
        logger.info("Wrote %s (%d rows)", paths["manual_review_tsv"], len(manual_review_summary))
        logger.info("Wrote %s", paths["report_md"])
        logger.info("Elapsed: %.1fs", elapsed_s)
        logger.info("09_source_specific_overlap_residuals.py DONE")

        print("Selected file-cell inputs by branch:", input_counts)
        print("Residual rows by branch:", residuals["branch"].value_counts().to_dict() if len(residuals) else {})
        print(f"Residuals: {paths['residuals_pq']}")
        print(f"Track summary: {paths['track_summary_pq']}")
        print(f"Branch summary: {paths['branch_summary_pq']}")
        print(f"Report: {paths['report_md']}")
        return 0

    except Exception as exc:  # noqa: BLE001 - pipeline stage top-level guard
        logger.exception("ABORTED with error: %r", exc)
        return 1
