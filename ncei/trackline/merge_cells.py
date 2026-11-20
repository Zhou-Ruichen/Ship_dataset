#!/usr/bin/env python3
"""
08_merge_branch_cells_1min.py

Step 04B — Source-specific global 1-arcmin cell merge for the NCEI
branches (singlebeam, multibeam_ncei, regional_mrar).

This stage consumes the Step 04A per-file/per-track cell manifest and
merges per-file-cell rows into branch-specific global cell datasets. It
never combines branches, never creates validation cells, never defines
A/B/C tiers, and never pools point-level rows. The depth rule is the
contractual file-balanced median from the backend spec: per global cell,
`median_depth_m = median(per_file_cell.median_depth_m)`.

Inputs (read-only):
  - ncei/manifests/file_cells_1min_manifest.parquet
  - per-file-cell parquets referenced by that manifest's `output_path`

Outputs (full mode):
  - ncei/derived/singlebeam/cells_1min/
  - ncei/derived/multibeam/cells_1min/
  - ncei/derived/regional_mrar/cells_1min/
  - ncei/manifests/cells_1min_manifest.parquet
  - ncei/docs/step04b_cells_1min_merge_report.md
  - ncei/output/logs/08_merge_branch_cells_1min.log

For run-label safety, sample/test100 runs use suffixed dataset roots and
manifest/report/log filenames (`*_sample`, `*_test100`) so exploratory
runs cannot clobber production Step 04B outputs. Full mode writes the
canonical paths and requires `--confirm-full`.

Usage:
    python -m ncei.trackline merge-cells --help
    python -m ncei.trackline merge-cells --run-label sample --overwrite
    python -m ncei.trackline merge-cells --run-label test100 --overwrite
    python -m ncei.trackline merge-cells --run-label full --confirm-full --overwrite

Always run from repo root (`/mnt/data2/00-Data/ship`) per the project's
"run from repo root" convention.
"""

from __future__ import annotations

import logging

import argparse
import shutil
from datetime import datetime
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.dataset as ds

SCRIPT_DIR = Path(__file__).parent.resolve()
ROOT_DIR = SCRIPT_DIR.parent          # ncei/
REPO_ROOT = ROOT_DIR.parent           # ship/

from .quality_inputs import read_parquet_schema, repo_path
from .run_labels import suffix_for_run

from _common.file_io import atomic_write_parquet, atomic_write_text
from _common.script_utils import setup_logging
from .merge_cells_report import make_report
from .branch_cell_statistics import (
    FALLBACK_REVIEW_REASON,
    MERGE_VERSION,
    MRAR_SOURCE_TYPE_VALUES,
    OUTPUT_COLUMNS_WITH_PARTITION,
    merge_branch,
)

MANIFEST_DIR = ROOT_DIR / "manifests"
DOCS_DIR = ROOT_DIR / "docs"
LOG_DIR = ROOT_DIR / "output" / "logs"

INPUT_MANIFEST = MANIFEST_DIR / "file_cells_1min_manifest.parquet"

DERIVED_SB = ROOT_DIR / "derived" / "singlebeam"
DERIVED_MB = ROOT_DIR / "derived" / "multibeam"
DERIVED_REG = ROOT_DIR / "derived" / "regional_mrar"

VALID_RUN_LABELS = ("sample", "test100", "full")

# Branch names are the Step 04A / spec §13 names. Output directory names
# intentionally use `multibeam/` for the NCEI multibeam branch, matching
# the existing derived layout.
BRANCHES = ("singlebeam", "multibeam_ncei", "regional_mrar")
BRANCH_OUTPUT_BASES = {
    "singlebeam": DERIVED_SB,
    "multibeam_ncei": DERIVED_MB,
    "regional_mrar": DERIVED_REG,
}

# Full-mode manifest row counts from spec §13.6 / Step 04A report.
EXPECTED_FULL_INPUTS = {
    "singlebeam": 5_365,
    "multibeam_ncei": 17,
    "regional_mrar": 3,
}

# Per-file-cell columns required from Step 04A parquets.

# Final user-facing schema order from the brief. The partition key
# `lat_band_10deg` is appended for dataset writing.

MANIFEST_COLUMNS = [
    "branch",
    "n_cells_total",
    "n_track_cells_total",
    "n_tracks_total",
    "n_points_pass_grand_total",
    "n_unique_triples_grand_total",
    "n_lat_bands_occupied",
    "n_manual_review_cells",
    "manual_review_cell_share",
    "runtime_seconds",
    "merge_version",
]

# If future Step 04A outputs carry a reason column, use it. Current
# Step 04A outputs carry only `manual_review_flag`, so the fallback is
# expected today.
MANUAL_REVIEW_REASON_CANDIDATES = [
    "manual_review_reason",
    "manual_review_reasons",
    "review_reason",
    "review_reasons",
    "classification_review",
    "classification_review_reason",
]


