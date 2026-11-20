"""Compute per-track and paired-source point quality checks."""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

REPO_ROOT = Path(__file__).resolve().parents[2]


JUMP_THRESHOLD_M = 1000.0


DIVERGENT_COUNT_RATIO_LO = 0.5


DIVERGENT_COUNT_RATIO_HI = 2.0


DIVERGENT_BBOX_JACCARD_MIN = 0.5


DIVERGENT_DEPTH_MED_RATIO_LO = 0.5


DIVERGENT_DEPTH_MED_RATIO_HI = 2.0


MRAR_BATCH_SIZE = 500_000


def compute_per_track_checks(
    lon: np.ndarray,
    lat: np.ndarray,
    depth: np.ndarray,
    *,
    do_jump_check: bool,
) -> dict[str, int]:
    """Compute Checks A, B, (optionally C) on a single track's arrays.

    Inputs may contain NaNs. Order is assumed to be the track's natural
    along-track order (input parquets are already sorted by
    point_index_in_track per Step 02/03/05 contract).
    """
    n = depth.shape[0]
    finite_depth = np.isfinite(depth)

    # ----- Check A: finite-but-<=0 depth attribution -----
    n_eq_zero = int(((depth == 0.0) & finite_depth).sum())
    n_neg_finite = int(((depth < 0.0) & finite_depth).sum())

    # ----- Check B: within-track exact duplicates of (lon, lat, depth) -----
    # Use pandas for the duplicate count — handles NaN==NaN as equal under
    # `.duplicated(keep='first')`, which is what we want for an exact-row
    # duplicate detector.
    triples = pd.DataFrame({"lon": lon, "lat": lat, "depth": depth})
    dup_mask = triples.duplicated(keep="first")
    n_dup = int(dup_mask.sum())
    n_unique = int(n - n_dup)

    out: dict[str, int] = {
        "n_depth_eq_zero": n_eq_zero,
        "n_depth_negative_finite": n_neg_finite,
        "n_duplicate_points": n_dup,
        "n_unique_triples": n_unique,
    }

    # ----- Check C: consecutive-row depth jumps -----
    if do_jump_check:
        if n < 2 or not finite_depth.any():
            out["n_depth_jump_candidates"] = 0
        else:
            # Consecutive-row delta computed only where both endpoints are
            # finite; NaN-flanked gaps contribute 0 candidates.
            d = depth
            both_finite = finite_depth[:-1] & finite_depth[1:]
            deltas = np.zeros(n - 1, dtype=np.float64)
            deltas[both_finite] = np.abs(d[1:][both_finite] - d[:-1][both_finite])
            out["n_depth_jump_candidates"] = int((deltas > JUMP_THRESHOLD_M).sum())
    else:
        out["n_depth_jump_candidates"] = None  # signaled as null in manifest

    return out


def process_primary_entry(entry: pd.Series) -> dict:
    """Read a primary entry's points_checked parquet and compute Checks A/B/C.

    Returns a counts dict suitable for manifest backfill.
    """
    output_rel = entry["output_path"]
    if not output_rel:
        raise ValueError(f"missing output_path for {entry['track_id']}")
    input_path = REPO_ROOT / output_rel
    if not input_path.exists():
        raise FileNotFoundError(f"points_checked parquet not found: {input_path}")

    # Read only the columns we need to keep this cheap on the 5k+ track loop.
    df = pd.read_parquet(input_path, columns=["lon", "lat", "depth_m_positive_down"])
    lon = df["lon"].to_numpy(dtype=np.float64)
    lat = df["lat"].to_numpy(dtype=np.float64)
    depth = df["depth_m_positive_down"].to_numpy(dtype=np.float64)
    return compute_per_track_checks(lon, lat, depth, do_jump_check=True)


