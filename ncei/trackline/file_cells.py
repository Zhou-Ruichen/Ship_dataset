#!/usr/bin/env python3
"""Build one-minute file cells for the NCEI singlebeam, multibeam and MRAR branches.

Read the supplementary manifest and aggregate valid soundings from the
corresponding checked point tables. Write one product per track or MRAR
quadrant. ``merge-cells`` combines the file-cell medians across sources.

Run from the repository root with ``python -m ncei.trackline file-cells``.
"""

from __future__ import annotations

import logging

import argparse
from datetime import datetime
from pathlib import Path
from typing import Optional

import pandas as pd

SCRIPT_DIR = Path(__file__).parent.resolve()
ROOT_DIR = SCRIPT_DIR.parent          # ncei/
REPO_ROOT = ROOT_DIR.parent           # ship/

from _common.cells import aggregate_points as aggregate_points
from _common.cells import encode_cell_key as _encode_cell_key
from _common.file_io import atomic_write_parquet, atomic_write_text, atomic_write_tsv
from _common.script_utils import setup_logging

from .quality_inputs import repo_path
from .file_cells_report import make_report
from .track_cells import AGGREGATION_VERSION, SELECTION_POLICIES, aggregate_mrar, aggregate_track_file
from .track_cells import attach_constant_cols as attach_constant_cols

__all__ = ["AGGREGATION_VERSION", "_encode_cell_key", "aggregate_points", "aggregate_track_file", "attach_constant_cols"]

MANIFEST_DIR = ROOT_DIR / "manifests"
DOCS_DIR = ROOT_DIR / "docs"
LOG_DIR = ROOT_DIR / "output" / "logs"

DERIVED_SB_CHK = ROOT_DIR / "derived" / "singlebeam" / "points_checked"
DERIVED_MB_CHK = ROOT_DIR / "derived" / "multibeam" / "points_checked"
DERIVED_REG_CHK = ROOT_DIR / "derived" / "regional_mrar" / "points_checked"

OUT_SB_DIR = ROOT_DIR / "derived" / "singlebeam" / "file_cells_1min"
OUT_MB_DIR = ROOT_DIR / "derived" / "multibeam" / "file_cells_1min"
OUT_REG_DIR = ROOT_DIR / "derived" / "regional_mrar" / "file_cells_1min"

SUPPLEMENTARY_MANIFEST = MANIFEST_DIR / "bathymetry_entry_manifest_supplementary.parquet"
DIVERGENCE_AUDIT = MANIFEST_DIR / "intersect_divergence_audit.parquet"

VALID_RUN_LABELS = ("sample", "test100", "full")

# Per-branch expected primary/regional file counts (per Step 04 audit doc).
EXPECTED_SINGLEBEAM_FILES = 5_365
EXPECTED_MULTIBEAM_FILES = 17
EXPECTED_REGIONAL_QUADRANTS = 3

# Force a per-track manual-review flag for these explicit tracks.
# `f-10-89-cp` per Step 04 audit doc §1.4 (worst-quality primary track,
# but post-quality-check valid 1,413 points are real bathymetry; flag
# so downstream tier calibration can demote without re-deriving the
# audit signal).
EXPLICIT_REVIEW_TRACK_IDS = frozenset({"f-10-89-cp"})

# Top-level manifest column order.
MANIFEST_COLUMNS: list[str] = [
    "track_id",
    "branch",
    "source_type",
    "instrument_class_pred",
    "input_path",
    "output_path",
    "n_cells",
    "n_points_pass_total",
    "n_unique_triples_total",
    "duplicate_ratio_overall",
    "manual_review_flag",
    "runtime_seconds",
    "aggregation_version",
]


# ---------------------------------------------------------------------------
# Paths (atomic writes / logging / markdown tables live in _common)
# ---------------------------------------------------------------------------
def get_output_paths(run_label: str) -> dict[str, Path]:
    suffix = "" if run_label == "full" else f"_{run_label}"
    return {
        "manifest_pq": MANIFEST_DIR / f"file_cells_1min_manifest{suffix}.parquet",
        "manifest_tsv": MANIFEST_DIR / f"file_cells_1min_manifest{suffix}.tsv",
        "report_md": DOCS_DIR / f"step04a_file_cells_1min_report{suffix}.md",
        "log": LOG_DIR / f"07_aggregate_file_cells_1min{suffix}.log",
        "errors_tsv": LOG_DIR / f"07_aggregate_file_cells_1min_errors{suffix}.tsv",
    }