# ---------------------------------------------------------------------------
# Paths / atomic writes / logging
# ---------------------------------------------------------------------------
def cells_output_dir(branch: str, run_label: str) -> Path:
    """Return the branch-specific Step 04B dataset root.

    Full mode writes canonical `cells_1min/`. Non-full runs use suffixed
    roots for run-label safety.
    """
    suffix = suffix_for_run(run_label)
    return BRANCH_OUTPUT_BASES[branch] / f"cells_1min{suffix}"


def get_output_paths(run_label: str) -> dict[str, Path]:
    suffix = suffix_for_run(run_label)
    return {
        "manifest_pq": MANIFEST_DIR / f"cells_1min_manifest{suffix}.parquet",
        "report_md": DOCS_DIR / f"step04b_cells_1min_merge_report{suffix}.md",
        "log": LOG_DIR / f"08_merge_branch_cells_1min{suffix}.log",
    }


# ---------------------------------------------------------------------------
# Input inspection / selection
# ---------------------------------------------------------------------------
def find_manual_review_reason_column(paths: Iterable[Path], logger: logging.Logger) -> str | None:
    """Inspect a small set of per-file-cell parquets for a reason column."""
    inspected = 0
    for path in paths:
        if not path.exists():
            continue
        inspected += 1
        names = read_parquet_schema(path)
        for col in MANUAL_REVIEW_REASON_CANDIDATES:
            if col in names:
                logger.info("manual_review reason column detected: %s (from %s)", col, path)
                return col
        if inspected >= 12:
            break
    logger.info(
        "No per-file-cell manual-review reason column detected in %d inspected files; "
        "flagged contributors will use fallback reason %r",
        inspected,
        FALLBACK_REVIEW_REASON,
    )
    return None


def select_manifest_rows(
    manifest: pd.DataFrame,
    *,
    run_label: str,
    limit_files_per_branch: int | None,
    logger: logging.Logger,
) -> pd.DataFrame:
    """Select branch-stratified Step 04B inputs from the Step 04A manifest."""
    missing = {"branch", "track_id", "output_path"} - set(manifest.columns)
    if missing:
        raise ValueError(f"input manifest missing required columns: {sorted(missing)}")

    work = manifest[manifest["branch"].isin(BRANCHES)].copy()
    work = work.sort_values(["branch", "track_id", "output_path"]).reset_index(drop=True)

    if run_label == "full":
        return work

    if limit_files_per_branch is not None and limit_files_per_branch <= 0:
        raise ValueError("--limit-files-per-branch must be positive when provided")

    default_n = 50 if run_label == "sample" else 100
    n_take = limit_files_per_branch if limit_files_per_branch is not None else default_n
    parts: list[pd.DataFrame] = []
    for branch in BRANCHES:
        pool = work[work["branch"] == branch]
        if branch == "regional_mrar":
            # M.rar always runs all three quadrant file-cell outputs.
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


def validate_full_counts(work: pd.DataFrame) -> None:
    observed = work["branch"].value_counts().to_dict()
    bad = []
    for branch, expected in EXPECTED_FULL_INPUTS.items():
        got = int(observed.get(branch, 0))
        if got != expected:
            bad.append(f"{branch}: expected {expected}, got {got}")
    if bad:
        raise ValueError("full-mode Step 04A manifest row-count drift: " + "; ".join(bad))


