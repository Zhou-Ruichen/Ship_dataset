#!/usr/bin/env python3
"""
06_supplementary_quality_check.py

Step 03B — Supplementary point-level quality checks layered on top of
Step 03A outputs. Diagnostic only: emits a parallel
`bathymetry_entry_manifest_supplementary.parquet` plus a per-pair
intersect-divergence audit and a Markdown report. **Does not modify
Step 03A artifacts, _common/, or any points_raw / points_checked
parquet.**

Inputs (read-only):
  - ncei/manifests/bathymetry_entry_manifest.parquet       (Step 03A)
  - ncei/manifests/singlebeam_points_raw_manifest.parquet  (PR-E2; for bbox)
  - ncei/manifests/xyz_points_raw_manifest.parquet         (PR-E3; for bbox)
  - ncei/derived/singlebeam/points_checked/*.parquet       (primary sb)
  - ncei/derived/multibeam/points_checked/*.parquet        (primary mb)
  - ncei/derived/regional_mrar/points_checked/bathymetry_points.parquet
  - ncei/derived/singlebeam/points_raw/<id>__xyz.parquet   (intersect xyz; Check D)

Four supplementary check categories:

  A. Finite-but-<=0 depth attribution
       n_depth_eq_zero        : count where depth_m_positive_down == 0
       n_depth_negative_finite: count where depth_m_positive_down < 0 finite
  B. Within-track duplicates (lon, lat, depth_m_positive_down triple)
       n_duplicate_points     : 2nd+ occurrences of an identical triple
       n_unique_triples       : distinct triples
  C. Within-track depth jump candidates (consecutive-row delta > 1000 m)
       n_depth_jump_candidates: per-track count; null for mrar regional
  D. Intersect dual-submission divergence (1,850 pairs)
       Separate per-pair output `intersect_divergence_audit.parquet`.

Outputs (full mode):
  - ncei/manifests/bathymetry_entry_manifest_supplementary.parquet  (7,403 x 26)
  - ncei/manifests/bathymetry_entry_manifest_supplementary.tsv
  - ncei/manifests/intersect_divergence_audit.parquet               (1,850 rows)
  - ncei/manifests/intersect_divergence_audit.tsv
  - ncei/docs/step03b_supplementary_checks_report.md
  - ncei/output/logs/06_supplementary_quality_check.log
  - ncei/output/logs/06_supplementary_quality_check_errors.tsv

Outputs (sample/test100 mode): suffix the manifest/report/log/errors_tsv
paths with `_<run-label>` (intersect-divergence audit always uses
canonical filename so a single sample run does not shadow full output).

Usage:
    python -m ncei.trackline supplementary-qc --estimate-only
    python -m ncei.trackline supplementary-qc --run-label sample --sample-n-files 5 --overwrite
    python -m ncei.trackline supplementary-qc --run-label test100 --limit-files 100 --overwrite
    python -m ncei.trackline supplementary-qc --run-label full --confirm-full --overwrite
"""

from __future__ import annotations

import logging

import argparse
from datetime import datetime
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).parent.resolve()
ROOT_DIR = SCRIPT_DIR.parent  # ncei/
REPO_ROOT = ROOT_DIR.parent   # ship/

from _common.file_io import atomic_write_parquet, atomic_write_text, atomic_write_tsv
from _common.script_utils import setup_logging
from .supplementary_qc_report import make_report
from .supplementary_checks import (
    DIVERGENT_BBOX_JACCARD_MIN,
    DIVERGENT_COUNT_RATIO_HI,
    DIVERGENT_COUNT_RATIO_LO,
    DIVERGENT_DEPTH_MED_RATIO_HI,
    DIVERGENT_DEPTH_MED_RATIO_LO,
    JUMP_THRESHOLD_M,
    process_intersect_pair,
    process_primary_entry,
    process_regional_mrar,
)

