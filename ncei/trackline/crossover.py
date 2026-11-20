#!/usr/bin/env python3
"""
24_true_crossover_audit.py

Task 09-02 deliverable D2 (.trellis/tasks/09-02-sb-crossover-bias-arms/prd.md):
true track-crossover audit for NCEI singlebeam (SB) tracks inside the six
frozen nested-GGM region tiles.

What it computes, per region tile:
  1. SB tracks whose points fall inside the region bbox (manifest-bbox
     prefilter, then exact point filter with a small margin). Track order =
     `point_index_in_track` (dense 0..N-1, verified at standardization).
  2. Ordered lon/lat polylines per track, split into runs at index gaps and
     at along-track jumps > GAP_BREAK_DEG (leg gaps / wrap artifacts in the
     raw tracks; a 5-degree tile makes such steps impossible within one
     surveyed line).
  3. Segment x segment intersections between DIFFERENT tracks (grid-bucketed
     candidates, exact 2D line-intersection test, numpy only). Depth (and
     nc time) at the crossing is linearly interpolated from the bracketing
     segment endpoints on each track.
  4. Difference = later_track_depth - earlier_track_depth for nc x nc pairs
     (ordered by the interpolated crossing time); pairs containing an xyz
     track carry no usable time and get a deterministic arbitrary order
     (nc before xyz, then track_id ascending) that is recorded per event.

Hygiene boundary (PRD "Hard constraints"):
  - SB x SB only. This script never opens any JAMSTEC or NCEI multibeam
    file and never reads any cell product (in particular no
    `representative_depth_m`, no `median_depth_m`); region role columns are
    irrelevant here because the audit uses raw points in a bbox, all roles.
  - Everything it reads is read-only.

Inputs (read-only):
  - ncei/manifests/trackline_source_manifest.parquet
      (columns: track_id, source_type, bbox_lon_min/max, bbox_lat_min/max)
  - ncei/derived/singlebeam/points_raw/<track_id>__nc.parquet
      columns used: point_index_in_track, time, lon, lat, depth_m_positive_down
  - ncei/derived/singlebeam/points_raw/<track_id>__xyz.parquet
      columns used: point_index_in_track, lon, lat, depth_m_positive_down
  - <freeze_dir>/region_cells_<tile>.parquet, columns lon/lat only, used
    solely to assert that the tile bbox matches the frozen region file.

Outputs (additive; atomic writes):
  - ncei/derived/true_crossover_audit/crossovers_<tile>.parquet   (per event)
  - ncei/derived/true_crossover_audit/pair_stats_<tile>.parquet   (per track pair)
  - ncei/derived/true_crossover_audit/track_stats_<tile>.parquet  (per track)
  - ncei/derived/true_crossover_audit/nc_time_qc.parquet          (per nc track, full-track)
  - ncei/derived/true_crossover_audit/region_summary.parquet      (region x pair type)
  - ncei/derived/true_crossover_audit/region_time_qc_summary.parquet
  - ncei/docs/step09_true_crossover_audit_report.md
  - ncei/output/logs/24_true_crossover_audit.log

Resumability: minimal skip-if-exists convention (PRD allows this; runtime is
small). Without --overwrite the script does nothing when all six per-region
crossover parquets already exist; with --overwrite (or with any of the six
missing) it recomputes everything. A rerun without --overwrite therefore
changes no file.

"""

from __future__ import annotations

import logging

import sys
import time as _time
from pathlib import Path

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).parent.resolve()
ROOT_DIR = SCRIPT_DIR.parent.parent.resolve()

from _common.file_io import atomic_write_parquet
from _common.script_utils import setup_logging
from .crossover_report import write_report
from .crossover_geometry import (
    DEDUP_EPS_DEG,
    EVENT_COLUMNS,
    GRID_CELL_DEG,
    RegionTracks,
    exact_intersections,
    grid_candidate_pairs,
    orient_and_filter,
    pair_and_track_stats,
    region_summary_rows,
)

MANIFEST_PATH = ROOT_DIR / "ncei" / "manifests" / "trackline_source_manifest.parquet"
POINTS_DIR = ROOT_DIR / "ncei" / "derived" / "singlebeam" / "points_raw"
OUT_DIR = ROOT_DIR / "ncei" / "derived" / "true_crossover_audit"
DOCS_DIR = ROOT_DIR / "ncei" / "docs"
LOG_DIR = ROOT_DIR / "ncei" / "output" / "logs"
REPORT_PATH = DOCS_DIR / "step09_true_crossover_audit_report.md"

FREEZE_DIR = Path(
    "/mnt/data2/06-Projects/15-swot_feature_physics_bathy/outputs/"
    "20260901T220024Z-prospective-nested-ggm-nested_region_freeze"
)