# ---------------------------------------------------------------------------
# Branch merge
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Output writing / reporting
# ---------------------------------------------------------------------------
def write_partitioned_cells(df: pd.DataFrame, target_dir: Path, *, overwrite: bool) -> None:
    if target_dir.exists():
        if not overwrite:
            raise FileExistsError(f"output dataset exists; pass --overwrite to replace: {target_dir}")
        shutil.rmtree(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    table = pa.Table.from_pandas(df, preserve_index=False)
    # Hive-flavored partitioning so consumers can read back the dataset with
    # the standard ``ds.dataset(path, partitioning="hive")`` call and recover
    # both partition keys (`branch`, `lat_band_10deg`) as columns. With the
    # default directory-partitioning flavor those keys would only be
    # reconstructed if the consumer passed an explicit partition schema, which
    # silently strips them under the more common hive read path.
    ds.write_dataset(
        table,
        base_dir=str(target_dir),
        format="parquet",
        partitioning=["branch", "lat_band_10deg"],
        partitioning_flavor="hive",
        existing_data_behavior="delete_matching",
        basename_template="part-{i}.parquet",
    )


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ncei.trackline merge-cells",
        description=(
            "Step 04B — Merge NCEI Step 04A per-file 1-arcmin cells into "
            "branch-specific global cells. Run from repo root."
        )
    )
    parser.add_argument("--run-label", choices=VALID_RUN_LABELS, default="sample")
    parser.add_argument(
        "--limit-files-per-branch",
        type=int,
        default=None,
        help="Limit non-M.rar branches to N per-file-cell parquets in sample/test100 mode "
        "(defaults: sample=50, test100=100; ignored for full; M.rar always all 3).",
    )
    parser.add_argument("--confirm-full", action="store_true", help="Required when --run-label=full")
    parser.add_argument("--overwrite", action="store_true", help="Replace existing Step 04B outputs")
    parser.add_argument(
        "--input-manifest",
        type=Path,
        default=INPUT_MANIFEST,
        help="Path to ncei/manifests/file_cells_1min_manifest.parquet",
    )
    args = parser.parse_args(argv)

    paths = get_output_paths(args.run_label)
    logger = setup_logging(paths["log"], "ncei_cells_1min_merge")
    t0 = datetime.now()

    logger.info("=" * 60)
    logger.info("08_merge_branch_cells_1min.py START")
    logger.info("Args: %s", vars(args))
    logger.info("Merge version: %s", MERGE_VERSION)

    if args.run_label == "full" and not args.confirm_full:
        logger.error("ABORTED: --run-label=full requires --confirm-full")
        return 2
    if args.run_label == "full" and args.limit_files_per_branch is not None:
        logger.warning("--limit-files-per-branch is ignored in full mode")

    if not args.input_manifest.exists():
        logger.error("ABORTED: input manifest not found: %s", args.input_manifest)
        return 2

    top_outputs = [paths["manifest_pq"], paths["report_md"]]
    if not args.overwrite:
        existing = [p for p in top_outputs if p.exists()]
        existing += [cells_output_dir(branch, args.run_label) for branch in BRANCHES if cells_output_dir(branch, args.run_label).exists()]
        if existing:
            logger.error("ABORTED: outputs exist; use --overwrite. Existing: %s", existing)
            return 2

    try:
        manifest = pd.read_parquet(args.input_manifest)
        logger.info("Loaded Step 04A manifest: %d rows x %d cols", len(manifest), len(manifest.columns))

        work = select_manifest_rows(
            manifest,
            run_label=args.run_label,
            limit_files_per_branch=args.limit_files_per_branch,
            logger=logger,
        )
        if args.run_label == "full":
            validate_full_counts(work)
        input_counts = {branch: int((work["branch"] == branch).sum()) for branch in BRANCHES}
        logger.info("Input file counts by branch: %s", input_counts)

        inspect_paths = [repo_path(str(p)) for p in work["output_path"].head(30).tolist()]
        reason_col = find_manual_review_reason_column(inspect_paths, logger)

        branch_outputs: dict[str, pd.DataFrame] = {}
        manifest_rows: list[dict] = []
        output_dirs: dict[str, Path] = {}

        for branch in BRANCHES:
            branch_work = work[work["branch"] == branch].reset_index(drop=True)
            out_dir = cells_output_dir(branch, args.run_label)
            output_dirs[branch] = out_dir
            if branch_work.empty:
                logger.warning("No inputs selected for branch %s", branch)
                cells_df = pd.DataFrame(columns=OUTPUT_COLUMNS_WITH_PARTITION)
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
                    "runtime_seconds": 0.0,
                    "merge_version": MERGE_VERSION,
                }
            else:
                cells_df, summary = merge_branch(
                    branch,
                    branch_work,
                    reason_col=reason_col,
                    logger=logger,
                )

            branch_outputs[branch] = cells_df
            manifest_rows.append(summary)
            write_partitioned_cells(cells_df, out_dir, overwrite=args.overwrite)
            logger.info("Wrote branch dataset: %s (%d cells)", out_dir, len(cells_df))

        manifest_df = pd.DataFrame(manifest_rows)
        for col in MANIFEST_COLUMNS:
            if col not in manifest_df.columns:
                manifest_df[col] = pd.NA
        manifest_df = manifest_df[MANIFEST_COLUMNS].sort_values("branch").reset_index(drop=True)

        elapsed_s = (datetime.now() - t0).total_seconds()
        report_text = make_report(
            run_label=args.run_label,
            manifest_df=manifest_df,
            branch_outputs=branch_outputs,
            input_counts=input_counts,
            output_dirs=output_dirs,
            reason_col=reason_col,
            elapsed_s=elapsed_s,
            docs_dir=DOCS_DIR, fallback_review_reason=FALLBACK_REVIEW_REASON, manifest_dir=MANIFEST_DIR, merge_version=MERGE_VERSION, repo_root=REPO_ROOT,
        )

        atomic_write_parquet(manifest_df, paths["manifest_pq"])
        atomic_write_text(report_text, paths["report_md"])

        # Final self-report logs.
        logger.info("Wrote %s (%d rows)", paths["manifest_pq"], len(manifest_df))
        logger.info("Wrote %s", paths["report_md"])
        logger.info("Manual-review reason source: %s", reason_col or FALLBACK_REVIEW_REASON)
        logger.info("M.rar source_type values counted as n_source_mrar_zhoushuai include: %s", sorted(MRAR_SOURCE_TYPE_VALUES))
        logger.info("Elapsed: %.1fs", elapsed_s)
        logger.info("08_merge_branch_cells_1min.py DONE")

        print(f"Inputs by branch: {input_counts}")
        print("Cells by branch:", {b: int(len(df)) for b, df in branch_outputs.items()})
        print(f"Manifest: {paths['manifest_pq']}")
        print(f"Report:   {paths['report_md']}")
        return 0

    except Exception as exc:  # noqa: BLE001 - pipeline stage top-level guard
        logger.exception("ABORTED with error: %r", exc)
        return 1