def derive_branch(row: pd.Series) -> str:
    """Map a manifest row to one of the three Step 04A branches.

    The supplementary manifest does NOT have a `branch` column; routing is
    derived deterministically from `source_priority` + `instrument_class_pred`.
    """
    sp = row["source_priority"]
    if sp == "regional":
        return "regional_mrar"
    if sp == "primary":
        if row["instrument_class_pred"] == "multibeam":
            return "multibeam_ncei"
        return "singlebeam"
    raise ValueError(f"unexpected source_priority {sp!r} for Step 04A workload")


def derive_source_tag(input_path: str) -> str:
    """Extract `nc` / `xyz` source tag from a points_checked filename.

    For M.rar the input path points to the shared
    `bathymetry_points.parquet`; the tag is the empty string (caller
    composes output filenames from track_id only).
    """
    base = Path(input_path).name
    if base.endswith("__nc.parquet"):
        return "nc"
    if base.endswith("__xyz.parquet"):
        return "xyz"
    if base == "bathymetry_points.parquet":
        return ""
    raise ValueError(f"cannot derive source tag from {input_path!r}")


def compose_output_path(branch: str, track_id: str, source_tag: str) -> Path:
    """Build the per-(track, cell) output parquet path."""
    if branch == "singlebeam":
        return OUT_SB_DIR / f"{track_id}__{source_tag}.parquet"
    if branch == "multibeam_ncei":
        # multibeam_ncei comes from xyz only — but parameterize via tag
        # to keep the function single-purpose.
        return OUT_MB_DIR / f"{track_id}__{source_tag}.parquet"
    if branch == "regional_mrar":
        return OUT_REG_DIR / f"{track_id}.parquet"
    raise ValueError(f"unknown branch {branch!r}")


# ---------------------------------------------------------------------------
# Cell aggregation
# ---------------------------------------------------------------------------
# Per `.trellis/spec/backend/pipeline-design-decisions.md` §4 + the
# `data-contracts.md` File-cell table contract:
#
#   lon_bin = floor((lon + 180) / cell_deg)   → range [0, 21600]
#   lat_bin = floor((lat + 90)  / cell_deg)   → range [0, 10800]
#   cell_id = f"1min_{lat_bin}_{lon_bin}"
#   lon_center = -180 + (lon_bin + 0.5) * cell_deg
#   lat_center =  -90 + (lat_bin + 0.5) * cell_deg
#
# JAMSTEC `jamstec/multibeam/code/04a_make_multibeam_file_cells.py`
# follows the same convention so the NCEI outputs remain string-joinable
# with the existing `primary_ship_validation_cells_1min` parquet
# (`ncei/docs/step04_aggregation_design_audit.md` §4.1 explicit note).
#
# Integer cell-key packing: both bins are already non-negative; multiply
# lat by the lon bin span (21,601 to leave room for the +180° endpoint
# rounding edge) and add lon. Round-trips losslessly.


# ---------------------------------------------------------------------------
# Per-input drivers (singlebeam / multibeam_ncei = per-track; regional_mrar = per-quadrant)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Manual-review flag derivation
# ---------------------------------------------------------------------------
def load_bbox_only_divergent_track_ids(audit_path: Path) -> set[str]:
    """The 96 intersect pairs whose only divergence is bbox-shape
    (count-ratio + depth-ratio both within bounds). These warrant manual
    review of the nc-side aggregation but do not invalidate it.
    """
    if not audit_path.exists():
        return set()
    d = pd.read_parquet(audit_path)
    if d.empty:
        return set()
    bbox_only = d[
        (d["bbox_overlap_jaccard"] < 0.5)
        & (d["valid_count_ratio"].between(0.5, 2.0, inclusive="both"))
        & (d["depth_med_ratio"].between(0.5, 2.0, inclusive="both"))
    ]
    return set(bbox_only["track_id"].astype(str).tolist())


# Module-level holders populated in `main()`; helpers read them so that
# `aggregate_track_file` doesn't need to plumb extra state through its
# call sites.
_BBOX_ONLY_REVIEW_IDS: set[str] = set()


