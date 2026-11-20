"""Render the standardize xyz processing report."""

from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

from _common.script_utils import markdown_table


def make_report(
    manifest_df: pd.DataFrame,
    errors: list[dict],
    run_label: str,
    elapsed_s: float,
    tracks_in: int,
 *, standardization_version) -> str:
    lines: list[str] = []
    lines.append("# NCEI XYZ Standardization Report (PR-E3)")
    lines.append("")
    lines.append(f"Generated: {datetime.now(timezone.utc).isoformat()}")
    lines.append(f"Run label: `{run_label}`")
    lines.append(f"Standardization version: `{standardization_version}`")
    lines.append(f"Elapsed: {elapsed_s:.1f}s")
    lines.append(f"Tracks in (after manifest filter): {tracks_in:,}")
    lines.append(f"Tracks standardized: {len(manifest_df):,}")
    lines.append(f"Errors: {len(errors):,}")
    if "n_warnings" in manifest_df.columns:
        lines.append(f"Total per-point warnings: {int(manifest_df['n_warnings'].sum()):,}")
    lines.append("")

    if len(manifest_df) == 0:
        lines.append("No tracks standardized.")
        if errors:
            lines.append("")
            lines.append("## Errors")
            lines.append("")
            lines.extend(markdown_table(pd.DataFrame(errors), max_rows=20, decimals=3))
        return "\n".join(lines)

    lines.append("## Routing (per instrument_class_pred)")
    lines.append("")
    pred_counts = (
        manifest_df.groupby("instrument_class_pred", dropna=False).size().reset_index(name="tracks")
    )
    lines.extend(markdown_table(pred_counts, max_rows=20, decimals=3))

    lines.append("## Source completeness counts")
    lines.append("")
    sc = (
        manifest_df.groupby("source_completeness", dropna=False).size().reset_index(name="tracks")
    )
    lines.extend(markdown_table(sc, max_rows=20, decimals=3))

    lines.append("## Depth-sign-raw counts")
    lines.append("")
    ds_sign = (
        manifest_df.groupby("depth_sign_raw", dropna=False).size().reset_index(name="tracks")
    )
    lines.extend(markdown_table(ds_sign, max_rows=20, decimals=3))

    lines.append("## Field availability")
    lines.append("")
    field_row = {
        "tracks": len(manifest_df),
        "has_time": int(manifest_df["has_time"].sum()),
        "has_gobs": int(manifest_df["has_gobs"].sum()),
        "has_faa": int(manifest_df["has_faa"].sum()),
    }
    lines.extend(markdown_table(pd.DataFrame([field_row]), max_rows=20, decimals=3))

    lines.append("## Geometry / depth ranges")
    lines.append("")
    stats = {
        "n_points_in_total": int(manifest_df["n_points_in"].sum()),
        "n_points_out_total": int(manifest_df["n_points_out"].sum()),
        "n_points_in_per_track_min": int(manifest_df["n_points_in"].min()),
        "n_points_in_per_track_max": int(manifest_df["n_points_in"].max()),
        "lon_min": float(manifest_df["bbox_lon_min"].min()),
        "lon_max": float(manifest_df["bbox_lon_max"].max()),
        "lat_min": float(manifest_df["bbox_lat_min"].min()),
        "lat_max": float(manifest_df["bbox_lat_max"].max()),
        "depth_min_overall": float(manifest_df["depth_min"].min()),
        "depth_max_overall": float(manifest_df["depth_max"].max()),
    }
    lines.extend(markdown_table(pd.DataFrame([stats]), max_rows=20, decimals=3))

    lines.append("## Top 5 largest multibeam tracks (by n_points_out)")
    lines.append("")
    mb_top = manifest_df[manifest_df["instrument_class_pred"] == "multibeam"].sort_values(
        "n_points_out", ascending=False
    )[["track_id", "source_completeness", "n_points_out", "bbox_lon_min", "bbox_lon_max", "bbox_lat_min", "bbox_lat_max"]]
    lines.extend(markdown_table(mb_top, max_rows=5, decimals=3))

    lines.append("## Top 5 largest singlebeam tracks (by n_points_out)")
    lines.append("")
    sb_top = manifest_df[manifest_df["instrument_class_pred"] == "singlebeam"].sort_values(
        "n_points_out", ascending=False
    )[["track_id", "source_completeness", "n_points_out", "bbox_lon_min", "bbox_lon_max", "bbox_lat_min", "bbox_lat_max"]]
    lines.extend(markdown_table(sb_top, max_rows=5, decimals=3))

    lines.append("## Warnings rollup")
    lines.append("")
    n_with_warn = int((manifest_df["n_warnings"] > 0).sum())
    lines.append(f"Tracks with one or more sign-anomaly points: {n_with_warn:,}")
    lines.append(
        f"Total sign-anomaly points across all tracks: {int(manifest_df['n_warnings'].sum()):,}"
    )
    lines.append("")
    if n_with_warn:
        warn_top = manifest_df[manifest_df["n_warnings"] > 0].sort_values(
            "n_warnings", ascending=False
        )[["track_id", "instrument_class_pred", "depth_sign_raw", "n_points_out", "n_warnings"]].head(20)
        lines.extend(markdown_table(warn_top, max_rows=20, decimals=3))

    # PR-F depth clip rollup (PRD Finding 2026-05-19b): tracks where the
    # universal upper clip (depth > 11,500m → NaN) fired. depth_raw is
    # preserved in the per-track parquet; depth_m_positive_down + elev_m
    # are NaN'd for over-clip rows. Symmetric with 02_standardize_singlebeam.
    lines.append("## Depth clip rollup (PR-F: depth > 11,500m → NaN)")
    lines.append("")
    n_with_clip = int((manifest_df["n_clipped"] > 0).sum())
    lines.append(f"Tracks with one or more clipped points: {n_with_clip:,}")
    lines.append(
        f"Total clipped points across all tracks: {int(manifest_df['n_clipped'].sum()):,}"
    )
    lines.append("")
    if n_with_clip:
        clip_top = manifest_df[manifest_df["n_clipped"] > 0].sort_values(
            "n_clipped", ascending=False
        )[
            [
                "track_id",
                "instrument_class_pred",
                "depth_sign_raw",
                "n_points_out",
                "n_clipped",
            ]
        ].head(20)
        lines.extend(markdown_table(clip_top, max_rows=20, decimals=3))

    if errors:
        lines.append("## Errors (top 20)")
        lines.append("")
        err_df = pd.DataFrame(errors)
        lines.extend(markdown_table(err_df, max_rows=20, decimals=3))

    lines.append("## Output paths")
    lines.append("")
    suffix = "" if run_label == "full" else f"_{run_label}"
    lines.append("- Per-track parquet dirs:")
    lines.append("  - singlebeam: `ncei/derived/singlebeam/points_raw/<track_id>__xyz.parquet`")
    lines.append("  - multibeam:  `ncei/derived/multibeam/points_raw/<track_id>__xyz.parquet`")
    lines.append(
        f"- Aggregate manifest (parquet): `ncei/manifests/xyz_points_raw_manifest{suffix}.parquet`"
    )
    lines.append(
        f"- Aggregate manifest (tsv): `ncei/manifests/xyz_points_raw_manifest{suffix}.tsv`"
    )
    lines.append("")

    return "\n".join(lines)
