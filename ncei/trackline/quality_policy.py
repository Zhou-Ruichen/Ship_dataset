#!/usr/bin/env python3
"""
12_apply_quality_policy.py

Step 06B — Apply enforced quality-policy rules to NCEI Step 04B branch
cells.

This script is a policy enforcer, not a cell merger. It consumes the
human-approved enforced rules TSV plus Step 04B/05B/06A sidecar evidence and
writes a sidecar quality manifest keyed by (branch, cell_id, lon_bin, lat_bin).
It does not mutate the Step 04B cell datasets, does not create cross-branch
merged cells, and does not read external grids.

Run from repo root (/mnt/data2/00-Data/ship):

    python -m ncei.trackline quality-policy --run-label sample --overwrite
    python -m ncei.trackline quality-policy --run-label full --confirm-full

Depth-bin filter semantics
--------------------------
`applies_to_depth_bin_filter` is parsed as exact half-open membership of
depth-bin left edges from the locked Step 06A bins
[0, 200, 500, 2000, 4000, 6000, 11500]. The filter string "0..200" matches
only ``depth_bin_lo == 0`` (the bin ``[0, 200)``); "500..6000" matches left
edges ``{500, 2000, 4000}`` (3 bins); and "2000..6000" matches ``{2000, 4000}``
(2 bins). The upper bound is exclusive on bin-left-edges so a filter ``lo..hi``
captures bathymetry depths in the half-open interval ``[lo, hi)``.

Latitude filters use a closed interval on 10° band left edges: ``"-70..-50"``
matches ``lat_band_10deg IN {-70, -60, -50}`` (3 bands). Per semantic lock
§1.2 the lat and depth filters use asymmetric conventions intentionally so
the rule notation reads naturally for both ("0..200" = shallow-only depth
band; "-70..-50" = 3 explicit lat bands).

Condition parser
----------------
The `condition_canonical` grammar is compiled to a small AST by a restricted
recursive-descent parser. It supports only identifiers from the locked grammar,
string/number/bool literals, comparisons, IN lists/ranges, NOT/AND/OR, and
parentheses. No Python eval is used.
"""

from __future__ import annotations

import logging

import argparse
import math
from datetime import datetime
from pathlib import Path
from typing import Sequence

import numpy as np
import pandas as pd
import pyarrow.dataset as ds

SCRIPT_DIR = Path(__file__).parent.resolve()
ROOT_DIR = SCRIPT_DIR.parent  # ncei/
REPO_ROOT = ROOT_DIR.parent   # ship/

from _common.cells import compute_lat_band
from .quality_inputs import BRANCHES, branch_cells_dir, read_required_parquet
from .branch_overlap import cross_overlap_paths, run_branch_overlap
from .source_overlap import run_source_overlap
from .run_labels import suffix_for_run

from _common.file_io import atomic_write_parquet, atomic_write_text, atomic_write_tsv
from _common.script_utils import setup_logging
from .quality_policy_report import make_report
from .policy_rules import (
    DEPTH_BINS,
    Rule,
    load_rules,
    safe_bool_series,
)
from .policy_evidence import (
    EvalContext,
    SliceTables,
    right_open_bins,
)

DERIVED_DIR = ROOT_DIR / "derived"
DOCS_DIR = ROOT_DIR / "docs"
LOG_DIR = ROOT_DIR / "output" / "logs"
RULES_PATH = SCRIPT_DIR / "config" / "quality_policy_enforced_rules.tsv"

CALIBRATION_DIR = DERIVED_DIR / "quality_policy_calibration_1min"
CROSS_OVERLAP_CELLS = DERIVED_DIR / "cross_branch_overlap_1min" / "cross_overlap_cells.parquet"

