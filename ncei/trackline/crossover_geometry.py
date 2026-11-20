"""Intersect singlebeam track segments and summarize crossover residuals."""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pandas as pd

from _common.singlebeam_bias import nmad

GRID_CELL_DEG = 0.02


DEDUP_EPS_DEG = 1e-7


DENOM_EPS = 1e-15


INTERSECT_CHUNK = 2_000_000


EVENT_COLUMNS = [
    "pair_key",
    "track_id_first",
    "track_id_second",
    "source_type_pair",
    "crossing_lon",
    "crossing_lat",
    "depth_first_m",
    "depth_second_m",
    "diff_m",
    "time_first",
    "time_second",
    "ordering_basis",
]


class RegionTracks:
    """In-margin points and polyline segments for one region tile."""

    def __init__(self) -> None:
        self.x1: list[np.ndarray] = []
        self.y1: list[np.ndarray] = []
        self.x2: list[np.ndarray] = []
        self.y2: list[np.ndarray] = []
        self.d1: list[np.ndarray] = []
        self.d2: list[np.ndarray] = []
        self.t1: list[np.ndarray] = []
        self.t2: list[np.ndarray] = []
        self.seg_track: list[np.ndarray] = []
        self.track_ids: list[str] = []
        self.track_source: list[str] = []
        self.n_tracks_used = 0
        self.n_gap_breaks = 0
        self.n_zero_len_dropped = 0
        self.n_points_in_margin = 0
        self.n_twin_ids = 0

    def finalize_twin_count(self, points_dir: Path) -> None:
        """Track ids whose other-side (nc<->xyz) file also exists in
        points_raw; those pairs are excluded from candidate generation."""
        seen: set[str] = set()
        n = 0
        for t, s in zip(self.track_ids, self.track_source):
            if t in seen:
                continue
            seen.add(t)
            other = "xyz" if s == "nc" else "nc"
            if (points_dir / f"{t}__{other}.parquet").exists():
                n += 1
        self.n_twin_ids = n

    @property
    def n_nc(self) -> int:
        return sum(1 for s in self.track_source if s == "nc")

    @property
    def n_xyz(self) -> int:
        return sum(1 for s in self.track_source if s == "xyz")

    def flat(self, name: str) -> np.ndarray:
        return np.concatenate(getattr(self, name)) if getattr(self, name) else np.empty(0)


