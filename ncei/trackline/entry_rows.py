"""Assemble NCEI point quality manifest rows from upstream sources."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]


ALLOWED_DEPTH_SIGN_RAW = ("mostly_positive", "mostly_negative")


def repo_relative(path_or_str: object) -> Optional[str]:
    """Convert a possibly dataset-root-relative or absolute path to
    repo-root-relative (prefix `ncei/`).
    """
    if path_or_str is None:
        return None
    if isinstance(path_or_str, float) and np.isnan(path_or_str):
        return None
    s = str(path_or_str)
    if not s or s.lower() == "nan":
        return None
    p = Path(s)
    if p.is_absolute():
        try:
            return str(p.relative_to(REPO_ROOT))
        except ValueError:
            return s
    # Dataset-root-relative path (e.g. "tracklines_nc/64018.nc" or
    # "derived/singlebeam/points_raw/64018__nc.parquet") → prefix "ncei/".
    if s.startswith("ncei/"):
        return s
    return f"ncei/{s}"


def build_entry_rows(
    trackline_df: pd.DataFrame,
    nc_sb_df: pd.DataFrame,
    xyz_df: pd.DataFrame,
    mrar_audit_df: pd.DataFrame,
    logger: logging.Logger,
    *,
    checked_singlebeam: Path,
    checked_multibeam: Path,
    checked_mrar: Path,
    mrar_points: Path,
) -> pd.DataFrame:
    """Compose the 7,403-row bathymetry entry manifest from upstream sources.

    Counts populated post-point-check are left as <NA>; the caller fills
    them in after running each entry through the per-point quality check.
    """
    # Index upstream per-track manifests by (track_id, source_completeness)
    # so we can join n_clipped + n_points_out cheaply.
    nc_sb_idx = nc_sb_df.set_index("track_id")[
        ["n_points_out", "n_clipped", "output_path"]
    ]
    xyz_idx = xyz_df.set_index("track_id")[
        [
            "source_completeness",
            "instrument_class_pred",
            "n_points_out",
            "n_clipped",
            "output_path",
        ]
    ]

    rows: list[dict] = []

    # --- ncei_nc rows (1,850 primary + 168 skip) ---------------------------
    nc_mask = trackline_df["source_type"] == "ncei_nc"
    for _, t in trackline_df[nc_mask].iterrows():
        track_id = str(t["track_id"])
        sc = str(t["source_completeness"])
        instr_pred = str(t["instrument_class_pred"])
        has_depth = bool(t["has_depth"])
        depth_sign = str(t["depth_sign_raw"])

        usable = (
            has_depth
            and depth_sign in ALLOWED_DEPTH_SIGN_RAW
        )

        if usable:
            # Primary (nc-sb has highest priority; nc-mb does not exist in the
            # nc archive per upstream classifier, but defensive: keep
            # instrument_class_pred verbatim).
            n_points_in = (
                int(nc_sb_idx.loc[track_id, "n_points_out"])
                if track_id in nc_sb_idx.index
                else None
            )
            n_clipped = (
                int(nc_sb_idx.loc[track_id, "n_clipped"])
                if track_id in nc_sb_idx.index
                else 0
            )
            output_rel = (
                str(nc_sb_idx.loc[track_id, "output_path"])
                if track_id in nc_sb_idx.index
                else None
            )
            row = {
                "track_id": track_id,
                "source_type": "ncei_nc",
                "source_completeness": sc,
                "input_path": repo_relative(output_rel),
                "instrument_class_pred": instr_pred,
                "bathymetry_eligible": True,
                "source_priority": "primary",
                "use_for_primary_bathymetry": True,
                "use_for_supplementary_bathymetry": False,
                "skip_reason": None,
                "depth_anomaly_flag": bool(n_clipped > 0),
                "n_points_in": n_points_in,
                "output_path_planned": str(
                    (checked_singlebeam / f"{track_id}__nc.parquet").relative_to(REPO_ROOT)
                ),
            }
        else:
            row = {
                "track_id": track_id,
                "source_type": "ncei_nc",
                "source_completeness": sc,
                "input_path": None,  # not standardized (skipped upstream)
                "instrument_class_pred": instr_pred,
                "bathymetry_eligible": False,
                "source_priority": "skip",
                "use_for_primary_bathymetry": False,
                "use_for_supplementary_bathymetry": False,
                "skip_reason": "no_usable_depth",
                "depth_anomaly_flag": False,
                "n_points_in": None,
                "output_path_planned": None,
            }
        rows.append(row)

    # --- ncei_xyz rows (1,850 supplementary + 3,532 primary) ---------------
    xyz_mask = trackline_df["source_type"] == "ncei_xyz"
    for _, t in trackline_df[xyz_mask].iterrows():
        track_id = str(t["track_id"])
        sc = str(t["source_completeness"])
        instr_pred = str(t["instrument_class_pred"])

        # Per-track xyz manifest may have richer info for n_clipped /
        # output_path; tolerate absence (e.g. partial sample runs upstream).
        if track_id in xyz_idx.index:
            n_points_in = int(xyz_idx.loc[track_id, "n_points_out"])
            n_clipped = int(xyz_idx.loc[track_id, "n_clipped"])
            output_rel_input = str(xyz_idx.loc[track_id, "output_path"])
        else:
            n_points_in = None
            n_clipped = 0
            output_rel_input = None

        if sc == "nc_xyz_intersect":
            # Per PRD Finding 2026-05-19c: xyz intersect → supplementary,
            # nc primary takes precedence.
            row = {
                "track_id": track_id,
                "source_type": "ncei_xyz",
                "source_completeness": sc,
                "input_path": repo_relative(output_rel_input),
                "instrument_class_pred": instr_pred,
                "bathymetry_eligible": True,
                "source_priority": "supplementary",
                "use_for_primary_bathymetry": False,
                "use_for_supplementary_bathymetry": True,
                "skip_reason": None,
                "depth_anomaly_flag": bool(n_clipped > 0),
                "n_points_in": n_points_in,
                "output_path_planned": None,  # supplementary not point-checked
            }
        else:  # xyz_only — primary, route by instrument_class_pred
            if instr_pred == "multibeam":
                planned = checked_multibeam / f"{track_id}__xyz.parquet"
            else:
                planned = checked_singlebeam / f"{track_id}__xyz.parquet"
            row = {
                "track_id": track_id,
                "source_type": "ncei_xyz",
                "source_completeness": sc,
                "input_path": repo_relative(output_rel_input),
                "instrument_class_pred": instr_pred,
                "bathymetry_eligible": True,
                "source_priority": "primary",
                "use_for_primary_bathymetry": True,
                "use_for_supplementary_bathymetry": False,
                "skip_reason": None,
                "depth_anomaly_flag": bool(n_clipped > 0),
                "n_points_in": n_points_in,
                "output_path_planned": str(planned.relative_to(REPO_ROOT)),
            }
        rows.append(row)

    # --- M.rar regional rows (3 quadrants) ---------------------------------
    # Pull per-quadrant counts from the cleaning_audit parquet (excluding
    # the synthetic TOTALS row).
    quad_audit = mrar_audit_df[mrar_audit_df["quadrant"] != "TOTALS"].copy()
    combined_output = checked_mrar / "bathymetry_points.parquet"
    for _, q in quad_audit.iterrows():
        track_id = f"mrar_{q['quadrant']}"
        n_points_in = int(q["rows_bathymetry"])
        row = {
            "track_id": track_id,
            "source_type": "mrar_zhoushuai",
            "source_completeness": "mrar_regional",
            "input_path": str(mrar_points.relative_to(REPO_ROOT)),
            "instrument_class_pred": "multibeam",
            "bathymetry_eligible": True,
            "source_priority": "regional",
            "use_for_primary_bathymetry": False,
            "use_for_supplementary_bathymetry": False,
            "skip_reason": None,
            "depth_anomaly_flag": False,  # PR-F already cleaned sentinels
            "n_points_in": n_points_in,
            "output_path_planned": str(combined_output.relative_to(REPO_ROOT)),
        }
        rows.append(row)

    df = pd.DataFrame(rows)
    logger.info("Built entry manifest: %d rows", len(df))

    # Sanity-check the expected breakdown.
    by_prio = df["source_priority"].value_counts().to_dict()
    logger.info("Priority breakdown: %s", by_prio)
    return df