EXPECTED_FULL_ROWS = {
    "singlebeam": 14_611_054,
    "multibeam_ncei": 5_960,
    "regional_mrar": 9_019_383,
}
BRANCH_ROLE = {
    "singlebeam": "supplementary_coverage",
    "multibeam_ncei": "multibeam_supplement",
    "regional_mrar": "regional_experiment",
}
PAIR_BRANCHES = {
    "mb_vs_mrar": ("multibeam_ncei", "regional_mrar"),
    "mb_vs_sb": ("multibeam_ncei", "singlebeam"),
    "mrar_vs_sb": ("regional_mrar", "singlebeam"),
}

VALID_RUN_LABELS = ("sample", "test100", "full")
POLICY_ENFORCE_VERSION = "ncei_policy_enforce_v0.1.0"


# Sample mode keeps enough rows to exercise all branches without producing a
# large sidecar. The branch-specific 50/2000/5000 targets mirror the brief's
# requested small stratified sample sizes.
SAMPLE_TARGETS = {
    "sample": {"singlebeam": 5_000, "multibeam_ncei": 50, "regional_mrar": 2_000},
    "test100": {"singlebeam": 100_000, "multibeam_ncei": 5_960, "regional_mrar": 100_000},
}

REQUIRED_CELL_COLUMNS = [
    "branch",
    "cell_id",
    "lon_bin",
    "lat_bin",
    "lon_center",
    "lat_center",
    "median_depth_m",
    "n_track_cells",
    "n_unique_triples_total",
    "n_points_pass_total",
    "duplicate_ratio_cell",
    "manual_review_any",
    "manual_review_unique_triples_share",
]
OPTIONAL_CELL_COLUMNS = ["lat_band_10deg"]

OUTPUT_COLUMNS = [
    "branch",
    "cell_id",
    "lon_bin",
    "lat_bin",
    "quality_tier",
    "evidence_class",
    "validation_weight",
    "branch_role",
    "use_for_primary_validation",
    "use_for_supplementary_validation",
    "use_for_regional_experiment",
    "sensitivity_only_flag",
    "exclude_from_primary",
    "exclusion_or_review_reason",
    "matched_rule_id",
    "matched_rule_priority",
    "applied_rule_description",
    "rule_version",
    "n_unique_triples_total",
    "n_points_pass_total",
    "duplicate_ratio_cell",
    "n_track_cells",
    "manual_review_any",
    "manual_review_unique_triples_share",
    "low_evidence_flag",
    "overlap_evidence_class",
    "n_cross_branch_overlap",
    "lat_band_10deg",
    "depth_bin",
    "auv_sentry_flag",
    "source_risk_class",
]


# ---------------------------------------------------------------------------
# Path / logging / atomic-write helpers
# ---------------------------------------------------------------------------
def output_dir_for_run(run_label: str) -> Path:
    return DERIVED_DIR / f"quality_flags_1min{suffix_for_run(run_label)}"


def output_paths(run_label: str) -> dict[str, Path]:
    suffix = suffix_for_run(run_label)
    out_dir = output_dir_for_run(run_label)
    return {
        "out_dir": out_dir,
        "flags_parquet": out_dir / "cell_quality_flags_1min.parquet",
        "flags_tsv": out_dir / "cell_quality_flags_1min.tsv",
        "summary_branch": out_dir / "quality_summary_by_branch.parquet",
        "summary_lat_depth": out_dir / "quality_summary_by_lat_depth.parquet",
        "summary_rule": out_dir / "quality_summary_by_rule.parquet",
        "summary_evidence": out_dir / "quality_summary_by_evidence_class.parquet",
        "report": DOCS_DIR / f"step06b_cell_quality_flags_report{suffix}.md",
        "log": LOG_DIR / f"12_apply_quality_policy{suffix}.log",
    }


def existing_outputs(paths: dict[str, Path]) -> list[Path]:
    return [path for key, path in paths.items() if key not in {"out_dir", "log"} and path.exists()]


