"""Render the crossover processing report."""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from pathlib import Path

import numpy as np


def fmt(v, nd: int = 1) -> str:
    if v is None or (isinstance(v, float) and not np.isfinite(v)):
        return "-"
    return f"{v:.{nd}f}"


def write_report(
    path: Path,
    summary_rows: list[dict],
    qc_rows: list[dict],
    region_notes: dict[str, dict],
    run_info: dict,
    global_median_abs: dict[str, float],
    logger: logging.Logger,
    *,
    dedup_eps_deg,
    epoch_max,
    epoch_min,
    gap_break_deg,
    grid_cell_deg,
    margin_deg,
    regions,
) -> None:
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    epoch_lo = str(epoch_min.astype("datetime64[s]"))
    epoch_hi = str(epoch_max.astype("datetime64[s]"))
    lines: list[str] = []
    a = lines.append
    a("# Step 09 — True singlebeam crossover audit (deliverable D2)")
    a("")
    a(f"Generated: {ts}  ")
    a("Script: `ncei/trackline/crossover.py` (run from repo root)  ")
    a(f"Interpreter: `{run_info['python']}`  ")
    a(f"Runtime: {run_info['runtime_s']:.1f} s  ")
    a("Task: `.trellis/tasks/09-02-sb-crossover-bias-arms/prd.md` (D2)")
    a("")
    a("## Scope and question")
    a("")
    a("How consistent is singlebeam depth where two SB tracks physically cross")
    a("inside the six frozen nested-GGM region tiles? Each crossing gives two")
    a("interpolated depths at the same geographic point; their difference is a")
    a("bias/noise observation built from raw points only. This audit feeds no")
    a("fitting and is NOT compared against the D1 per-track bias estimates")
    a("here (the reviewer does that).")
    a("")
    a("## Method")
    a("")
    a("Inputs: `ncei/derived/singlebeam/points_raw/*__nc.parquet` (`time` +")
    a("`point_index_in_track`) and `*__xyz.parquet` (order only), selected via")
    a("the trackline manifest bbox then filtered by exact point coordinates.")
    a("Hygiene: SB x SB only — no JAMSTEC or NCEI multibeam file is opened and")
    a("no cell product (in particular no `representative_depth_m`) is read;")
    a("the only freeze-file access is a lon/lat containment check of the tile")
    a("bboxes. Depth column: `depth_m_positive_down` (standardized, m).")
    a("")
    a(f"- Points selected within tile bbox + {margin_deg} deg margin; only")
    a("  crossings inside the un-margined bbox are reported.")
    a("- Polyline continuity broken where consecutive points are not adjacent")
    a(f"  in `point_index_in_track` or spaced > {gap_break_deg} deg. In-region")
    a("  steps beyond this threshold are 0.027% of all in-region steps and")
    a("  correspond to leg gaps or bad jumps; connecting them would fabricate")
    a("  crossings. Break counts are reported per region below.")
    a(f"- Candidate segment pairs come from a {grid_cell_deg} deg grid bucketing")
    a("  of segment-bbox cell coverage; the exact 2D segment intersection test")
    a("  then keeps pairs meeting in 0 <= t,u <= 1 (parallel/collinear pairs")
    a("  skipped and counted). Different track ids only — no self-crossings,")
    a("  and never a track against its own nc/xyz twin file: the")
    a("  standardization splits `nc_xyz_intersect` tracks into a `__nc` and a")
    a("  `__xyz` side holding the same points, so crossing the two sides")
    a("  compares identical data (observed |diff| ~ 1e-13 m). Twin ids are")
    a("  excluded from candidate pairing and counted per region below.")
    a("- Depth (and nc time) at the crossing: linear interpolation between the")
    a("  two bracketing points of each track's segment (fraction in lon/lat).")
    a("- Difference convention: `diff_m = depth_second - depth_first`. For")
    a("  nc x nc pairs first = earlier by the interpolated crossing time")
    a("  (`ordering_basis = 'time'`); pairs containing an xyz track have no")
    a("  usable time and use a recorded arbitrary order (nc before xyz, then")
    a("  track_id ascending; `ordering_basis = 'arbitrary'`). Signed statistics")
    a("  of arbitrary-order aggregates are orientation-dependent; the |diff|")
    a("  statistics are not.")
    a(f"- Vertex-sharing duplicate detections (same pair within {dedup_eps_deg:.0e}")
    a("  deg, ~1 cm) collapse to one event. Events with a non-finite")
    a("  interpolated depth on either side are dropped (counted).")
    a("- nc time QC (full track, not just the tile): monotonicity = all")
    a("  consecutive steps non-decreasing over present times; tracks with any")
    a(f"  missing time are reported separately. Epoch sanity = present times")
    a(f"  within [{epoch_lo}, {epoch_hi}].")
    a("- Resumability: minimal skip-if-exists convention — without")
    a("  `--overwrite` the script does nothing when all six per-region")
    a("  crossover parquets exist, so a rerun changes no file. Runtime is")
    a("  small enough that full recompute with `--overwrite` is the only")
    a("  recovery path.")
    a("")
    a("NMAD = 1.4826 * median(|x - median(x)|).")
    a("")
    a("## Per-region results")
    a("")
    for tile, bbox in regions.items():
        lon0, lon1, lat0, lat1 = bbox
        n = region_notes[tile]
        q = next(r for r in qc_rows if r["region"] == tile)
        a(f"### {tile} (lon {lon0:g}..{lon1:g}, lat {lat0:g}..{lat1:g})")
        a("")
        a(
            f"Tracks used: {n['n_tracks_used']} ({n['n_nc']} nc, {n['n_xyz']} xyz); "
            f"{n['n_twin_ids']} track ids have an nc/xyz twin file present "
            f"(excluded from pairing); {n['n_points']} in-margin points; "
            f"{n['n_segments']} segments "
            f"({n['n_gap_breaks']} gap breaks, {n['n_zero_len']} zero-length dropped)."
        )
        a("")
        a(
            "| pair type | track pairs | crossovers | median \\|diff\\| (m) "
            "| p90 \\|diff\\| (m) | NMAD \\|diff\\| (m) | median signed (m) "
            "| NMAD signed (m) |"
        )
        a("|---|---:|---:|---:|---:|---:|---:|---:|")
        for row in [r for r in summary_rows if r["region"] == tile]:
            a(
                f"| {row['source_type_pair']} | {row['n_track_pairs']} | "
                f"{row['n_crossovers']} | {fmt(row['median_abs_diff_m'])} | "
                f"{fmt(row['p90_abs_diff_m'])} | {fmt(row['nmad_abs_diff_m'])} | "
                f"{fmt(row['median_signed_diff_m'])} | {fmt(row['nmad_signed_diff_m'])} |"
            )
        a("")
        e = n["n_events"]
        a(
            f"Event pipeline: {n['n_candidates']} candidate segment pairs -> "
            f"{n['n_intersecting']} intersecting ({n['n_parallel']} parallel/collinear "
            f"skipped) -> {e['inside']} inside bbox -> {e['finite']} with finite depths "
            f"({e['nan_depth']} dropped NaN) -> {e['final']} after dedup "
            f"({e['dup']} vertex duplicates)."
        )
        a("")
        a(
            f"nc time QC: {q['n_nc_tracks_used']} nc tracks; "
            f"{q['n_tracks_with_missing_time']} with missing time values; "
            f"{q['n_monotonic_violations']} monotonicity violations "
            f"({q['n_backward_steps_total']} backward steps total); "
            f"{q['n_epoch_violations']} epoch violations; time span "
            f"{q['time_min']} .. {q['time_max']}."
        )
        a("")
    a("## Global summary")
    a("")
    tot = sum(r["n_crossovers"] for r in summary_rows)
    a(
        f"Six regions total: {tot} crossovers over "
        f"{sum(r['n_track_pairs'] for r in summary_rows)} track pairs."
    )
    a("")
    a("| region | nc x nc | nc x xyz | xyz x xyz | all crossovers | median \\|diff\\| (m) |")
    a("|---|---:|---:|---:|---:|---:|")
    for tile in regions:
        rs = {r["source_type_pair"]: r for r in summary_rows if r["region"] == tile}
        a(
            f"| {tile} | {rs['nc_x_nc']['n_crossovers']} | "
            f"{rs['nc_x_xyz']['n_crossovers']} | {rs['xyz_x_xyz']['n_crossovers']} | "
            f"{sum(r['n_crossovers'] for r in rs.values())} | "
            f"{fmt(global_median_abs.get(tile, float('nan')))} |"
        )
    a("")
    a("## Output files")
    a("")
    a("```text")
    a("ncei/derived/true_crossover_audit/")
    a("  crossovers_<tile>.parquet     one row per crossing event")
    a("  pair_stats_<tile>.parquet     n / median / NMAD per track pair")
    a("  track_stats_<tile>.parquet    per-track residual vs all partners")
    a("  nc_time_qc.parquet            full-track nc time QC (all regions)")
    a("  region_summary.parquet        region x pair-type summary table")
    a("  region_time_qc_summary.parquet")
    a("```")
    a("")
    a("## Limitations")
    a("")
    a("- Event depths are interpolated from RAW points (`points_raw`, pre-QC):")
    a("  no depth quality filter is applied (the PRD scopes QC to nc time). A")
    a("  crossing that lands on a segment adjacent to a bad sounding inherits")
    a("  it, so single-event values can be extreme (observed: a ~1319 -> 132 m")
    a("  spike next to a crossing in lon004_lat033 pulling one interpolation")
    a("  ~335 m off). Read the median/NMAD columns, not individual events.")
    a("- Strict geometric crossing: near-parallel or collinear co-located")
    a("  tracks contribute nothing (collinear candidate pairs are skipped and")
    a("  counted), and true crossings need both interpolated depths finite;")
    a("  nc tracks with high depth-missing rates lose events (counted per")
    a("  region as 'dropped NaN').")
    a("- nc x nc event counts are small in some tiles (e.g. 1 in")
    a("  lon004_lat033); read those medians with n in mind. Track-id twin")
    a("  pairs (same survey as nc and xyz files) are excluded by design.")
    a("")
    a("## Reproduction")
    a("")
    a("```bash")
    a("cd /mnt/data2/00-Data/ship")
    a(f"{run_info['python']} -m ncei.trackline regional-quality --overwrite")
    a("```")
    a("")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text("\n".join(lines), encoding="utf-8")
    os.replace(tmp, path)
    logger.info("wrote %s", path)