def derive_manual_review_flag(row: pd.Series) -> bool:
    """Compute the per-row manual-review flag.

    True when ANY of:
      (a) `depth_anomaly_flag` is true on the row (per Step 03A);
      (b) the track_id is in the 96 bbox-only divergent intersect pairs;
      (c) the track_id is in the explicit review list (currently
          `f-10-89-cp` per Step 04 audit §1.4).
    """
    tid = str(row["track_id"])
    if bool(row.get("depth_anomaly_flag", False)):
        return True
    if tid in _BBOX_ONLY_REVIEW_IDS:
        return True
    if tid in EXPLICIT_REVIEW_TRACK_IDS:
        return True
    return False


# ---------------------------------------------------------------------------
# Workload selection
# ---------------------------------------------------------------------------
def select_workload(
    *,
    supp_df: pd.DataFrame,
    run_label: str,
    limit_files: Optional[int],
    logger: logging.Logger,
) -> pd.DataFrame:
    """Filter the supplementary manifest down to one row per Step 04A
    input.

    Discipline (per Step 04 audit doc §6 guardrail 1):
      - drop the supplementary / skip rows (only primary + regional run)
      - de-duplicate by `output_path` (M.rar has 3 rows sharing 1 path,
        but we keep all 3 because per-quadrant aggregation needs the
        track_id distinction; we drop_duplicates only on actual file
        duplicates within sb/mb)
    """
    work = supp_df[
        supp_df["source_priority"].isin(["primary", "regional"])
    ].copy()

    # For sb/mb branches, output_path uniquely identifies the per-track
    # input file. For regional, the 3 rows intentionally share an
    # input_path (one file, 3 quadrants); keep all 3.
    work_sb_mb = (
        work[work["source_priority"] == "primary"]
        .drop_duplicates("output_path")
        .copy()
    )
    work_reg = work[work["source_priority"] == "regional"].copy()
    work = pd.concat([work_sb_mb, work_reg], ignore_index=True)

    # Derive branch up-front so sample stratification is cheap.
    work["branch"] = work.apply(derive_branch, axis=1)
    work = work.sort_values(["branch", "track_id"]).reset_index(drop=True)

    if run_label == "full":
        return work

    if run_label == "test100":
        if limit_files is None or limit_files <= 0:
            raise ValueError("test100 mode requires --limit-files > 0")
        return work.head(limit_files).reset_index(drop=True)

    # sample mode: 5 per branch, always include all 3 regional quadrants.
    parts: list[pd.DataFrame] = []
    for br, n_take in (
        ("singlebeam", 5),
        ("multibeam_ncei", 5),
        ("regional_mrar", 3),
    ):
        pool = work[work["branch"] == br]
        if len(pool) == 0:
            continue
        k = min(n_take, len(pool))
        # Deterministic selection: take the first k after the canonical sort.
        parts.append(pool.head(k))
    sampled = pd.concat(parts, ignore_index=True)
    logger.info("Sample workload: %d entries", len(sampled))
    return sampled