# ---------------------------------------------------------------------------
# Binning / sampling helpers
# ---------------------------------------------------------------------------
def add_depth_bins(cells: pd.DataFrame) -> pd.DataFrame:
    out = cells.copy()
    clipped = pd.to_numeric(out["median_depth_m"], errors="coerce").clip(lower=0.0, upper=11500.0)
    bins = right_open_bins(clipped, DEPTH_BINS)
    out["depth_bin_lo"] = bins["lo"].astype("Int64")
    out["depth_bin_hi"] = bins["hi"].astype("Int64")
    out["depth_bin"] = out["depth_bin_lo"].astype("Int64")
    return out


def stratified_sample(df: pd.DataFrame, branch: str, run_label: str) -> pd.DataFrame:
    if run_label == "full" or df.empty:
        return df.reset_index(drop=True)
    target = SAMPLE_TARGETS.get(run_label, {}).get(branch, len(df))
    if len(df) <= target:
        return df.reset_index(drop=True)
    strata = ["lat_band_10deg", "depth_bin_lo"]
    base = max(1, math.ceil(target / max(1, df[strata].drop_duplicates().shape[0])))
    sampled = (
        df.sort_values(strata + ["cell_id"])
        .groupby(strata, dropna=False, group_keys=False)
        .head(base)
        .head(target)
        .reset_index(drop=True)
    )
    if len(sampled) < target:
        remaining = df.loc[~df["cell_id"].isin(sampled["cell_id"])]
        sampled = pd.concat([sampled, remaining.sort_values("cell_id").head(target - len(sampled))], ignore_index=True)
    return sampled.reset_index(drop=True)


# ---------------------------------------------------------------------------
# Filter parser for applies_to_*_filter
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Restricted condition parser
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Rule model and slice lookup
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Input loading
# ---------------------------------------------------------------------------
def read_branch_cells(branch: str, run_label: str, logger: logging.Logger) -> pd.DataFrame:
    path = branch_cells_dir(branch, DERIVED_DIR)
    if not path.exists():
        raise FileNotFoundError(f"Step 04B cells dataset not found for {branch}: {path}")
    dataset = ds.dataset(str(path), format="parquet", partitioning="hive")
    names = set(dataset.schema.names)
    missing = [col for col in REQUIRED_CELL_COLUMNS if col not in names]
    if missing:
        raise ValueError(f"{path} missing Step 04B columns: {missing}")
    columns = [col for col in REQUIRED_CELL_COLUMNS + OPTIONAL_CELL_COLUMNS if col in names]
    df = dataset.to_table(columns=columns).to_pandas()
    if "lat_band_10deg" not in df.columns:
        df["lat_band_10deg"] = compute_lat_band(df["lat_center"], nullable=True)
    df["branch"] = df["branch"].astype(str)
    got = set(df["branch"].dropna().unique().tolist())
    if got != {branch}:
        raise ValueError(f"{branch}: hive read returned unexpected branch values: {sorted(got)}")
    df = add_depth_bins(df)
    df["manual_review_any"] = df["manual_review_any"].where(df["manual_review_any"].notna(), False).astype(bool)
    df["manual_review_unique_triples_share"] = pd.to_numeric(df["manual_review_unique_triples_share"], errors="coerce").fillna(0.0)
    for col in ["lon_bin", "lat_bin", "n_unique_triples_total", "n_points_pass_total", "n_track_cells"]:
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0).astype("int64")
    df["duplicate_ratio_cell"] = pd.to_numeric(df["duplicate_ratio_cell"], errors="coerce")
    full_count = len(df)
    if run_label == "full" and full_count != EXPECTED_FULL_ROWS[branch]:
        raise ValueError(f"{branch}: expected {EXPECTED_FULL_ROWS[branch]:,} full cells, got {full_count:,}")
    if run_label != "full" and full_count != EXPECTED_FULL_ROWS[branch]:
        logger.warning("%s: expected full row count %s but source has %s (sample mode warning only)", branch, EXPECTED_FULL_ROWS[branch], full_count)
    sampled = stratified_sample(df, branch, run_label)
    logger.info("%s: loaded %d Step 04B cells (%d after %s sampling)", branch, full_count, len(sampled), run_label)
    return sampled.reset_index(drop=True)