def process_regional_mrar(
    entries: pd.DataFrame,
    logger: logging.Logger,
    *,
    points_path: Path,
) -> dict[str, dict]:
    """Stream the M.rar bathymetry_points.parquet, accumulating Check A
    counters per track_id and exact-triple sets for Check B.

    Returns dict keyed by track_id with the same field names as
    `compute_per_track_checks`. `n_depth_jump_candidates` is set to None
    (Check C skipped — mrar rows are not along-track ordered).
    """
    if not points_path.exists():
        raise FileNotFoundError(f"M.rar points_checked parquet missing: {points_path}")

    track_ids = set(entries["track_id"].astype(str).tolist())

    # Per-track accumulators.
    # For Check B we keep a streaming `set` of seen (lon, lat, depth) triples
    # per track. M.rar quadrants are ~40M rows each → ~600MB-1GB of Python
    # set entries; this is the simplest correct approach. If memory becomes
    # an issue in a future PR, swap for sorted-tempfile dedupe.
    n_eq_zero: dict[str, int] = {tid: 0 for tid in track_ids}
    n_neg_finite: dict[str, int] = {tid: 0 for tid in track_ids}
    n_points_seen: dict[str, int] = {tid: 0 for tid in track_ids}
    seen_triples: dict[str, set] = {tid: set() for tid in track_ids}
    n_dup: dict[str, int] = {tid: 0 for tid in track_ids}

    pf = pq.ParquetFile(points_path)
    batch_idx = 0
    n_rows_total = 0
    for batch in pf.iter_batches(
        batch_size=MRAR_BATCH_SIZE,
        columns=["track_id", "lon", "lat", "depth_m_positive_down"],
    ):
        batch_idx += 1
        df = batch.to_pandas()
        n = len(df)
        n_rows_total += n
        if n == 0:
            continue

        depth = df["depth_m_positive_down"].to_numpy(dtype=np.float64)
        finite_depth = np.isfinite(depth)

        track_id_arr = df["track_id"].to_numpy()
        for tid in np.unique(track_id_arr):
            tid_str = str(tid)
            if tid_str not in track_ids:
                # Not in the selected workload — silently skip (e.g. sample
                # mode picks only 1 mrar quadrant; the streaming pass still
                # sees rows from the other 2, by design).
                continue
            mask = track_id_arr == tid
            sub_depth = depth[mask]
            sub_finite = finite_depth[mask]

            # Check A — finite-but-<=0 attribution.
            n_eq_zero[tid_str] += int(((sub_depth == 0.0) & sub_finite).sum())
            n_neg_finite[tid_str] += int(((sub_depth < 0.0) & sub_finite).sum())

            # Check B — accumulate distinct triples + count dups in this batch.
            sub_lon = df.loc[mask, "lon"].to_numpy(dtype=np.float64)
            sub_lat = df.loc[mask, "lat"].to_numpy(dtype=np.float64)
            existing = seen_triples[tid_str]
            for lo, la, de in zip(sub_lon, sub_lat, sub_depth):
                key = (lo, la, de)
                if key in existing:
                    n_dup[tid_str] += 1
                else:
                    existing.add(key)

            n_points_seen[tid_str] += int(mask.sum())

        if batch_idx % 20 == 0 or batch_idx == 1:
            logger.info(
                "  mrar batch %d: rows=%d cum=%d",
                batch_idx,
                n,
                n_rows_total,
            )

    result: dict[str, dict] = {}
    for tid in track_ids:
        n_seen = n_points_seen[tid]
        result[tid] = {
            "n_depth_eq_zero": n_eq_zero[tid],
            "n_depth_negative_finite": n_neg_finite[tid],
            "n_duplicate_points": n_dup[tid],
            "n_unique_triples": int(n_seen - n_dup[tid]),
            "n_depth_jump_candidates": None,
        }
        logger.info(
            "  mrar %s: n_eq_zero=%d n_neg=%d n_dup=%d n_unique=%d",
            tid,
            n_eq_zero[tid],
            n_neg_finite[tid],
            n_dup[tid],
            n_seen - n_dup[tid],
        )
        # Free memory before the next track's batch arrives.
        seen_triples[tid].clear()
    return result


def bbox_jaccard(
    nc_lon_min: float,
    nc_lon_max: float,
    nc_lat_min: float,
    nc_lat_max: float,
    xyz_lon_min: float,
    xyz_lon_max: float,
    xyz_lat_min: float,
    xyz_lat_max: float,
) -> float:
    """Axis-aligned bbox Jaccard (intersection-over-union).

    Returns 0.0 if either bbox is degenerate or boxes do not overlap; 1.0
    when bboxes coincide. Both inputs are in lon-lat degrees — Jaccard is
    computed in lon*lat units (consistent with the supplementary-check
    semantics where it is only used as a divergence flag, not as physical
    area).
    """
    if any(
        not np.isfinite(v)
        for v in (
            nc_lon_min,
            nc_lon_max,
            nc_lat_min,
            nc_lat_max,
            xyz_lon_min,
            xyz_lon_max,
            xyz_lat_min,
            xyz_lat_max,
        )
    ):
        return 0.0
    ix_lon = max(0.0, min(nc_lon_max, xyz_lon_max) - max(nc_lon_min, xyz_lon_min))
    ix_lat = max(0.0, min(nc_lat_max, xyz_lat_max) - max(nc_lat_min, xyz_lat_min))
    intersection = ix_lon * ix_lat

    nc_area = max(0.0, nc_lon_max - nc_lon_min) * max(0.0, nc_lat_max - nc_lat_min)
    xyz_area = max(0.0, xyz_lon_max - xyz_lon_min) * max(0.0, xyz_lat_max - xyz_lat_min)
    union = nc_area + xyz_area - intersection
    if union <= 0.0:
        return 0.0
    return float(intersection / union)