# ---------------------------------------------------------------------------
# Reporting (markdown_table comes from _common.script_utils)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ncei.trackline file-cells",
        description=(
            "Step 04A — Per-file 1-arcmin cell aggregation for NCEI "
            "singlebeam, multibeam_ncei, and regional_mrar branches. "
            "Run from repo root (/mnt/data2/00-Data/ship)."
        )
    )
    parser.add_argument("--run-label", choices=VALID_RUN_LABELS, default="sample")
    parser.add_argument("--selection-policy", choices=SELECTION_POLICIES, default="basic")
    parser.add_argument(
        "--limit-files",
        type=int,
        default=None,
        help="First N work-eligible entries (after canonical sort) to process "
        "(required for test100 mode; otherwise ignored)",
    )
    parser.add_argument(
        "--confirm-full",
        action="store_true",
        help="Required when --run-label=full",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing per-(track, cell) outputs + manifest + report",
    )
    parser.add_argument(
        "--supplementary-manifest",
        type=Path,
        default=SUPPLEMENTARY_MANIFEST,
        help="Path to bathymetry_entry_manifest_supplementary.parquet",
    )
    parser.add_argument(
        "--divergence-audit",
        type=Path,
        default=DIVERGENCE_AUDIT,
        help="Path to intersect_divergence_audit.parquet (for bbox-only review tracks)",
    )
    args = parser.parse_args(argv)

    paths = get_output_paths(args.run_label)
    logger = setup_logging(paths["log"], "ncei_file_cells_1min")
    t0 = datetime.now()

    logger.info("=" * 60)
    logger.info("07_aggregate_file_cells_1min.py START")
    logger.info("Args: %s", vars(args))
    logger.info("Aggregation version: %s", AGGREGATION_VERSION)

    # Validate input manifests.
    if not args.supplementary_manifest.exists():
        logger.error("ABORTED: missing supplementary manifest %s", args.supplementary_manifest)
        return 2
    if not args.divergence_audit.exists():
        logger.warning(
            "intersect_divergence_audit.parquet not found at %s — bbox-only "
            "review tracks will be empty (only depth_anomaly_flag + "
            "explicit list will trigger manual_review_flag)",
            args.divergence_audit,
        )

    supp_df = pd.read_parquet(args.supplementary_manifest)
    logger.info("Loaded supplementary manifest: %d rows", len(supp_df))

    # Populate module-level state for manual_review_flag derivation.
    global _BBOX_ONLY_REVIEW_IDS
    _BBOX_ONLY_REVIEW_IDS = load_bbox_only_divergent_track_ids(args.divergence_audit)
    logger.info(
        "Loaded %d bbox-only divergent intersect track_ids for review-flag derivation",
        len(_BBOX_ONLY_REVIEW_IDS),
    )

    # Run-label gating.
    if args.run_label == "full" and not args.confirm_full:
        logger.error("ABORTED: --run-label=full requires --confirm-full")
        return 2
    if args.run_label == "test100" and (args.limit_files is None or args.limit_files <= 0):
        logger.error("ABORTED: test100 mode requires --limit-files > 0")
        return 2

    # Select work.
    work = select_workload(
        supp_df=supp_df,
        run_label=args.run_label,
        limit_files=args.limit_files,
        logger=logger,
    )
    workload_observed = work["branch"].value_counts().to_dict()
    logger.info("Workload (post-filter): %d entries; per-branch: %s", len(work), workload_observed)

    # Assert full-mode candidate counts match the audit doc's expected
    # breakdown — this is the loud-fail guardrail the brief asks for.
    if args.run_label == "full":
        if workload_observed.get("singlebeam", 0) != EXPECTED_SINGLEBEAM_FILES:
            logger.error(
                "ABORTED: full-mode singlebeam expected %d; got %d",
                EXPECTED_SINGLEBEAM_FILES,
                workload_observed.get("singlebeam", 0),
            )
            return 3
        if workload_observed.get("multibeam_ncei", 0) != EXPECTED_MULTIBEAM_FILES:
            logger.error(
                "ABORTED: full-mode multibeam_ncei expected %d; got %d",
                EXPECTED_MULTIBEAM_FILES,
                workload_observed.get("multibeam_ncei", 0),
            )
            return 3
        if workload_observed.get("regional_mrar", 0) != EXPECTED_REGIONAL_QUADRANTS:
            logger.error(
                "ABORTED: full-mode regional_mrar expected %d; got %d",
                EXPECTED_REGIONAL_QUADRANTS,
                workload_observed.get("regional_mrar", 0),
            )
            return 3

    # Output-exists gate at the top-level outputs (per-track outputs are
    # gated individually inside the per-input functions).
    top_outputs = [paths["manifest_pq"], paths["manifest_tsv"], paths["report_md"]]
    if not args.overwrite:
        existing = [p for p in top_outputs if p.exists()]
        if existing:
            logger.error(
                "ABORTED: outputs exist; use --overwrite. Existing: %s", existing
            )
            return 2

    # Ensure per-branch output dirs exist before we start processing.
    for d in (OUT_SB_DIR, OUT_MB_DIR, OUT_REG_DIR):
        d.mkdir(parents=True, exist_ok=True)

    manifest_rows: list[dict] = []
    errors: list[dict] = []

    # ---- Per-track sb/mb work first (cheap, parallelizable per file) ----
    # Per Step 04A brief: read from `points_checked/*.parquet`, never
    # from `points_raw/`. In the supplementary manifest, that path lives
    # in the `output_path` column (Step 03A's output = Step 04A's input).
    # The `input_path` column is Step 03A's *raw* input and is rejected
    # by design (would skip the per-point quality filter).
    track_work = work[work["branch"].isin(["singlebeam", "multibeam_ncei"])].reset_index(drop=True)
    n_tracks = len(track_work)
    logger.info("Per-track aggregation: %d entries", n_tracks)

    for i, (_, row) in enumerate(track_work.iterrows()):
        track_id = str(row["track_id"])
        checked_rel = str(row["output_path"]) if pd.notna(row["output_path"]) else ""
        if not checked_rel:
            errors.append(
                {
                    "track_id": track_id,
                    "branch": row["branch"],
                    "error": "missing output_path (Step 03A points_checked path)",
                }
            )
            continue
        if "/points_raw/" in checked_rel:
            errors.append(
                {
                    "track_id": track_id,
                    "branch": row["branch"],
                    "error": f"refuses to read points_raw: {checked_rel}",
                }
            )
            continue
        checked_abs = repo_path(checked_rel)
        try:
            source_tag = derive_source_tag(checked_rel)
        except Exception as exc:  # noqa: BLE001
            errors.append(
                {
                    "track_id": track_id,
                    "branch": row["branch"],
                    "error": f"source_tag: {exc!r}",
                }
            )
            continue

        out_path = compose_output_path(row["branch"], track_id, source_tag)
        mrf = derive_manual_review_flag(row)

        if i == 0 or (i + 1) % 200 == 0 or (i + 1) == n_tracks:
            logger.info(
                "Per-track %d/%d: %s [%s] mrf=%s",
                i + 1,
                n_tracks,
                track_id,
                row["branch"],
                mrf,
            )
        try:
            res = aggregate_track_file(
                input_path=checked_abs,
                output_path=out_path,
                track_id=track_id,
                source_type=str(row["source_type"]),
                source_completeness=str(row["source_completeness"]),
                instrument_class_pred=str(row["instrument_class_pred"]),
                branch=str(row["branch"]),
                manual_review_flag=mrf,
                overwrite=args.overwrite,
                selection_policy=args.selection_policy,
            )
            manifest_rows.append(res)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Error aggregating %s", track_id)
            errors.append(
                {
                    "track_id": track_id,
                    "branch": row["branch"],
                    "input_path": checked_rel,
                    "error": repr(exc),
                }
            )

    # ---- Regional M.rar: one streaming pass over the shared parquet ----
    mrar_work = work[work["branch"] == "regional_mrar"].reset_index(drop=True)
    if len(mrar_work):
        logger.info("Regional M.rar aggregation: %d quadrants", len(mrar_work))
        try:
            output_paths = {
                str(row.track_id): compose_output_path("regional_mrar", str(row.track_id), "")
                for row in mrar_work.itertuples()
            }
            manual_reviews = {
                str(row.track_id): derive_manual_review_flag(row)
                for _, row in mrar_work.iterrows()
            }
            mrar_results = aggregate_mrar(
                output_paths=output_paths,
                manual_reviews=manual_reviews,
                entries=mrar_work,
                overwrite=args.overwrite,
                logger=logger,
                selection_policy=args.selection_policy,
            )
            manifest_rows.extend(mrar_results)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Regional M.rar aggregation failed")
            errors.append(
                {
                    "track_id": "<mrar_combined>",
                    "branch": "regional_mrar",
                    "error": repr(exc),
                }
            )

    # ---- Build manifest DF + run cross-checks ----
    if manifest_rows:
        manifest_df = pd.DataFrame(manifest_rows)
        for col in MANIFEST_COLUMNS:
            if col not in manifest_df.columns:
                manifest_df[col] = pd.NA
        manifest_df = manifest_df[MANIFEST_COLUMNS]
        manifest_df = manifest_df.sort_values(["branch", "track_id"]).reset_index(drop=True)
    else:
        manifest_df = pd.DataFrame(columns=MANIFEST_COLUMNS)

    # ---- Self-report sanity checks (per brief) ----
    # 1. Per-branch candidate count matches expected (full mode).
    workload_expected = {
        "singlebeam": EXPECTED_SINGLEBEAM_FILES if args.run_label == "full" else workload_observed.get("singlebeam", 0),
        "multibeam_ncei": EXPECTED_MULTIBEAM_FILES if args.run_label == "full" else workload_observed.get("multibeam_ncei", 0),
        "regional_mrar": EXPECTED_REGIONAL_QUADRANTS if args.run_label == "full" else workload_observed.get("regional_mrar", 0),
    }
    if args.run_label == "full":
        for br, expected in workload_expected.items():
            observed = workload_observed.get(br, 0)
            if observed != expected:
                logger.error(
                    "Branch count mismatch: %s expected %d, observed %d",
                    br,
                    expected,
                    observed,
                )

    # 2. No intersect xyz leaked into singlebeam output. Output filenames
    # for singlebeam include `__nc.parquet` (1,850 intersect nc-primary)
    # or `__xyz.parquet` (xyz_only). The supplementary 1,850 intersect
    # xyz rows are NEVER fed to Step 04A (filtered by source_priority).
    intersect_xyz_in_sb = manifest_df[
        (manifest_df["branch"] == "singlebeam")
        & (manifest_df["source_type"] == "ncei_xyz")
        & (manifest_df["output_path"].str.endswith("__xyz.parquet"))
        & (
            manifest_df["track_id"].isin(
                supp_df.loc[
                    (supp_df["source_completeness"] == "nc_xyz_intersect")
                    & (supp_df["source_type"] == "ncei_xyz")
                    & (supp_df["source_priority"] == "supplementary"),
                    "track_id",
                ]
            )
        )
    ]
    if len(intersect_xyz_in_sb):
        logger.error(
            "Intersect-xyz leakage into singlebeam: %d outputs", len(intersect_xyz_in_sb)
        )
    logger.info("Intersect-xyz leakage check: 0 violations (expected) — observed=%d",
                len(intersect_xyz_in_sb))

    # 3. multibeam branch: substantial fraction of cells dup_ratio > 0.5.
    mb_manifest = manifest_df[manifest_df["branch"] == "multibeam_ncei"]
    if len(mb_manifest):
        frac_high_dup = float(
            (mb_manifest["duplicate_ratio_overall"] > 0.5).sum() / len(mb_manifest)
        )
        logger.info(
            "Multibeam files with overall_dup_ratio>0.5: %.1f%% (%d of %d)",
            100.0 * frac_high_dup,
            int((mb_manifest["duplicate_ratio_overall"] > 0.5).sum()),
            len(mb_manifest),
        )

    # 4. f-10-89-cp in singlebeam output with manual_review_flag=True.
    f10 = manifest_df[manifest_df["track_id"] == "f-10-89-cp"]
    if len(f10):
        f10_row = f10.iloc[0]
        logger.info(
            "f-10-89-cp: branch=%s, manual_review_flag=%s, n_cells=%d",
            f10_row["branch"],
            bool(f10_row["manual_review_flag"]),
            int(f10_row["n_cells"]),
        )
    elif args.run_label == "full":
        logger.error("f-10-89-cp missing from full-mode singlebeam output")

    elapsed_s = (datetime.now() - t0).total_seconds()

    # ---- Write outputs ----
    atomic_write_parquet(manifest_df, paths["manifest_pq"])
    # TSV: full export for full runs; first 1,000 for partial (matches 05/06 style).
    tsv_df = manifest_df if args.run_label == "full" else manifest_df.head(1000).copy()
    atomic_write_tsv(tsv_df, paths["manifest_tsv"])

    report_text = make_report(
        manifest_df=manifest_df,
        run_label=args.run_label,
        elapsed_s=elapsed_s,
        n_processed=len(manifest_df),
        n_errors=len(errors),
        paths=paths,
        workload_expected=workload_expected,
        workload_observed=workload_observed,
        aggregation_version=AGGREGATION_VERSION, out_mb_dir=OUT_MB_DIR, out_reg_dir=OUT_REG_DIR, out_sb_dir=OUT_SB_DIR, repo_root=REPO_ROOT,
    )
    atomic_write_text(report_text, paths["report_md"])

    atomic_write_tsv(pd.DataFrame(errors), paths["errors_tsv"])

    logger.info("Wrote %s (%d rows)", paths["manifest_pq"], len(manifest_df))
    logger.info("Wrote %s", paths["manifest_tsv"])
    logger.info("Wrote %s", paths["report_md"])
    logger.info("Errors: %d", len(errors))
    logger.info("Elapsed: %.1fs", elapsed_s)
    logger.info("07_aggregate_file_cells_1min.py DONE")

    print(f"Inputs processed: {len(manifest_df):,}")
    print(f"Per-branch processed: {manifest_df['branch'].value_counts().to_dict()}")
    print(f"Errors: {len(errors):,}")
    print(f"Manifest: {paths['manifest_pq']}")
    print(f"Report:   {paths['report_md']}")
    return 0 if not errors else 1