def read_cross_overlap_index(path: Path = CROSS_OVERLAP_CELLS) -> pd.DataFrame:
    cols = ["pair_label", "left_branch", "right_branch", "cell_id"]
    cross = read_required_parquet(path, cols)
    for col in cols:
        cross[col] = cross[col].astype(str)
    return cross


def annotate_cross_overlap(cells: pd.DataFrame, cross: pd.DataFrame) -> pd.DataFrame:
    if cross.empty:
        cells = cells.copy()
        cells["n_cross_branch_overlap"] = 0
        cells["in_cross_pair"] = ""
        return cells
    frames: list[pd.DataFrame] = []
    left = cross[["pair_label", "left_branch", "cell_id"]].rename(columns={"left_branch": "branch"})
    right = cross[["pair_label", "right_branch", "cell_id"]].rename(columns={"right_branch": "branch"})
    frames.extend([left, right])
    long = pd.concat(frames, ignore_index=True)
    grouped = (
        long.groupby(["branch", "cell_id"], sort=False)
        .agg(
            n_cross_branch_overlap=("pair_label", "size"),
            in_cross_pair=("pair_label", lambda s: "|".join(sorted(set(map(str, s))))),
        )
        .reset_index()
    )
    out = cells.merge(grouped, on=["branch", "cell_id"], how="left")
    out["n_cross_branch_overlap"] = pd.to_numeric(out["n_cross_branch_overlap"], errors="coerce").fillna(0).astype("int64")
    out["in_cross_pair"] = out["in_cross_pair"].fillna("").astype(str)
    return out


# ---------------------------------------------------------------------------
# Rule application and derived policy fields
# ---------------------------------------------------------------------------
def rule_filter_mask(cells: pd.DataFrame, rule: Rule) -> pd.Series:
    mask = pd.Series(True, index=cells.index, dtype=bool)
    if rule.applies_to_branch != "*":
        mask &= cells["branch"].astype(str).eq(rule.applies_to_branch)
    if rule.lat_filter is not None:
        mask &= cells["lat_band_10deg"].isin(rule.lat_filter)
    if rule.depth_filter is not None:
        mask &= cells["depth_bin"].isin(rule.depth_filter)
    return mask.fillna(False).astype(bool)


def apply_first_match_rules(cells: pd.DataFrame, rules: list[Rule], tables: SliceTables, logger: logging.Logger) -> pd.DataFrame:
    out = cells.copy()
    out["matched_rule_id"] = pd.NA
    out["matched_rule_priority"] = pd.Series(pd.NA, index=out.index, dtype="Int64")
    out["quality_tier"] = pd.NA
    out["validation_weight"] = np.nan
    out["exclude_from_primary"] = pd.NA
    out["applied_rule_description"] = ""

    matched = pd.Series(False, index=out.index, dtype=bool)
    for rule in rules:
        ctx = EvalContext(out, tables, rule)
        mask_filter = rule_filter_mask(out, rule)
        if not mask_filter.any():
            logger.info("Rule %02s %-35s matched 0 cells (filter empty)", rule.priority, rule.rule_id)
            continue
        mask_cond = safe_bool_series(rule.ast.eval(out, ctx), out.index)
        mask = (~matched) & mask_filter & mask_cond
        n = int(mask.sum())
        if n:
            out.loc[mask, "matched_rule_id"] = rule.rule_id
            out.loc[mask, "matched_rule_priority"] = int(rule.priority or 99)
            out.loc[mask, "quality_tier"] = rule.candidate_tier
            out.loc[mask, "validation_weight"] = rule.recommended_weight
            out.loc[mask, "exclude_from_primary"] = rule.exclude_from_primary
            out.loc[mask, "applied_rule_description"] = rule.description
            matched |= mask
        logger.info("Rule %02s %-35s matched %d cells", rule.priority, rule.rule_id, n)

    default_mask = ~matched
    if default_mask.any():
        out.loc[default_mask, "matched_rule_id"] = "default_unmatched"
        out.loc[default_mask, "matched_rule_priority"] = 99
        out.loc[default_mask, "quality_tier"] = "low_confidence"
        out.loc[default_mask, "validation_weight"] = 0.25
        out.loc[default_mask, "exclude_from_primary"] = False
        out.loc[default_mask, "applied_rule_description"] = "No enforced rule matched; default low_confidence safeguard."
    logger.info("Default unmatched safeguard assigned %d cells", int(default_mask.sum()))
    return out