MANIFEST_DIR = ROOT_DIR / "manifests"
DOCS_DIR = ROOT_DIR / "docs"
LOG_DIR = ROOT_DIR / "output" / "logs"

DERIVED_SB_RAW = ROOT_DIR / "derived" / "singlebeam" / "points_raw"
DERIVED_SB_CHK = ROOT_DIR / "derived" / "singlebeam" / "points_checked"
DERIVED_MB_CHK = ROOT_DIR / "derived" / "multibeam" / "points_checked"
DERIVED_REG_CHK = ROOT_DIR / "derived" / "regional_mrar" / "points_checked"
MRAR_BATHY_CHK = DERIVED_REG_CHK / "bathymetry_points.parquet"

VALID_RUN_LABELS = ("sample", "test100", "full")
SUPP_CHECK_VERSION = "supp_check_v0.1.0"

# Per Check C: depth jump threshold (module constant, tunable in future PR).
# Singlebeam tracks rarely sample at <100m intervals, so a 1000m depth
# change between consecutive points indicates either a real seafloor
# discontinuity (volcanic islands, trench walls — TRUE positive worth
# review) or a sentinel/unit error (cm-vs-m).

# Check D divergence thresholds.

# Streaming batch size for the 113M-row mrar parquet.

EXPECTED_TOTAL_ENTRIES = 7_403
EXPECTED_WORK_ENTRIES = 5_385       # 5,382 primary + 3 regional
EXPECTED_INTERSECT_PAIRS = 1_850

# Six new columns appended to the supplementary manifest (order matters).
NEW_COLUMNS = [
    "n_depth_eq_zero",
    "n_depth_negative_finite",
    "n_duplicate_points",
    "n_unique_triples",
    "n_depth_jump_candidates",
    "supplementary_check_version",
]


# ---------------------------------------------------------------------------
# Paths / atomic writes / logging (mirrors 05_*.py conventions)
# ---------------------------------------------------------------------------
def get_output_paths(run_label: str) -> dict[str, Path]:
    suffix = "" if run_label == "full" else f"_{run_label}"
    return {
        "supp_pq": MANIFEST_DIR / f"bathymetry_entry_manifest_supplementary{suffix}.parquet",
        "supp_tsv": MANIFEST_DIR / f"bathymetry_entry_manifest_supplementary{suffix}.tsv",
        "divergence_pq": MANIFEST_DIR / f"intersect_divergence_audit{suffix}.parquet",
        "divergence_tsv": MANIFEST_DIR / f"intersect_divergence_audit{suffix}.tsv",
        "report_md": DOCS_DIR / f"step03b_supplementary_checks_report{suffix}.md",
        "log": LOG_DIR / f"06_supplementary_quality_check{suffix}.log",
        "errors_tsv": LOG_DIR / f"06_supplementary_quality_check_errors{suffix}.tsv",
    }