def grid_candidate_pairs(
    x1: np.ndarray, y1: np.ndarray, x2: np.ndarray, y2: np.ndarray,
    seg_idrank: np.ndarray, n_idranks: int, logger: logging.Logger,
) -> tuple[np.ndarray, np.ndarray]:
    """Deduplicated candidate segment pairs (i < j) that share at least one
    grid cell (segment bbox cell coverage).

    Pairs are formed only between segments of DIFFERENT track ids: a survey
    that exists both as a `__nc` and a `__xyz` file (the standardization
    splits nc_xyz_intersect tracks into both sides) is one track, not two,
    and crossing it with itself would fabricate ~zero-difference events.
    """
    ix1 = np.floor(x1 / GRID_CELL_DEG).astype(np.int64)
    iy1 = np.floor(y1 / GRID_CELL_DEG).astype(np.int64)
    ix2 = np.floor(x2 / GRID_CELL_DEG).astype(np.int64)
    iy2 = np.floor(y2 / GRID_CELL_DEG).astype(np.int64)
    ixmin = np.minimum(ix1, ix2)
    nx = np.abs(ix2 - ix1) + 1
    iymin = np.minimum(iy1, iy2)
    ny = np.abs(iy2 - iy1) + 1
    ncell = nx * ny

    S = len(x1)
    total = int(ncell.sum())
    starts = np.concatenate(([0], np.cumsum(ncell)[:-1]))
    rep = np.repeat(np.arange(S, dtype=np.int64), ncell)
    off = np.arange(total, dtype=np.int64) - np.repeat(starts, ncell)
    nyr = np.repeat(ny, ncell)
    cx = np.repeat(ixmin, ncell) + off // nyr
    cy = np.repeat(iymin, ncell) + off % nyr
    key = (cx + (1 << 20)) * (1 << 21) + (cy + (1 << 20))

    order = np.argsort(key, kind="stable")
    key_s = key[order]
    seg_s = rep[order]
    idr_s = seg_idrank[seg_s]

    pair_key = key_s * np.int64(n_idranks + 1) + idr_s
    unique_cell_track = np.unique(pair_key)
    cell_keys, track_counts = np.unique(
        unique_cell_track // np.int64(n_idranks + 1), return_counts=True,
    )
    active_keys = cell_keys[track_counts >= 2]
    logger.info(
        "grid: %d segment-cell entries, %d non-empty cells, %d cells with >=2 track ids",
        total, len(np.unique(key_s)), len(active_keys),
    )

    ci_parts: list[np.ndarray] = []
    cj_parts: list[np.ndarray] = []
    for k in active_keys:
        lo = int(np.searchsorted(key_s, k, "left"))
        hi = int(np.searchsorted(key_s, k, "right"))
        s = seg_s[lo:hi]
        tr = idr_s[lo:hi]
        o = np.argsort(tr, kind="stable")
        tr_o = tr[o]
        s_o = s[o]
        bnd = np.flatnonzero(np.diff(tr_o)) + 1
        gstart = np.concatenate(([0], bnd))
        gend = np.concatenate((bnd, [len(tr_o)]))
        for a in range(len(gstart)):
            ia = s_o[gstart[a]:gend[a]]
            if len(ia) == 0:
                continue
            for b in range(a + 1, len(gstart)):
                ib = s_o[gstart[b]:gend[b]]
                if len(ib) == 0:
                    continue
                # Sharing a coarse grid cell is necessary but can create a
                # very large Cartesian product for dense, nearly collinear
                # tracks.  A true segment intersection also requires the two
                # segment bounding boxes to overlap.  Apply that exact
                # necessary condition in bounded chunks before retaining the
                # candidate ids; this changes cost, not the event set.
                block = max(1, INTERSECT_CHUNK // len(ib))
                for start in range(0, len(ia), block):
                    aa = np.repeat(ia[start:start + block], len(ib))
                    bb = np.tile(ib, min(block, len(ia) - start))
                    overlap = (
                        (np.minimum(x1[aa], x2[aa]) <= np.maximum(x1[bb], x2[bb]))
                        & (np.minimum(x1[bb], x2[bb]) <= np.maximum(x1[aa], x2[aa]))
                        & (np.minimum(y1[aa], y2[aa]) <= np.maximum(y1[bb], y2[bb]))
                        & (np.minimum(y1[bb], y2[bb]) <= np.maximum(y1[aa], y2[aa]))
                    )
                    if overlap.any():
                        aa = aa[overlap]
                        bb = bb[overlap]
                        rx = x2[aa] - x1[aa]
                        ry = y2[aa] - y1[aa]
                        sx = x2[bb] - x1[bb]
                        sy = y2[bb] - y1[bb]
                        denom = rx * sy - ry * sx
                        nonparallel = np.abs(denom) > DENOM_EPS
                        if not nonparallel.any():
                            continue
                        aa = aa[nonparallel]
                        bb = bb[nonparallel]
                        rx = rx[nonparallel]
                        ry = ry[nonparallel]
                        sx = sx[nonparallel]
                        sy = sy[nonparallel]
                        denom = denom[nonparallel]
                        qx = x1[bb] - x1[aa]
                        qy = y1[bb] - y1[aa]
                        t = (qx * sy - qy * sx) / denom
                        u = (qx * ry - qy * rx) / denom
                        intersects = (t >= 0.0) & (t <= 1.0) & (u >= 0.0) & (u <= 1.0)
                        if intersects.any():
                            ci_parts.append(aa[intersects])
                            cj_parts.append(bb[intersects])

    if not ci_parts:
        return np.empty(0, np.int64), np.empty(0, np.int64)
    ci = np.concatenate(ci_parts)
    cj = np.concatenate(cj_parts)
    enc = np.minimum(ci, cj) * np.int64(S) + np.maximum(ci, cj)
    enc = np.unique(enc)
    logger.info("candidates: %d raw -> %d unique segment pairs", len(ci), len(enc))
    return enc // S, enc % S


def exact_intersections(
    rt: RegionTracks, ci: np.ndarray, cj: np.ndarray, logger: logging.Logger,
) -> tuple[dict[str, np.ndarray], int]:
    """Vectorized exact segment-pair intersection; interpolate depth and time.

    Segment i (track A): P1 + t*(P2-P1); segment j (track B): Q1 + u*(Q2-Q1).
    t = cross(Q-P, s)/cross(r, s); u = cross(Q-P, r)/cross(r, s).
    Returns (dict of per-event arrays, n parallel/collinear candidates skipped).
    """
    x1 = rt.flat("x1"); y1 = rt.flat("y1")
    x2 = rt.flat("x2"); y2 = rt.flat("y2")
    d1 = rt.flat("d1"); d2 = rt.flat("d2")
    t1 = rt.flat("t1"); t2 = rt.flat("t2")

    out: dict[str, list[np.ndarray]] = {k: [] for k in ("i", "j", "cx", "cy", "da", "db", "ta", "tb")}
    n_parallel = 0
    n_events = 0
    for s0 in range(0, len(ci), INTERSECT_CHUNK):
        a = ci[s0:s0 + INTERSECT_CHUNK]
        b = cj[s0:s0 + INTERSECT_CHUNK]
        rx = x2[a] - x1[a]
        ry = y2[a] - y1[a]
        sx = x2[b] - x1[b]
        sy = y2[b] - y1[b]
        denom = rx * sy - ry * sx
        ok_den = np.abs(denom) > DENOM_EPS
        n_parallel += int((~ok_den).sum())
        if not ok_den.any():
            continue
        a = a[ok_den]; b = b[ok_den]
        rx = rx[ok_den]; ry = ry[ok_den]
        sx = sx[ok_den]; sy = sy[ok_den]
        denom = denom[ok_den]
        qx = x1[b] - x1[a]
        qy = y1[b] - y1[a]
        t = (qx * sy - qy * sx) / denom
        u = (qx * ry - qy * rx) / denom
        keep = (t >= 0.0) & (t <= 1.0) & (u >= 0.0) & (u <= 1.0)
        if not keep.any():
            continue
        a = a[keep]; b = b[keep]
        t = t[keep]; u = u[keep]
        rx = rx[keep]; ry = ry[keep]
        out["i"].append(a); out["j"].append(b)
        out["cx"].append(x1[a] + t * rx)
        out["cy"].append(y1[a] + t * ry)
        out["da"].append(d1[a] + t * (d2[a] - d1[a]))
        out["db"].append(d1[b] + u * (d2[b] - d1[b]))
        out["ta"].append(t1[a] + t * (t2[a] - t1[a]))
        out["tb"].append(t1[b] + u * (t2[b] - t1[b]))
        n_events += int(len(a))
    logger.info(
        "exact test: %d candidates, %d parallel/collinear skipped, %d intersecting",
        len(ci), n_parallel, n_events,
    )
    res = {k: (np.concatenate(v) if v else np.empty(0)) for k, v in out.items()}
    return res, n_parallel


def orient_and_filter(
    res: dict[str, np.ndarray],
    rt: RegionTracks,
    bbox: tuple[float, float, float, float],
    logger: logging.Logger,
    *,
    include_segment_identity: bool = False,
) -> tuple[pd.DataFrame, dict]:
    """Keep crossings inside the true bbox with finite depths, dedup
    vertex-sharing duplicates, apply the ordering convention.

    Returns (events DataFrame, filter counts for the report).
    """
    lon0, lon1, lat0, lat1 = bbox
    counts = {"raw": int(len(res["cx"])), "inside": 0, "nan_depth": 0, "finite": 0, "dup": 0, "final": 0}
    if counts["raw"] == 0:
        logger.info("no intersecting segment pairs after exact test")
        return pd.DataFrame(columns=EVENT_COLUMNS), counts

    cx, cy = res["cx"], res["cy"]
    inside = (cx >= lon0) & (cx <= lon1) & (cy >= lat0) & (cy <= lat1)
    counts["inside"] = int(inside.sum())
    da, db = res["da"][inside], res["db"][inside]
    ta, tb = res["ta"][inside], res["tb"][inside]
    cx, cy = cx[inside], cy[inside]
    i_idx = res["i"][inside]
    j_idx = res["j"][inside]
    finite = np.isfinite(da) & np.isfinite(db)
    counts["nan_depth"] = int((~finite).sum())
    counts["finite"] = int(finite.sum())
    da, db = da[finite], db[finite]
    ta, tb = ta[finite], tb[finite]
    cx, cy = cx[finite], cy[finite]
    i_idx, j_idx = i_idx[finite], j_idx[finite]

    seg_track = rt.flat("seg_track")
    trk_a = seg_track[i_idx]
    trk_b = seg_track[j_idx]

    # Dedup vertex-sharing duplicates per canonical track pair.
    n_tracks = len(rt.track_ids)
    pk = np.minimum(trk_a, trk_b) * n_tracks + np.maximum(trk_a, trk_b)
    order = np.lexsort((cy, cx, pk))
    pk_s = pk[order]
    cx_s = cx[order]
    cy_s = cy[order]
    keep = np.ones(len(order), dtype=bool)
    if len(order) > 1:
        same_pair = pk_s[1:] == pk_s[:-1]
        close = (
            (np.abs(cx_s[1:] - cx_s[:-1]) <= DEDUP_EPS_DEG)
            & (np.abs(cy_s[1:] - cy_s[:-1]) <= DEDUP_EPS_DEG)
        )
        keep[1:] = ~(same_pair & close)
    counts["dup"] = int(len(order) - keep.sum())
    sel = order[keep]
    counts["final"] = int(len(sel))

    trk_a = trk_a[sel]
    trk_b = trk_b[sel]
    da = da[sel]; db = db[sel]
    ta = ta[sel]; tb = tb[sel]
    cx = cx[sel]; cy = cy[sel]

    # MGD77T can supply known UTC without a NetCDF intermediate. Missing or
    # unspecified source timezone never supplies an ordering time.
    is_nc = np.array([s in {"nc", "mgd77t"} for s in rt.track_source])
    lex_rank = np.argsort(np.array(rt.track_ids), kind="stable")
    rank = np.empty(n_tracks, dtype=np.int64)
    rank[lex_rank] = np.arange(n_tracks)
    arb_rank = np.where(is_nc, rank, rank + n_tracks)

    a_nc = is_nc[trk_a]
    b_nc = is_nc[trk_b]
    use_time = a_nc & b_nc & np.isfinite(ta) & np.isfinite(tb)
    swap_time = tb < ta  # strict: tie keeps A (lower segment index) first
    swap_arb = arb_rank[trk_b] < arb_rank[trk_a]
    swap = np.where(use_time, swap_time, swap_arb)

    tid_a = np.array(rt.track_ids)[trk_a]
    tid_b = np.array(rt.track_ids)[trk_b]
    st_a = np.array(rt.track_source)[trk_a]
    st_b = np.array(rt.track_source)[trk_b]

    tid_first = np.where(swap, tid_b, tid_a)
    tid_second = np.where(swap, tid_a, tid_b)
    st_first = np.where(swap, st_b, st_a)
    st_second = np.where(swap, st_a, st_b)
    depth_first = np.where(swap, db, da)
    depth_second = np.where(swap, da, db)
    t_first = np.where(swap, tb, ta)
    t_second = np.where(swap, ta, tb)

    pair_type = np.where(
        st_first == "nc",
        np.where(st_second == "nc", "nc_x_nc", "nc_x_xyz"),
        "xyz_x_xyz",
    )
    pair_type = np.where(
        (st_first == "mgd77t") & (st_second == "mgd77t"), "mgd77t_x_mgd77t", pair_type,
    )
    # Canonical (lexicographic) pair key, independent of the event orientation.
    first_le = tid_first <= tid_second
    canonical_a = np.where(first_le, tid_first, tid_second)
    canonical_b = np.where(first_le, tid_second, tid_first)

    events = pd.DataFrame(
        {
            "pair_key": [f"{a}|{b}" for a, b in zip(canonical_a, canonical_b)],
            "track_id_first": tid_first,
            "track_id_second": tid_second,
            "source_type_pair": pair_type,
            "crossing_lon": cx,
            "crossing_lat": cy,
            "depth_first_m": depth_first,
            "depth_second_m": depth_second,
            "diff_m": depth_second - depth_first,
            "time_first": pd.to_datetime(
                np.where(np.isfinite(t_first), t_first, np.nan), unit="s", errors="coerce"
            ),
            "time_second": pd.to_datetime(
                np.where(np.isfinite(t_second), t_second, np.nan), unit="s", errors="coerce"
            ),
            "ordering_basis": np.where(use_time, "time", "arbitrary"),
        }
    )
    if include_segment_identity:
        events["segment_id_first"] = np.where(swap, j_idx[sel], i_idx[sel]).astype(np.int64)
        events["segment_id_second"] = np.where(swap, i_idx[sel], j_idx[sel]).astype(np.int64)
    logger.info(
        "events: %(raw)d raw -> %(inside)d inside bbox -> %(nan_depth)d dropped "
        "for NaN depth -> %(dup)d vertex duplicates -> %(final)d final",
        counts,
    )
    return events, counts


def pair_and_track_stats(
    events: pd.DataFrame, rt: RegionTracks
) -> tuple[pd.DataFrame, pd.DataFrame]:
    src = {t: s for t, s in zip(rt.track_ids, rt.track_source)}
    empty_pair = pd.DataFrame()
    empty_track = pd.DataFrame()
    if events is None or events.empty:
        return empty_pair, empty_track

    pair_stats = (
        events.groupby(
            ["pair_key", "track_id_first", "track_id_second", "source_type_pair"],
            sort=True,
        )
        .agg(
            n_crossovers=("diff_m", "size"),
            median_diff_m=("diff_m", "median"),
            nmad_diff_m=("diff_m", nmad),
            median_abs_diff_m=("diff_m", lambda v: float(np.median(np.abs(v)))),
            n_ordered_by_time=("ordering_basis", lambda s: int((s == "time").sum())),
        )
        .reset_index()
    )

    # Track-level residual: this track's depth minus the partner's, per event.
    side_a = pd.DataFrame(
        {
            "track_id": events["track_id_first"].to_numpy(),
            "residual_m": events["depth_first_m"].to_numpy()
            - events["depth_second_m"].to_numpy(),
        }
    )
    side_b = pd.DataFrame(
        {
            "track_id": events["track_id_second"].to_numpy(),
            "residual_m": events["depth_second_m"].to_numpy()
            - events["depth_first_m"].to_numpy(),
        }
    )
    both = pd.concat([side_a, side_b], ignore_index=True)
    track_stats = (
        both.groupby("track_id")
        .agg(
            n_crossovers=("residual_m", "size"),
            median_signed_diff_m=("residual_m", "median"),
            median_abs_diff_m=("residual_m", lambda v: float(np.median(np.abs(v)))),
            nmad_signed_diff_m=("residual_m", nmad),
        )
        .reset_index()
    )
    partners = pd.concat(
        [
            pd.DataFrame(
                {"track_id": events["track_id_first"], "partner": events["track_id_second"]}
            ),
            pd.DataFrame(
                {"track_id": events["track_id_second"], "partner": events["track_id_first"]}
            ),
        ]
    )
    track_stats["n_partner_tracks"] = (
        track_stats["track_id"].map(partners.groupby("track_id")["partner"].nunique())
    )
    track_stats["source_type"] = track_stats["track_id"].map(src)
    return pair_stats, track_stats


def region_summary_rows(
    tile: str, events: pd.DataFrame, rt: RegionTracks, time_qc: dict[str, dict],
) -> tuple[list[dict], dict]:
    rows: list[dict] = []
    for pt in ("nc_x_nc", "nc_x_xyz", "xyz_x_xyz"):
        ev = events[events["source_type_pair"] == pt] if events is not None and not events.empty else None
        row = {
            "region": tile,
            "source_type_pair": pt,
            "n_tracks_nc": rt.n_nc,
            "n_tracks_xyz": rt.n_xyz,
            "n_track_pairs": int(ev["pair_key"].nunique()) if ev is not None else 0,
            "n_crossovers": int(len(ev)) if ev is not None else 0,
            "median_abs_diff_m": float("nan"),
            "p90_abs_diff_m": float("nan"),
            "nmad_abs_diff_m": float("nan"),
            "median_signed_diff_m": float("nan"),
            "nmad_signed_diff_m": float("nan"),
        }
        if ev is not None and len(ev):
            x = ev["diff_m"].to_numpy()
            row["median_abs_diff_m"] = float(np.median(np.abs(x)))
            row["p90_abs_diff_m"] = float(np.percentile(np.abs(x), 90))
            row["nmad_abs_diff_m"] = nmad(np.abs(x))
            row["median_signed_diff_m"] = float(np.median(x))
            row["nmad_signed_diff_m"] = nmad(x)
        rows.append(row)

    nc_ids = [t for t, s in zip(rt.track_ids, rt.track_source) if s == "nc"]
    qc = [time_qc[t] for t in nc_ids if t in time_qc]
    tmin = [r["time_min"] for r in qc if pd.notna(r["time_min"])]
    tmax = [r["time_max"] for r in qc if pd.notna(r["time_max"])]
    qrow = {
        "region": tile,
        "n_nc_tracks_used": len(nc_ids),
        "n_tracks_with_missing_time": sum(1 for r in qc if r["n_time_nat"] > 0),
        "n_monotonic_violations": sum(1 for r in qc if not r["monotonic_ok"]),
        "n_epoch_violations": sum(1 for r in qc if not r["epoch_ok"]),
        "n_backward_steps_total": sum(r["n_backward_steps"] for r in qc),
        "time_min": min(tmin) if tmin else pd.NaT,
        "time_max": max(tmax) if tmax else pd.NaT,
    }
    return rows, qrow