def add_policy_sidecars(cells: pd.DataFrame) -> pd.DataFrame:
    out = cells.copy()
    within = pd.to_numeric(out["n_track_cells"], errors="coerce").fillna(0) >= 2
    cross = pd.to_numeric(out["n_cross_branch_overlap"], errors="coerce").fillna(0) >= 1
    out["evidence_class"] = np.select(
        [within & cross, within, cross],
        ["both", "within", "cross"],
        default="none",
    )
    out["low_evidence_flag"] = out["evidence_class"].eq("none")
    out["overlap_evidence_class"] = out["evidence_class"]

    out["branch_role"] = out["branch"].map(BRANCH_ROLE).fillna("")
    out["sensitivity_only_flag"] = out["quality_tier"].eq("review_or_sensitivity_only")
    out["auv_sentry_flag"] = out["matched_rule_id"].eq("mb_v0_highdup_sentry_downweight")

    out["source_risk_class"] = ""
    out.loc[out["auv_sentry_flag"], "source_risk_class"] = "auv_sentry_highdup"
    out.loc[out["matched_rule_id"].eq("any_v0_dup_heavy_downweight") & ~out["auv_sentry_flag"], "source_risk_class"] = "high_dup_unsupported"
    out.loc[out["low_evidence_flag"] & out["source_risk_class"].eq(""), "source_risk_class"] = "low_evidence"

    usable_tier_primary = out["quality_tier"].isin(["high_confidence", "medium_confidence"])
    usable_tier_supp = out["quality_tier"].isin(["high_confidence", "medium_confidence", "low_confidence"])
    out["use_for_primary_validation"] = out["branch_role"].ne("regional_experiment") & (~out["exclude_from_primary"].astype(bool)) & usable_tier_primary
    out["use_for_supplementary_validation"] = (~out["exclude_from_primary"].astype(bool)) & usable_tier_supp
    # Regional experiments are a separate analysis stream: all M.rar cells with
    # nonzero policy weight remain eligible for that stream even when their tier
    # is review_or_sensitivity_only. Primary-validation exclusion is controlled
    # independently by exclude_from_primary.
    out["use_for_regional_experiment"] = out["branch_role"].eq("regional_experiment") & (pd.to_numeric(out["validation_weight"], errors="coerce") > 0)

    out["exclusion_or_review_reason"] = ""
    excl = out["exclude_from_primary"].astype(bool)
    review = out["quality_tier"].eq("review_or_sensitivity_only")
    out.loc[excl & review, "exclusion_or_review_reason"] = out.loc[excl & review, "matched_rule_id"].astype(str) + ":sensitivity_only"
    out.loc[excl & ~review, "exclusion_or_review_reason"] = out.loc[excl & ~review, "matched_rule_id"].astype(str) + ":excluded_from_primary"
    out.loc[~excl & review, "exclusion_or_review_reason"] = out.loc[~excl & review, "matched_rule_id"].astype(str) + ":review_only"

    out["rule_version"] = POLICY_ENFORCE_VERSION
    return out