# Six frozen region tiles (PRD "Verified inputs"). lon0 < lon1, lat0 < lat1.
REGIONS: dict[str, tuple[float, float, float, float]] = {
    "lon068_lat018": (160.0, 165.0, 0.0, 5.0),
    "lon052_lat018": (80.0, 85.0, 0.0, 5.0),
    "lon058_lat012": (110.0, 115.0, -30.0, -25.0),
    "lon059_lat015": (115.0, 120.0, -15.0, -10.0),
    "lon004_lat033": (-160.0, -155.0, 75.0, 80.0),
    "lon021_lat010": (-75.0, -70.0, -40.0, -35.0),
}

# Point-selection margin around the tile bbox: keeps segments that straddle
# the boundary so crossings just inside the tile are found. Only crossings
# inside the un-margined bbox are reported.
MARGIN_DEG = 0.05

# Polyline break threshold for consecutive-point spacing. In-region steps
# > 0.25 deg are 0.027% of all steps and correspond to leg gaps / bad jumps
# (a 5-degree tile cannot contain a legitimate 0.25-degree sampling step
# chain gap of this kind); connecting them would fabricate crossings.
GAP_BREAK_DEG = 0.25

# Grid cell size (degrees) for segment-bucket candidate generation.

# Two events of the same track pair closer than this (degrees, ~1 cm) are the
# same physical crossing detected twice (vertex-sharing segment pairs).

# |denom| below this in the segment-pair intersection test -> treated as
# parallel/collinear and skipped (no unique crossing point).

# nc time QC bounds (epoch sanity). NCEI trackline geophysics vintage is
# mid-20th century onward; anything outside this window is a decode artifact.
EPOCH_MIN = np.datetime64("1930-01-01T00:00:00", "ns")
EPOCH_MAX = np.datetime64("2035-01-01T00:00:00", "ns")
# Same bounds as float seconds since the 1970 epoch (for the QC comparison).
EPOCH_MIN_S = EPOCH_MIN.view("int64") / 1e9
EPOCH_MAX_S = EPOCH_MAX.view("int64") / 1e9
_INT64_MIN = np.iinfo(np.int64).min

# Chunking for the vectorized exact-intersection pass.

MANIFEST_COLUMNS = [
    "track_id",
    "source_type",
    "bbox_lon_min",
    "bbox_lon_max",
    "bbox_lat_min",
    "bbox_lat_max",
]


def verify_region_bbox(tile: str, bbox: tuple[float, float, float, float], logger: logging.Logger) -> bool:
    """Assert the freeze file's cell coordinates sit inside the stated bbox.

    Reads only lon/lat from the freeze parquet (role columns are irrelevant
    here; the audit is all-roles by design).
    """
    path = FREEZE_DIR / f"region_cells_{tile}.parquet"
    if not path.exists():
        logger.warning("freeze parquet missing, skipping bbox cross-check: %s", path)
        return False
    cells = pd.read_parquet(path, columns=["lon", "lat"])
    lon0, lon1, lat0, lat1 = bbox
    ok = bool(
        cells.lon.between(lon0, lon1).all() and cells.lat.between(lat0, lat1).all()
    )
    if not ok:
        raise AssertionError(
            f"freeze cells for {tile} fall outside stated bbox {bbox}"
        )
    logger.info(
        "region %s: %d freeze cells within bbox (lon %.4f..%.4f, lat %.4f..%.4f)",
        tile, len(cells), cells.lon.min(), cells.lon.max(),
        cells.lat.min(), cells.lat.max(),
    )
    return True


def select_region_tracks(
    manifest: pd.DataFrame, bbox: tuple[float, float, float, float]
) -> pd.DataFrame:
    """Manifest rows whose track bbox intersects the tile bbox (prefilter)."""
    lon0, lon1, lat0, lat1 = bbox
    m = MARGIN_DEG
    return manifest[
        (manifest.bbox_lon_max >= lon0 - m)
        & (manifest.bbox_lon_min <= lon1 + m)
        & (manifest.bbox_lat_max >= lat0 - m)
        & (manifest.bbox_lat_min <= lat1 + m)
    ].copy()


def time_to_seconds(t: pd.Series) -> np.ndarray:
    """datetime64[ns] -> float64 seconds since 1970 epoch; NaT -> NaN."""
    v = t.to_numpy(dtype="datetime64[ns]").view("int64")
    out = v.astype(np.float64) / 1e9
    out[v == _INT64_MIN] = np.nan
    return out