# ---------------------------------------------------------------------------
# Per-track supplementary checks (Checks A, B, C) — primary entries
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Regional M.rar: streaming Checks A + B (skip Check C — not track-ordered)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Check D — intersect dual-submission divergence
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Selection (sample / test100 / full) — mirrors 05_*.py
# ---------------------------------------------------------------------------
def select_workload(
    entry_df: pd.DataFrame,
    run_label: str,
    sample_n_files: Optional[int],
    limit_files: Optional[int],
    logger: logging.Logger,
) -> pd.DataFrame:
    """Pick the subset of work-eligible entries (primary + regional)."""
    work = entry_df[
        entry_df["source_priority"].isin(["primary", "regional"])
    ].copy()
    work = work.sort_values(["source_priority", "source_type", "track_id"]).reset_index(
        drop=True
    )

    if run_label == "full":
        return work

    if run_label == "test100":
        if limit_files is None:
            raise ValueError("test100 mode requires --limit-files")
        return work.head(limit_files).reset_index(drop=True)

    # sample mode — stratify across source_type + always include 1 mrar
    if sample_n_files is None:
        raise ValueError("sample mode requires --sample-n-files")
    rng = np.random.default_rng(42)
    strata: list[pd.DataFrame] = []

    nc_pool = work[work["source_type"] == "ncei_nc"]
    if len(nc_pool):
        k = min(sample_n_files, len(nc_pool))
        idx = sorted(rng.choice(len(nc_pool), size=k, replace=False).tolist())
        strata.append(nc_pool.iloc[idx])

    xyz_sb_pool = work[
        (work["source_type"] == "ncei_xyz")
        & (work["instrument_class_pred"] == "singlebeam")
    ]
    if len(xyz_sb_pool):
        k = min(sample_n_files, len(xyz_sb_pool))
        idx = sorted(rng.choice(len(xyz_sb_pool), size=k, replace=False).tolist())
        strata.append(xyz_sb_pool.iloc[idx])

    xyz_mb_pool = work[
        (work["source_type"] == "ncei_xyz")
        & (work["instrument_class_pred"] == "multibeam")
    ]
    if len(xyz_mb_pool):
        k = min(max(2, sample_n_files // 2), len(xyz_mb_pool))
        idx = sorted(rng.choice(len(xyz_mb_pool), size=k, replace=False).tolist())
        strata.append(xyz_mb_pool.iloc[idx])

    mrar_pool = work[work["source_priority"] == "regional"]
    if len(mrar_pool):
        strata.append(mrar_pool.head(1))

    sampled = pd.concat(strata, ignore_index=True)
    logger.info("Sample stratified: %d entries selected", len(sampled))
    return sampled


def select_intersect_pairs(
    entry_df: pd.DataFrame,
    nc_sb_df: pd.DataFrame,
    xyz_df: pd.DataFrame,
    run_label: str,
    sample_n_files: Optional[int],
    limit_files: Optional[int],
    work: pd.DataFrame,
) -> pd.DataFrame:
    """Build the list of (track_id, nc_bbox, xyz_bbox, paths) for Check D.

    For sample/test100, restrict to intersect tracks that appear in the
    selected primary `work` set so the run is self-consistent. For full,
    return all 1,850.
    """
    # Identify the 1,850 nc-side intersect entries.
    nc_intersect = entry_df[
        (entry_df["source_type"] == "ncei_nc")
        & (entry_df["source_completeness"] == "nc_xyz_intersect")
        & (entry_df["source_priority"] == "primary")
    ].copy()

    # xyz-side intersect entries (the 1,850 supplementary rows).
    xyz_intersect = entry_df[
        (entry_df["source_priority"] == "supplementary")
        & (entry_df["source_completeness"] == "nc_xyz_intersect")
    ].copy()

    # Restrict to track_ids common to both sides (defensive).
    common_ids = sorted(
        set(nc_intersect["track_id"]) & set(xyz_intersect["track_id"])
    )

    if run_label != "full":
        # Restrict to the nc-intersect track_ids that ended up in `work`.
        work_nc_ids = set(
            work.loc[
                (work["source_type"] == "ncei_nc")
                & (work["source_completeness"] == "nc_xyz_intersect"),
                "track_id",
            ].tolist()
        )
        common_ids = sorted(set(common_ids) & work_nc_ids)
        # Make sure there are at least 5 pairs for a sample run; if work
        # underfilled the nc-intersect bucket, pad from the global set.
        if run_label == "sample":
            need = max(5, len(common_ids))
            if len(common_ids) < 5:
                extra_pool = sorted(
                    set(nc_intersect["track_id"]) & set(xyz_intersect["track_id"])
                )
                rng = np.random.default_rng(123)
                pad = [t for t in extra_pool if t not in set(common_ids)]
                if pad:
                    pad_idx = rng.choice(
                        len(pad), size=min(need - len(common_ids), len(pad)), replace=False
                    )
                    common_ids = sorted(
                        set(common_ids) | {pad[int(i)] for i in pad_idx}
                    )

    # Index bbox sources by track_id for cheap lookup.
    nc_bbox_idx = nc_sb_df.set_index("track_id")[
        ["bbox_lon_min", "bbox_lon_max", "bbox_lat_min", "bbox_lat_max"]
    ]
    xyz_bbox_idx = xyz_df[xyz_df["source_completeness"] == "nc_xyz_intersect"].set_index(
        "track_id"
    )[["bbox_lon_min", "bbox_lon_max", "bbox_lat_min", "bbox_lat_max"]]

    rows: list[dict] = []
    for tid in common_ids:
        if tid not in nc_bbox_idx.index or tid not in xyz_bbox_idx.index:
            continue
        nc_b = nc_bbox_idx.loc[tid]
        xyz_b = xyz_bbox_idx.loc[tid]
        rows.append(
            {
                "track_id": tid,
                "nc_bbox": (
                    float(nc_b["bbox_lon_min"]),
                    float(nc_b["bbox_lon_max"]),
                    float(nc_b["bbox_lat_min"]),
                    float(nc_b["bbox_lat_max"]),
                ),
                "xyz_bbox": (
                    float(xyz_b["bbox_lon_min"]),
                    float(xyz_b["bbox_lon_max"]),
                    float(xyz_b["bbox_lat_min"]),
                    float(xyz_b["bbox_lat_max"]),
                ),
                "nc_checked_path": DERIVED_SB_CHK / f"{tid}__nc.parquet",
                "xyz_raw_path": DERIVED_SB_RAW / f"{tid}__xyz.parquet",
            }
        )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ncei.trackline supplementary-qc",
        description="Step 03B — supplementary point-level quality checks layered on Step 03A"
    )
    parser.add_argument("--run-label", choices=VALID_RUN_LABELS, default="sample")
    parser.add_argument(
        "--sample-n-files",
        type=int,
        default=None,
        help="Stratified sample size per source_type bucket (required for sample mode)",
    )
    parser.add_argument(
        "--limit-files",
        type=int,
        default=None,
        help="First N work-eligible entries to process (required for test100 mode)",
    )
    parser.add_argument(
        "--confirm-full",
        action="store_true",
        help="Required when --run-label=full",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing supplementary manifest / report outputs",
    )
    parser.add_argument(
        "--estimate-only",
        action="store_true",
        help="Print work + intersect-pair counts and exit",
    )
    parser.add_argument(
        "--entry-manifest",
        type=Path,
        default=MANIFEST_DIR / "bathymetry_entry_manifest.parquet",
    )
    parser.add_argument(
        "--nc-sb-manifest",
        type=Path,
        default=MANIFEST_DIR / "singlebeam_points_raw_manifest.parquet",
    )
    parser.add_argument(
        "--xyz-manifest",
        type=Path,
        default=MANIFEST_DIR / "xyz_points_raw_manifest.parquet",
    )
    args = parser.parse_args(argv)

    paths = get_output_paths(args.run_label)
    logger = setup_logging(paths["log"], "ncei_supplementary_quality_check")
    t0 = datetime.now()

    logger.info("=" * 60)
    logger.info("06_supplementary_quality_check.py START")
    logger.info("Args: %s", vars(args))

    # Validate input manifests.
    for label, p in (
        ("bathymetry_entry_manifest", args.entry_manifest),
        ("singlebeam_points_raw_manifest", args.nc_sb_manifest),
        ("xyz_points_raw_manifest", args.xyz_manifest),
    ):
        if not p.exists():
            logger.error("ABORTED: missing input manifest %s at %s", label, p)
            return 2

    entry_df = pd.read_parquet(args.entry_manifest)
    nc_sb_df = pd.read_parquet(args.nc_sb_manifest)
    xyz_df = pd.read_parquet(args.xyz_manifest)
    logger.info(
        "Loaded: entry=%d, nc_sb=%d, xyz=%d",
        len(entry_df),
        len(nc_sb_df),
        len(xyz_df),
    )

    # Sanity-check entry manifest column shape (Step 03A contract: 20 cols).
    expected_in_cols = 20
    if entry_df.shape[1] != expected_in_cols:
        logger.warning(
            "entry manifest has %d cols (expected %d) — proceeding but report may misalign",
            entry_df.shape[1],
            expected_in_cols,
        )

    # ----- estimate-only short-circuit -----
    work_all = entry_df[entry_df["source_priority"].isin(["primary", "regional"])]
    nc_intersect_ids = entry_df[
        (entry_df["source_type"] == "ncei_nc")
        & (entry_df["source_completeness"] == "nc_xyz_intersect")
    ]["track_id"]
    xyz_intersect_ids = entry_df[
        (entry_df["source_priority"] == "supplementary")
        & (entry_df["source_completeness"] == "nc_xyz_intersect")
    ]["track_id"]
    intersect_common = sorted(set(nc_intersect_ids) & set(xyz_intersect_ids))
    if args.estimate_only:
        print("Estimate only:")
        print(f"  entries in manifest: {len(entry_df):,}")
        print(f"  work-eligible entries (primary + regional): {len(work_all):,}")
        for prio, n in work_all["source_priority"].value_counts().items():
            print(f"    {prio}: {n:,}")
        print(f"  intersect dual-submission pairs available: {len(intersect_common):,}")
        return 0

    # ----- run-label gating -----
    if args.run_label == "full" and not args.confirm_full:
        logger.error("ABORTED: --run-label=full requires --confirm-full")
        return 2
    if args.run_label == "sample" and args.sample_n_files is None:
        logger.error("ABORTED: sample mode requires --sample-n-files")
        return 2
    if args.run_label == "test100" and args.limit_files is None:
        logger.error("ABORTED: test100 mode requires --limit-files")
        return 2

    # Acceptance-count gate when in full mode.
    if args.run_label == "full":
        if len(entry_df) != EXPECTED_TOTAL_ENTRIES:
            logger.error(
                "ABORTED: full-mode entry count expected %d (per PRD); got %d",
                EXPECTED_TOTAL_ENTRIES,
                len(entry_df),
            )
            return 3

    # Existing-output gate.
    output_files = [
        paths["supp_pq"],
        paths["supp_tsv"],
        paths["divergence_pq"],
        paths["divergence_tsv"],
        paths["report_md"],
    ]
    if not args.overwrite:
        existing = [p for p in output_files if p.exists()]
        if existing:
            logger.error(
                "ABORTED: outputs exist; use --overwrite. Existing: %s", existing
            )
            return 2

    # Select work + intersect pairs.
    work = select_workload(
        entry_df=entry_df,
        run_label=args.run_label,
        sample_n_files=args.sample_n_files,
        limit_files=args.limit_files,
        logger=logger,
    )
    logger.info("Will run supplementary check on %d entries", len(work))

    pairs_df = select_intersect_pairs(
        entry_df=entry_df,
        nc_sb_df=nc_sb_df,
        xyz_df=xyz_df,
        run_label=args.run_label,
        sample_n_files=args.sample_n_files,
        limit_files=args.limit_files,
        work=work,
    )
    logger.info("Will run intersect-divergence check on %d pairs", len(pairs_df))

    # Initialize the new columns on the supplementary manifest copy.
    supp_df = entry_df.copy()
    for c in NEW_COLUMNS[:-1]:  # all but supplementary_check_version
        supp_df[c] = pd.NA
    supp_df["supplementary_check_version"] = SUPP_CHECK_VERSION
    # Add a nullable error column (only the brief mentions it; null on success).
    supp_df["supplementary_error"] = None

    errors: list[dict] = []
    n_processed = 0

    # ----- Regional M.rar (one streaming pass, Checks A + B only) -----
    regional_work = work[work["source_priority"] == "regional"]
    if len(regional_work):
        try:
            mrar_counts = process_regional_mrar(regional_work, logger, points_path=MRAR_BATHY_CHK)
            for tid, counts in mrar_counts.items():
                mask = supp_df["track_id"] == tid
                if not mask.any():
                    continue
                for c in (
                    "n_depth_eq_zero",
                    "n_depth_negative_finite",
                    "n_duplicate_points",
                    "n_unique_triples",
                ):
                    supp_df.loc[mask, c] = counts[c]
                # Check C explicitly null for mrar.
                supp_df.loc[mask, "n_depth_jump_candidates"] = pd.NA
                n_processed += 1
        except Exception as exc:  # noqa: BLE001
            logger.exception("Regional M.rar supplementary check failed")
            errors.append(
                {
                    "track_id": "<mrar_combined>",
                    "source_type": "mrar_zhoushuai",
                    "error": repr(exc),
                }
            )
            for tid in regional_work["track_id"]:
                mask = supp_df["track_id"] == tid
                supp_df.loc[mask, "supplementary_error"] = "mrar_streaming_error"

    # ----- Primary entries (per-track) -----
    primary_work = work[work["source_priority"] == "primary"]
    n_primary = len(primary_work)
    for i, (_, entry) in enumerate(primary_work.iterrows()):
        if i == 0 or (i + 1) % 200 == 0 or (i + 1) == n_primary:
            logger.info(
                "Primary %d/%d: %s (%s)",
                i + 1,
                n_primary,
                entry["track_id"],
                entry["source_type"],
            )
        try:
            counts = process_primary_entry(entry)
            row_mask = (supp_df["track_id"] == entry["track_id"]) & (
                supp_df["source_type"] == entry["source_type"]
            )
            for c in (
                "n_depth_eq_zero",
                "n_depth_negative_finite",
                "n_duplicate_points",
                "n_unique_triples",
                "n_depth_jump_candidates",
            ):
                supp_df.loc[row_mask, c] = counts[c]
            n_processed += 1
        except Exception as exc:  # noqa: BLE001
            logger.exception(
                "Error supplementary-checking %s (%s)",
                entry["track_id"],
                entry["source_type"],
            )
            errors.append(
                {
                    "track_id": str(entry["track_id"]),
                    "source_type": str(entry["source_type"]),
                    "output_path": entry["output_path"],
                    "error": repr(exc),
                }
            )
            row_mask = (supp_df["track_id"] == entry["track_id"]) & (
                supp_df["source_type"] == entry["source_type"]
            )
            supp_df.loc[row_mask, "supplementary_error"] = repr(exc)[:200]

    # ----- Check D — intersect divergence -----
    divergence_rows: list[dict] = []
    n_pairs = len(pairs_df)
    for j, (_, prow) in enumerate(pairs_df.iterrows()):
        if j == 0 or (j + 1) % 200 == 0 or (j + 1) == n_pairs:
            logger.info("Intersect pair %d/%d: %s", j + 1, n_pairs, prow["track_id"])
        try:
            div = process_intersect_pair(
                track_id=str(prow["track_id"]),
                nc_bbox=prow["nc_bbox"],
                xyz_bbox=prow["xyz_bbox"],
                nc_checked_path=prow["nc_checked_path"],
                xyz_raw_path=prow["xyz_raw_path"],
            )
            divergence_rows.append(div)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Error in intersect pair %s", prow["track_id"])
            errors.append(
                {
                    "track_id": str(prow["track_id"]),
                    "source_type": "intersect_pair",
                    "error": repr(exc),
                }
            )

    divergence_df = pd.DataFrame(divergence_rows)

    # Finalize supplementary manifest schema: coerce new int counts to Int64.
    int_cols = [
        "n_depth_eq_zero",
        "n_depth_negative_finite",
        "n_duplicate_points",
        "n_unique_triples",
        "n_depth_jump_candidates",
    ]
    for c in int_cols:
        supp_df[c] = pd.to_numeric(supp_df[c], errors="coerce").astype("Int64")

    # Drop the helper supplementary_error column from the final manifest if
    # all-null (keep when populated so failures are auditable).
    if supp_df["supplementary_error"].isna().all():
        supp_df = supp_df.drop(columns=["supplementary_error"])

    # Sort to match Step 03A's canonical order.
    supp_df = supp_df.sort_values(
        ["source_priority", "source_type", "track_id"]
    ).reset_index(drop=True)

    elapsed_s = (datetime.now() - t0).total_seconds()

    # Write outputs.
    atomic_write_parquet(supp_df, paths["supp_pq"])
    tsv_df = supp_df if args.run_label == "full" else supp_df.head(500).copy()
    atomic_write_tsv(tsv_df, paths["supp_tsv"])

    if len(divergence_df):
        atomic_write_parquet(divergence_df, paths["divergence_pq"])
        atomic_write_tsv(divergence_df, paths["divergence_tsv"])
    else:
        # Still write an empty stub so downstream consumers see the schema.
        empty_div = pd.DataFrame(
            columns=[
                "track_id",
                "n_raw_nc",
                "n_valid_nc",
                "n_raw_xyz",
                "n_valid_xyz",
                "valid_count_ratio",
                "nc_bbox_lon_min",
                "nc_bbox_lon_max",
                "nc_bbox_lat_min",
                "nc_bbox_lat_max",
                "xyz_bbox_lon_min",
                "xyz_bbox_lon_max",
                "xyz_bbox_lat_min",
                "xyz_bbox_lat_max",
                "bbox_overlap_jaccard",
                "depth_med_nc",
                "depth_med_xyz",
                "depth_med_ratio",
                "divergent_flag",
            ]
        )
        atomic_write_parquet(empty_div, paths["divergence_pq"])
        atomic_write_tsv(empty_div, paths["divergence_tsv"])

    atomic_write_text(
        make_report(
            supp_df=supp_df,
            divergence_df=divergence_df,
            run_label=args.run_label,
            elapsed_s=elapsed_s,
            n_processed=n_processed,
            n_errors=len(errors),
            paths=paths,
            divergent_bbox_jaccard_min=DIVERGENT_BBOX_JACCARD_MIN, divergent_count_ratio_hi=DIVERGENT_COUNT_RATIO_HI, divergent_count_ratio_lo=DIVERGENT_COUNT_RATIO_LO, divergent_depth_med_ratio_hi=DIVERGENT_DEPTH_MED_RATIO_HI, divergent_depth_med_ratio_lo=DIVERGENT_DEPTH_MED_RATIO_LO, jump_threshold_m=JUMP_THRESHOLD_M, repo_root=REPO_ROOT, supp_check_version=SUPP_CHECK_VERSION,
        ),
        paths["report_md"],
    )
    atomic_write_tsv(pd.DataFrame(errors), paths["errors_tsv"])

    logger.info("Wrote %s (%d rows, %d cols)", paths["supp_pq"], len(supp_df), supp_df.shape[1])
    logger.info("Wrote %s", paths["supp_tsv"])
    logger.info("Wrote %s (%d pairs)", paths["divergence_pq"], len(divergence_df))
    logger.info("Wrote %s", paths["divergence_tsv"])
    logger.info("Wrote %s", paths["report_md"])
    logger.info("Errors: %d", len(errors))
    logger.info("Elapsed: %.1fs", elapsed_s)
    logger.info("06_supplementary_quality_check.py DONE")

    print(f"Entries in supplementary manifest: {len(supp_df):,}")
    print(f"Entries supplementary-checked: {n_processed:,}")
    print(f"Intersect pairs scanned: {len(divergence_df):,}")
    print(f"Errors: {len(errors):,}")
    print(f"Report: {paths['report_md']}")
    return 0 if not errors else 1
