"""Assemble strict, expanded and supplementary validation cell tables."""

from __future__ import annotations

from typing import Sequence

import pandas as pd

from _common.script_utils import ensure_columns

CORE_COLUMNS = [
    "cell_id",
    "lon_bin",
    "lat_bin",
    "lon_center",
    "lat_center",
    "lat_band_10deg",
    "source_provider",
    "branch",
    "branch_role",
    "representative_depth_m",
    "validation_weight",
    "quality_tier",
    "evidence_class",
    "auv_sentry_flag",
    "source_risk_class",
    "n_unique_triples_total",
    "n_points_pass_total",
    "n_track_cells",
    "duplicate_ratio_cell",
    "n_tracks",
    "manual_review_any",
    "low_evidence_flag",
    "n_cross_branch_overlap",
    "depth_bin",
    "sensitivity_only_flag",
    "precedence_resolution",
    "final_primary_source",
    "source_dataset",
    "dominant_file_id",
    "enforced_rules_version",
    "merge_version",
    "validation_product_version",
]


EXPANDED_EXTRA_COLUMNS = ["expanded_fill"]


CATALOG_EXTRA_COLUMNS = ["product_label", "product_membership"]


INCLUDE_EXPANDED_SB_MEMBERSHIP_IN_CATALOG = True