def enforce_output_schema(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    for col in OUTPUT_COLUMNS:
        if col not in out.columns:
            out[col] = pd.NA
    out = out[OUTPUT_COLUMNS]
    int_cols = [
        "lon_bin",
        "lat_bin",
        "matched_rule_priority",
        "n_unique_triples_total",
        "n_points_pass_total",
        "n_track_cells",
        "n_cross_branch_overlap",
        "lat_band_10deg",
        "depth_bin",
    ]
    for col in int_cols:
        out[col] = pd.to_numeric(out[col], errors="coerce").fillna(0).astype("int64")
    bool_cols = [
        "use_for_primary_validation",
        "use_for_supplementary_validation",
        "use_for_regional_experiment",
        "sensitivity_only_flag",
        "exclude_from_primary",
        "manual_review_any",
        "low_evidence_flag",
        "auv_sentry_flag",
    ]
    for col in bool_cols:
        # Coerce to bool without triggering pandas 2.x silent-downcasting
        # FutureWarning. Mapping via .map(bool) on object/nullable columns
        # yields a plain Python-bool object series, then astype(bool) lands
        # at the final numpy bool dtype.
        series = out[col]
        if series.dtype == bool:
            continue
        out[col] = series.where(series.notna(), False).astype(bool)
    float_cols = ["validation_weight", "duplicate_ratio_cell", "manual_review_unique_triples_share"]
    for col in float_cols:
        out[col] = pd.to_numeric(out[col], errors="coerce")
    str_cols = [col for col in OUTPUT_COLUMNS if col not in int_cols + bool_cols + float_cols]
    for col in str_cols:
        out[col] = out[col].fillna("").astype(str)
    return out


# ---------------------------------------------------------------------------
# Invariants, summaries, report
# ---------------------------------------------------------------------------
def validate_invariants(flags: pd.DataFrame, first_match_rules: list[Rule], invariant_rules: list[Rule], logger: logging.Logger) -> list[str]:
    lines: list[str] = []
    manual_only_first_match = [
        r.rule_id for r in first_match_rules if r.condition_canonical.strip().upper() in {"MANUAL_REVIEW_ANY == TRUE", "MANUAL_REVIEW_ANY==TRUE"}
    ]
    if manual_only_first_match:
        raise AssertionError(f"manual_review-only first-match rules are forbidden: {manual_only_first_match}")
    lines.append("PASS: no manual_review_any-only first_match rule can exclude or upgrade cells")
    logger.info(lines[-1])

    invariant_ids = [r.rule_id for r in invariant_rules]
    if invariant_ids != ["manual_review_not_exclusion"]:
        raise AssertionError(f"expected only manual_review_not_exclusion invariant, got {invariant_ids}")
    lines.append("PASS: manual_review_not_exclusion is invariant-only and not used for tier assignment")
    logger.info(lines[-1])

    zero_weight = int((pd.to_numeric(flags["validation_weight"], errors="coerce") == 0).sum())
    if zero_weight:
        logger.warning("Invariant warning: %d cells have validation_weight == 0 (not raised per brief allowance)", zero_weight)
        lines.append(f"WARN: {zero_weight} cells have validation_weight == 0")
    else:
        lines.append("PASS: no cells have validation_weight == 0")
        logger.info(lines[-1])

    mrar = flags[flags["branch"] == "regional_mrar"]
    if not mrar.empty:
        share_excluded = float(mrar["exclude_from_primary"].mean())
        if share_excluded < 0.99:
            raise AssertionError(f"regional_mrar exclude_from_primary share {share_excluded:.4f} < 0.99")
        lines.append(f"PASS: regional_mrar exclude_from_primary share = {share_excluded:.4f} (>=0.99)")
        logger.info(lines[-1])

    sentry = flags[flags["matched_rule_id"] == "mb_v0_highdup_sentry_downweight"]
    if not sentry.empty:
        ok = sentry["auv_sentry_flag"].all() and sentry["source_risk_class"].eq("auv_sentry_highdup").all()
        if not bool(ok):
            raise AssertionError("AUV Sentry rule matches without required auv_sentry_flag/source_risk_class")
    lines.append(f"PASS: AUV Sentry rule sidecars correct (matched cells={len(sentry)})")
    logger.info(lines[-1])
    return lines


def build_summaries(flags: pd.DataFrame) -> dict[str, pd.DataFrame]:
    by_branch = (
        flags.groupby(["branch", "quality_tier", "branch_role", "use_for_primary_validation", "use_for_supplementary_validation", "use_for_regional_experiment"], dropna=False)
        .agg(
            n_cells=("cell_id", "size"),
            mean_weight=("validation_weight", "mean"),
            n_auv_sentry=("auv_sentry_flag", "sum"),
            n_low_evidence=("low_evidence_flag", "sum"),
        )
        .reset_index()
    )
    by_lat_depth = (
        flags.groupby(["branch", "lat_band_10deg", "depth_bin", "quality_tier"], dropna=False)
        .agg(n_cells=("cell_id", "size"), mean_weight=("validation_weight", "mean"))
        .reset_index()
        .sort_values(["branch", "lat_band_10deg", "depth_bin", "quality_tier"])
    )
    by_rule = (
        flags.groupby(["matched_rule_priority", "matched_rule_id", "quality_tier", "exclude_from_primary"], dropna=False)
        .agg(n_cells=("cell_id", "size"), mean_weight=("validation_weight", "mean"), n_auv_sentry=("auv_sentry_flag", "sum"))
        .reset_index()
        .sort_values(["matched_rule_priority", "matched_rule_id"])
    )
    by_evidence = (
        flags.groupby(["branch", "evidence_class", "quality_tier"], dropna=False)
        .agg(n_cells=("cell_id", "size"), mean_weight=("validation_weight", "mean"))
        .reset_index()
        .sort_values(["branch", "evidence_class", "quality_tier"])
    )
    return {
        "summary_branch": by_branch,
        "summary_lat_depth": by_lat_depth,
        "summary_rule": by_rule,
        "summary_evidence": by_evidence,
    }


def tsv_subset(flags: pd.DataFrame, run_label: str) -> pd.DataFrame:
    if run_label != "full":
        return flags
    return flags.sort_values(["branch", "lat_band_10deg", "depth_bin", "cell_id"]).groupby("branch", group_keys=False).head(1000)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def run_policy(args: argparse.Namespace, cross_overlap_cells: Path) -> int:
    paths = output_paths(args.run_label)
    logger = setup_logging(paths["log"], "ncei_apply_quality_policy")
    t0 = datetime.now()

    logger.info("=" * 60)
    logger.info("12_apply_quality_policy.py START")
    logger.info("Args: %s", vars(args))
    logger.info("Policy enforce version: %s", POLICY_ENFORCE_VERSION)

    if args.run_label == "full" and not args.confirm_full:
        logger.error("ABORTED: --run-label=full requires --confirm-full")
        return 2
    if Path.cwd().resolve() != REPO_ROOT:
        logger.warning("Expected to run from repo root %s; current cwd is %s", REPO_ROOT, Path.cwd().resolve())

    if not args.overwrite:
        exists = existing_outputs(paths)
        if exists:
            logger.error("ABORTED: outputs exist; use --overwrite. Existing: %s", exists)
            return 2

    try:
        first_match_rules, invariant_rules = load_rules(RULES_PATH)
        logger.info("Loaded %d first_match rules + %d invariant rules from %s", len(first_match_rules), len(invariant_rules), RULES_PATH)
        tables = SliceTables.load(args.calibration_dir)
        cross = read_cross_overlap_index(cross_overlap_cells)
        logger.info("Loaded %d Step 05B cross-overlap rows", len(cross))

        branch_frames: list[pd.DataFrame] = []
        for branch in BRANCHES:
            cells = read_branch_cells(branch, args.run_label, logger)
            cells = annotate_cross_overlap(cells, cross)
            flagged = apply_first_match_rules(cells, first_match_rules, tables, logger)
            flagged = add_policy_sidecars(flagged)
            flagged = enforce_output_schema(flagged)
            branch_frames.append(flagged)
            spot = flagged.iloc[0] if not flagged.empty else None
            if spot is not None:
                logger.info("Spot-check %s: cell_id=%s rule=%s weight=%.3f", branch, spot["cell_id"], spot["matched_rule_id"], spot["validation_weight"])

        flags = pd.concat(branch_frames, ignore_index=True, copy=False) if branch_frames else pd.DataFrame(columns=OUTPUT_COLUMNS)
        flags = enforce_output_schema(flags)
        invariant_lines = validate_invariants(flags, first_match_rules, invariant_rules, logger)
        summaries = build_summaries(flags)

        elapsed_s = (datetime.now() - t0).total_seconds()
        report_text = make_report(
            run_label=args.run_label, elapsed_s=elapsed_s, flags=flags, summaries=summaries,
            invariant_lines=invariant_lines, paths=paths, calibration_dir=args.calibration_dir,
            cross_overlap_cells=cross_overlap_cells,
            policy_enforce_version=POLICY_ENFORCE_VERSION, repo_root=REPO_ROOT, rules_path=RULES_PATH,
        )

        atomic_write_parquet(flags, paths["flags_parquet"])
        atomic_write_tsv(tsv_subset(flags, args.run_label), paths["flags_tsv"])
        atomic_write_parquet(summaries["summary_branch"], paths["summary_branch"])
        atomic_write_parquet(summaries["summary_lat_depth"], paths["summary_lat_depth"])
        atomic_write_parquet(summaries["summary_rule"], paths["summary_rule"])
        atomic_write_parquet(summaries["summary_evidence"], paths["summary_evidence"])
        atomic_write_text(report_text, paths["report"])

        logger.info("Wrote %s (%d rows)", paths["flags_parquet"], len(flags))
        logger.info("Wrote %s (%d rows)", paths["flags_tsv"], len(tsv_subset(flags, args.run_label)))
        logger.info("Wrote summary parquets under %s", paths["out_dir"])
        logger.info("Wrote %s", paths["report"])
        logger.info("Elapsed: %.1fs", elapsed_s)
        logger.info("12_apply_quality_policy.py DONE")

        print(f"Cell quality flags: {paths['flags_parquet']} ({len(flags):,} rows)")
        print(f"Rule summary:       {paths['summary_rule']}")
        print(f"Report:             {paths['report']}")
        return 0

    except Exception as exc:  # noqa: BLE001 - pipeline top-level guard
        logger.exception("ABORTED with error: %r", exc)
        return 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m ncei.trackline quality-policy",
        description="Compute overlap residuals and apply the approved cell quality policy.",
    )
    parser.add_argument("--run-label", choices=VALID_RUN_LABELS, default="sample")
    parser.add_argument("--limit-files-per-branch", type=int, help="Cap within-branch file inputs for sample/test100.")
    parser.add_argument("--limit-rows-per-pair", type=int, help="Cap cross-branch overlaps for sample/test100.")
    parser.add_argument("--calibration-dir", type=Path, default=CALIBRATION_DIR, help="Frozen calibration tables.")
    parser.add_argument("--confirm-full", action="store_true")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)
    if args.run_label == "full" and not args.confirm_full:
        parser.error("--run-label=full requires --confirm-full")
    for stage in (run_source_overlap, run_branch_overlap):
        status = stage(args)
        if status:
            return status
    # Sample overlap tables cap the pair counts. Policy evidence still uses
    # the complete cross-branch table, as in the original sample policy run.
    cross_cells = cross_overlap_paths("full")["cells_pq"] if args.run_label == "full" else CROSS_OVERLAP_CELLS
    return run_policy(args, cross_cells)