def process_intersect_pair(
    track_id: str,
    nc_bbox: tuple[float, float, float, float],
    xyz_bbox: tuple[float, float, float, float],
    nc_checked_path: Path,
    xyz_raw_path: Path,
) -> dict:
    """Compute the Check D row for one (nc, xyz) intersect pair.

    nc side: read `point_check_pass_basic` + `depth_m_positive_down` from
    nc points_checked parquet → valid count + depth median.
    xyz side: read `depth_m_positive_down` from xyz points_raw parquet,
    define valid = `finite(depth) AND depth > 0` (mirroring Step 03A's
    valid-bathymetry semantics; supplementary xyz never went through
    points_checked).
    """
    if not nc_checked_path.exists():
        raise FileNotFoundError(f"nc points_checked missing: {nc_checked_path}")
    if not xyz_raw_path.exists():
        raise FileNotFoundError(f"xyz points_raw missing: {xyz_raw_path}")

    nc_df = pd.read_parquet(
        nc_checked_path,
        columns=["depth_m_positive_down", "point_check_pass_basic"],
    )
    n_raw_nc = int(len(nc_df))
    nc_valid_mask = nc_df["point_check_pass_basic"].to_numpy(dtype=bool)
    n_valid_nc = int(nc_valid_mask.sum())
    if n_valid_nc > 0:
        depth_med_nc = float(
            np.nanmedian(nc_df.loc[nc_valid_mask, "depth_m_positive_down"].to_numpy())
        )
    else:
        depth_med_nc = float("nan")

    xyz_df = pd.read_parquet(xyz_raw_path, columns=["depth_m_positive_down"])
    n_raw_xyz = int(len(xyz_df))
    xyz_depth = xyz_df["depth_m_positive_down"].to_numpy(dtype=np.float64)
    xyz_valid_mask = np.isfinite(xyz_depth) & (xyz_depth > 0.0)
    n_valid_xyz = int(xyz_valid_mask.sum())
    if n_valid_xyz > 0:
        depth_med_xyz = float(np.nanmedian(xyz_depth[xyz_valid_mask]))
    else:
        depth_med_xyz = float("nan")

    if n_valid_xyz > 0:
        valid_count_ratio = float(n_valid_nc / n_valid_xyz)
    else:
        valid_count_ratio = float("nan")

    if np.isfinite(depth_med_nc) and np.isfinite(depth_med_xyz) and depth_med_xyz > 0:
        depth_med_ratio = float(depth_med_nc / depth_med_xyz)
    else:
        depth_med_ratio = float("nan")

    jaccard = bbox_jaccard(*nc_bbox, *xyz_bbox)

    divergent_count = (
        not np.isfinite(valid_count_ratio)
        or valid_count_ratio < DIVERGENT_COUNT_RATIO_LO
        or valid_count_ratio > DIVERGENT_COUNT_RATIO_HI
    )
    divergent_bbox = jaccard < DIVERGENT_BBOX_JACCARD_MIN
    divergent_depth = (
        not np.isfinite(depth_med_ratio)
        or depth_med_ratio < DIVERGENT_DEPTH_MED_RATIO_LO
        or depth_med_ratio > DIVERGENT_DEPTH_MED_RATIO_HI
    )
    divergent_flag = bool(divergent_count or divergent_bbox or divergent_depth)

    return {
        "track_id": track_id,
        "n_raw_nc": n_raw_nc,
        "n_valid_nc": n_valid_nc,
        "n_raw_xyz": n_raw_xyz,
        "n_valid_xyz": n_valid_xyz,
        "valid_count_ratio": valid_count_ratio,
        "nc_bbox_lon_min": nc_bbox[0],
        "nc_bbox_lon_max": nc_bbox[1],
        "nc_bbox_lat_min": nc_bbox[2],
        "nc_bbox_lat_max": nc_bbox[3],
        "xyz_bbox_lon_min": xyz_bbox[0],
        "xyz_bbox_lon_max": xyz_bbox[1],
        "xyz_bbox_lat_min": xyz_bbox[2],
        "xyz_bbox_lat_max": xyz_bbox[3],
        "bbox_overlap_jaccard": jaccard,
        "depth_med_nc": depth_med_nc,
        "depth_med_xyz": depth_med_xyz,
        "depth_med_ratio": depth_med_ratio,
        "divergent_flag": divergent_flag,
    }