def nc_time_qc_row(track_id: str, tsec: np.ndarray) -> dict:
    """Full-track nc time QC: monotonicity + epoch sanity.

    monotonic_ok is False when any time value is missing (cannot be verified)
    or when any consecutive present pair goes backward. The per-region report
    separates "missing time" tracks from backward-step tracks.
    """
    finite = np.isfinite(tsec)
    n_points = int(len(tsec))
    n_present = int(finite.sum())
    row = {
        "track_id": track_id,
        "source_type": "nc",
        "n_points": n_points,
        "n_time_present": n_present,
        "n_time_nat": n_points - n_present,
        "n_backward_steps": 0,
        "max_backward_step_s": 0.0,
        "time_min": pd.NaT,
        "time_max": pd.NaT,
        "monotonic_ok": bool(n_present == n_points),
        "epoch_ok": bool(n_present > 0),
    }
    if n_present == 0:
        return row
    if n_present >= 2:
        a = tsec[:-1]
        b = tsec[1:]
        both = finite[:-1] & finite[1:]
        back = both & (b < a)
        row["n_backward_steps"] = int(back.sum())
        if back.any():
            row["max_backward_step_s"] = float(np.max(a[back] - b[back]))
            row["monotonic_ok"] = False
    row["time_min"] = pd.to_datetime(np.min(tsec[finite]), unit="s")
    row["time_max"] = pd.to_datetime(np.max(tsec[finite]), unit="s")
    row["epoch_ok"] = bool(
        (tsec[finite] >= EPOCH_MIN_S).all() and (tsec[finite] <= EPOCH_MAX_S).all()
    )
    return row


def load_region(
    sel: pd.DataFrame, bbox: tuple[float, float, float, float], logger: logging.Logger,
    time_qc: dict[str, dict],
) -> RegionTracks:
    lon0, lon1, lat0, lat1 = bbox
    m = MARGIN_DEG
    rt = RegionTracks()

    for rec in sel.itertuples(index=False):
        st = "nc" if rec.source_type == "ncei_nc" else "xyz"
        path = POINTS_DIR / f"{rec.track_id}__{st}.parquet"
        if not path.exists():
            continue  # track filtered out at standardization (not SB / no depth)
        cols = ["point_index_in_track", "lon", "lat", "depth_m_positive_down"]
        if st == "nc":
            cols.append("time")
        df = pd.read_parquet(path, columns=cols)
        lon = df["lon"].to_numpy(dtype=np.float64)
        lat = df["lat"].to_numpy(dtype=np.float64)
        inb = (
            (lon >= lon0 - m) & (lon <= lon1 + m)
            & (lat >= lat0 - m) & (lat <= lat1 + m)
        )
        tsec_full = time_to_seconds(df["time"]) if st == "nc" else None
        if st == "nc" and rec.track_id not in time_qc:
            # Full-track time QC (time is otherwise unused by the geometry).
            time_qc[rec.track_id] = nc_time_qc_row(rec.track_id, tsec_full)
        if int(inb.sum()) < 2:
            continue

        ii = np.flatnonzero(inb)
        lo_ = lon[ii]
        la_ = lat[ii]
        dep = df["depth_m_positive_down"].to_numpy(dtype=np.float64)[ii]
        rt.n_points_in_margin += int(len(ii))

        # Run continuity: consecutive point index AND spacing within threshold.
        link = (np.diff(ii) == 1) & (
            np.hypot(np.diff(lo_), np.diff(la_)) <= GAP_BREAK_DEG
        )
        rt.n_gap_breaks += int((~link).sum())

        x1 = lo_[:-1][link]
        y1 = la_[:-1][link]
        x2 = lo_[1:][link]
        y2 = la_[1:][link]
        d1 = dep[:-1][link]
        d2 = dep[1:][link]
        if st == "nc":
            tsec_in = tsec_full[ii]
            t1 = tsec_in[:-1][link]
            t2 = tsec_in[1:][link]
        else:
            t1 = np.full(len(x1), np.nan)
            t2 = np.full(len(x1), np.nan)

        good = ~((x1 == x2) & (y1 == y2))  # zero-length segments carry no direction
        rt.n_zero_len_dropped += int((~good).sum())

        g = int(len(rt.track_ids))
        for name, arr in (
            ("x1", x1), ("y1", y1), ("x2", x2), ("y2", y2),
            ("d1", d1), ("d2", d2), ("t1", t1), ("t2", t2),
        ):
            getattr(rt, name).append(arr[good])
        rt.seg_track.append(np.full(int(good.sum()), g, dtype=np.int64))
        rt.track_ids.append(rec.track_id)
        rt.track_source.append(st)
        rt.n_tracks_used += 1

    rt.finalize_twin_count(POINTS_DIR)
    logger.info(
        "loaded %d usable tracks (%d nc, %d xyz; %d track ids have an nc/xyz "
        "twin file present), %d in-margin points, %d gap breaks, "
        "%d zero-length segments dropped",
        rt.n_tracks_used, rt.n_nc, rt.n_xyz, rt.n_twin_ids,
        rt.n_points_in_margin, rt.n_gap_breaks, rt.n_zero_len_dropped,
    )
    return rt