def normalize_common_dtypes(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    int_cols = [
        "lon_bin",
        "lat_bin",
        "lat_band_10deg",
        "n_unique_triples_total",
        "n_points_pass_total",
        "n_track_cells",
        "n_tracks",
        "n_cross_branch_overlap",
        "depth_bin",
    ]
    bool_cols = [
        "auv_sentry_flag",
        "manual_review_any",
        "low_evidence_flag",
        "sensitivity_only_flag",
        "expanded_fill",
    ]
    float_cols = ["lon_center", "lat_center", "representative_depth_m", "validation_weight", "duplicate_ratio_cell"]
    for col in int_cols:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce").astype("Int64")
    for col in bool_cols:
        if col in out.columns:
            out[col] = out[col].where(out[col].notna(), False).astype(bool)
    for col in float_cols:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce")
    str_cols = [c for c in out.columns if c not in set(int_cols + bool_cols + float_cols)]
    for col in str_cols:
        out[col] = out[col].fillna("").astype(str)
    return out


def core_frame(df: pd.DataFrame, extra_cols: Sequence[str] = ()) -> pd.DataFrame:
    return normalize_common_dtypes(ensure_columns(df, [*CORE_COLUMNS, *extra_cols]))


def build_strict_primary(jamstec: pd.DataFrame, ncei_mb: pd.DataFrame) -> pd.DataFrame:
    mb_primary = ncei_mb[ncei_mb["use_for_primary_validation"].fillna(False).astype(bool)].copy()
    jam = jamstec.copy()
    overlap = set(jam["cell_id"]) & set(mb_primary["cell_id"])
    if overlap:
        raise AssertionError(
            "JAMSTEC × NCEI mb primary cell overlap is non-zero "
            f"({len(overlap):,}); precedence requires human re-confirmation"
        )
    out = pd.concat([jam, mb_primary], ignore_index=True, copy=False)
    out["final_primary_source"] = out["source_provider"]
    out["precedence_resolution"] = ""
    return core_frame(out)


def build_expanded_primary(strict_primary: pd.DataFrame, singlebeam: pd.DataFrame) -> pd.DataFrame:
    sb_primary = singlebeam[singlebeam["use_for_primary_validation"].fillna(False).astype(bool)].copy()
    strict_ids = set(strict_primary["cell_id"])
    strict_provider_by_cell = strict_primary.set_index("cell_id")["source_provider"].to_dict()

    # Label strict rows that win over NCEI singlebeam candidates.
    out_base = strict_primary.copy()
    sb_ids = set(sb_primary["cell_id"])
    strict_conflict = out_base["cell_id"].isin(sb_ids)
    out_base["precedence_resolution"] = ""
    out_base.loc[strict_conflict & out_base["source_provider"].eq("jamstec"), "precedence_resolution"] = "jamstec_over_sb"
    out_base.loc[strict_conflict & out_base["source_provider"].eq("ncei_multibeam"), "precedence_resolution"] = "ncei_mb_over_sb"
    out_base["expanded_fill"] = False
    out_base["final_primary_source"] = out_base["source_provider"]

    sb_fill = sb_primary[~sb_primary["cell_id"].isin(strict_ids)].copy()
    sb_fill["expanded_fill"] = True
    sb_fill["precedence_resolution"] = ""
    sb_fill["final_primary_source"] = "ncei_singlebeam"

    # Defensive annotation used later by the catalog for sb rows that lose.
    sb_primary["_precedence_loser"] = sb_primary["cell_id"].map(
        lambda c: "superseded_by_jamstec" if strict_provider_by_cell.get(c) == "jamstec" else (
            "superseded_by_ncei_mb" if strict_provider_by_cell.get(c) == "ncei_multibeam" else ""
        )
    )

    expanded = pd.concat([out_base, sb_fill], ignore_index=True, copy=False)
    expanded = core_frame(expanded, EXPANDED_EXTRA_COLUMNS)
    duplicate_count = int(expanded["cell_id"].duplicated().sum())
    if duplicate_count:
        raise AssertionError(f"expanded_primary_ship_cells has duplicate cell_id rows: {duplicate_count:,}")
    return expanded


def annotate_sb_precedence_for_catalog(singlebeam: pd.DataFrame, expanded: pd.DataFrame, strict_primary: pd.DataFrame) -> pd.DataFrame:
    out = singlebeam.copy()
    expanded_provider = expanded.set_index("cell_id")["source_provider"].to_dict()
    strict_provider = strict_primary.set_index("cell_id")["source_provider"].to_dict()

    def final_source(cell_id: str) -> str:
        provider = expanded_provider.get(cell_id, "")
        return "ncei_singlebeam" if provider == "ncei_singlebeam" else provider

    def resolution(cell_id: str) -> str:
        provider = strict_provider.get(cell_id, "")
        if provider == "jamstec":
            return "superseded_by_jamstec"
        if provider == "ncei_multibeam":
            return "superseded_by_ncei_mb"
        return ""

    out["final_primary_source"] = out["cell_id"].map(final_source).fillna("")
    out["precedence_resolution"] = out["cell_id"].map(resolution).fillna("")
    return out


def annotate_mrar_parallel(mrar: pd.DataFrame, expanded: pd.DataFrame) -> pd.DataFrame:
    out = mrar.copy()
    winners = expanded.set_index("cell_id")["source_provider"].to_dict()

    def parallel_label(cell_id: str) -> str:
        provider = winners.get(cell_id, "")
        if provider == "jamstec":
            return "primary_jamstec_regional_mrar_parallel"
        if provider == "ncei_multibeam":
            return "primary_mb_regional_mrar_parallel"
        if provider == "ncei_singlebeam":
            return "primary_sb_regional_mrar_parallel"
        return ""

    out["precedence_resolution"] = out["cell_id"].map(parallel_label).fillna("")
    out["final_primary_source"] = ""
    return out


def build_catalog(
    strict_primary: pd.DataFrame,
    expanded: pd.DataFrame,
    supplementary: pd.DataFrame,
    regional: pd.DataFrame,
) -> pd.DataFrame:
    strict = strict_primary.copy()
    strict["product_label"] = "strict_primary_multibeam"
    strict["product_membership"] = "strict_primary_multibeam"
    strict["final_primary_source"] = strict["source_provider"]

    supp = supplementary.copy()
    supp["product_label"] = "supplementary_singlebeam"
    supp["product_membership"] = "supplementary_singlebeam"

    reg = regional.copy()
    reg["product_label"] = "regional_mrar_experiment"
    reg["product_membership"] = "regional_mrar_experiment"

    frames = [strict, supp, reg]
    if INCLUDE_EXPANDED_SB_MEMBERSHIP_IN_CATALOG:
        expanded_sb = expanded[expanded["source_provider"].eq("ncei_singlebeam")].copy()
        expanded_sb["product_label"] = "supplementary_singlebeam"
        expanded_sb["product_membership"] = "expanded_primary_ship"
        frames.append(expanded_sb)

    out = pd.concat(frames, ignore_index=True, copy=False)
    return core_frame(out, CATALOG_EXTRA_COLUMNS)