def run_crossovers(*, overwrite: bool) -> int:
    t_start = _time.time()
    logger = setup_logging(LOG_DIR / "24_true_crossover_audit.log", "ncei_true_crossover_audit")
    logger.info("true crossover audit start (overwrite=%s)", overwrite)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    existing = [OUT_DIR / f"crossovers_{t}.parquet" for t in REGIONS]
    if all(p.exists() for p in existing) and not overwrite:
        logger.info(
            "all six crossovers_<tile>.parquet exist; skip (minimal skip-if-exists "
            "resumability; pass --overwrite to recompute)"
        )
        return 0

    manifest = pd.read_parquet(MANIFEST_PATH, columns=MANIFEST_COLUMNS)
    logger.info("manifest: %d tracks", len(manifest))

    for tile, bbox in REGIONS.items():
        verify_region_bbox(tile, bbox, logger)

    time_qc: dict[str, dict] = {}
    summary_rows: list[dict] = []
    qc_rows: list[dict] = []
    region_notes: dict[str, dict] = {}
    global_median_abs: dict[str, float] = {}

    for tile, bbox in REGIONS.items():
        logger.info("=== region %s %s", tile, bbox)
        sel = select_region_tracks(manifest, bbox)
        rt = load_region(sel, bbox, logger, time_qc)

        if rt.n_tracks_used == 0:
            logger.warning("no usable tracks in %s", tile)
            events = pd.DataFrame(columns=EVENT_COLUMNS)
            counts = {"raw": 0, "inside": 0, "nan_depth": 0, "finite": 0, "dup": 0, "final": 0}
            pair_stats = pd.DataFrame()
            track_stats = pd.DataFrame()
            n_candidates = 0
            n_parallel = 0
            n_intersecting = 0
            n_segments = 0
        else:
            x1 = rt.flat("x1")
            n_segments = int(len(x1))
            # Dense rank over unique track ids: same-id nc/xyz twin files must
            # not be crossed against each other.
            _, idr = np.unique(np.array(rt.track_ids), return_inverse=True)
            seg_idrank = idr[rt.flat("seg_track")]
            ci, cj = grid_candidate_pairs(
                x1, rt.flat("y1"), rt.flat("x2"), rt.flat("y2"),
                seg_idrank, int(idr.max()) + 1, logger,
            )
            n_candidates = int(len(ci))
            res, n_parallel = exact_intersections(rt, ci, cj, logger)
            n_intersecting = int(len(res["cx"]))
            events, counts = orient_and_filter(res, rt, bbox, logger)
            pair_stats, track_stats = pair_and_track_stats(events, rt)

        atomic_write_parquet(events, OUT_DIR / f"crossovers_{tile}.parquet")
        atomic_write_parquet(pair_stats, OUT_DIR / f"pair_stats_{tile}.parquet")
        atomic_write_parquet(track_stats, OUT_DIR / f"track_stats_{tile}.parquet")

        rows, qrow = region_summary_rows(tile, events, rt, time_qc)
        summary_rows.extend(rows)
        qc_rows.append(qrow)
        region_notes[tile] = {
            "n_tracks_used": rt.n_tracks_used,
            "n_nc": rt.n_nc,
            "n_xyz": rt.n_xyz,
            "n_twin_ids": rt.n_twin_ids,
            "n_points": rt.n_points_in_margin,
            "n_segments": n_segments,
            "n_gap_breaks": rt.n_gap_breaks,
            "n_zero_len": rt.n_zero_len_dropped,
            "n_candidates": n_candidates,
            "n_parallel": n_parallel,
            "n_intersecting": n_intersecting,
            "n_events": counts,
        }
        global_median_abs[tile] = (
            float(np.median(np.abs(events["diff_m"].to_numpy())))
            if len(events)
            else float("nan")
        )

    qc_df = pd.DataFrame(list(time_qc.values()))
    atomic_write_parquet(qc_df, OUT_DIR / "nc_time_qc.parquet")
    atomic_write_parquet(pd.DataFrame(summary_rows), OUT_DIR / "region_summary.parquet")
    atomic_write_parquet(pd.DataFrame(qc_rows), OUT_DIR / "region_time_qc_summary.parquet")

    run_info = {"python": sys.executable, "runtime_s": _time.time() - t_start}
    write_report(REPORT_PATH, summary_rows, qc_rows, region_notes, run_info,
                 global_median_abs, logger, dedup_eps_deg=DEDUP_EPS_DEG, epoch_max=EPOCH_MAX, epoch_min=EPOCH_MIN, gap_break_deg=GAP_BREAK_DEG, grid_cell_deg=GRID_CELL_DEG, margin_deg=MARGIN_DEG, regions=REGIONS)
    logger.info("done in %.1f s", _time.time() - t_start)
    return 0
