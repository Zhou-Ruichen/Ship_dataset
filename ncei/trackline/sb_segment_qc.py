"""Spatially held-out singlebeam scale and segment QC against survey data."""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import polars as pl
import pyarrow as pa
from scipy.spatial import cKDTree
from scipy.stats import binom

from _common.cells import compute_bins, decode_cell_key, encode_cell_key
from _common.file_disposition import apply_rules
from _common.singlebeam_bias import bias_decision, nmad
from . import disposition, global_disposition
from .crossover import GAP_BREAK_DEG, time_to_seconds
from .file_cells import aggregate_points

DERIVED = Path("ncei/derived")
SB = DERIVED / "singlebeam"
MB = DERIVED / "validation_cells_1min_r3/strict_primary_multibeam_cells.parquet"
QUALITY = DERIVED / "sb_track_quality_global_r3/track_quality.parquet"
CROSS = DERIVED / "global_sb_crossover_audit/crossovers.parquet"
ENTRY = Path("ncei/manifests/bathymetry_entry_manifest.parquet")
HEADERS = DERIVED / "processing_revision_20261025/source_corrections/trackline_source_corrections.parquet"
SWATH = DERIVED / "swath_qc_20261120_file_r3/combined_cells_1min.parquet"
JAMSTEC = Path("jamstec/multibeam/derived/validation_cells_1min/primary_ship_validation_cells_1min.parquet")
FOLDS = range(5)
FULL = 5
ARMS = {"grid": 3, "C_tight": 2, "C": 3, "C_loose": 4}
SOUND_SPEEDS = (1463.0, 1500.0, 800.0 * 1.8288)
PDR_STEPS = np.unique([speed * seconds / 2 for speed in SOUND_SPEEDS for seconds in (1, 2)])
SCALE_FACTORS = (1.8288, 1500 / 800, 1463 / 800, 0.75, 2.0, 1 / 0.3048,
                 1500 / 1463, 1500 / (800 * 1.8288))
CELL_COLS = ["track_id", "source_type", "cell_id", "lon_bin", "lat_bin", "median_depth_m", "n_unique_triples"]
POINT_COLS = ["point_index_in_track", "time", "lon", "lat", "depth_m_positive_down", "point_check_pass_basic"]


def spatial_blocks(lon_bin, lat_bin):
    return (lon_bin // 60).astype(np.int64) + 360 * (lat_bin // 60).astype(np.int64)


def spatial_fold(block):
    # Block group 5 was reserved for exploratory head-track diagnosis.
    return ((block * 2654435761 ^ (block * 2246822519 >> 17)) % 6).astype(np.int8)


def gross(depth):
    return np.maximum(500.0, 0.2 * depth)


def cell_key():
    return (pl.col("lon_bin").cast(pl.Int64) + 21601 * pl.col("lat_bin")).alias("key")


class Multibeam:
    def __init__(self):
        frame = pl.read_parquet(MB, columns=["lon_bin", "lat_bin", "representative_depth_m"]).select(
            cell_key(), pl.col("representative_depth_m").alias("mb")
        ).sort("key")
        self.key = frame["key"].to_numpy()
        self.depth = frame["mb"].to_numpy()
        assert np.all(np.diff(self.key) > 0) and np.isfinite(self.depth).all()

    def lookup(self, key):
        loc = np.searchsorted(self.key, key).clip(max=len(self.key) - 1)
        return np.where(self.key[loc] == key, self.depth[loc], np.nan)

    def controls(self, cells):
        controls = cells.select("key", "cell_id", "lon_bin", "lat_bin").unique("key").sort("key")
        x, y = (controls[name].to_numpy() for name in ("lon_bin", "lat_bin"))
        dep = self.lookup(controls["key"].to_numpy())
        block = spatial_blocks(x, y)
        neighbor = np.zeros(len(x))
        for dx, dy in ((0, 1), (0, -1), (1, 0), (-1, 0), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            xx, yy = (x + dx) % 21600, y + dy
            same_block = spatial_blocks(xx, yy) == block
            delta = abs(self.lookup(encode_cell_key(xx, yy)) - dep)
            neighbor = np.fmax(neighbor, np.where(same_block, delta, np.nan))
        ids = controls.filter(pl.Series(np.isfinite(dep))).select("cell_id").lazy()
        spreads = []
        for path, column in [(SWATH, "iqr_depth_between_file_cells_m"), (JAMSTEC, "iqr_depth_between_file_cells")]:
            spreads.append(pl.scan_parquet(path).select("cell_id", pl.col(column).alias(path.stem + "_iqr"))
                           .join(ids, on="cell_id", how="semi").collect())
        controls = controls.with_columns(pl.Series("mb", dep), pl.Series("fold", spatial_fold(block)),
                                        pl.Series("block", block), pl.Series("relief", neighbor))
        controls = controls.join(spreads[0], on="cell_id", how="left").join(spreads[1], on="cell_id", how="left")
        # Within-cell spread between file medians and half the maximum adjacent-cell relief.
        return controls.select("key", "fold", "block", "mb", "relief", pl.max_horizontal(
            pl.col(SWATH.stem + "_iqr").fill_null(0) / 1.349,
            pl.col(JAMSTEC.stem + "_iqr").fill_null(0) / 1.349,
            pl.col("relief") / 2,
        ).alias("mb_sigma"))


def load_cells(root, ids):
    return (pl.read_parquet(sorted(root.glob("*.parquet")), columns=CELL_COLS)
            .join(ids, on=["track_id", "source_type"], how="inner", validate="m:1")
            .with_columns(cell_key()).sort("track", "key"))


def load_crossovers(ids, mb):
    cols = ["track_id_first", "track_id_second", "source_type_pair", "crossing_lon", "crossing_lat",
            "depth_first_m", "depth_second_m", "time_first", "time_second"]
    events = pl.read_parquet(CROSS, columns=cols).with_row_index("event")
    for side in ("first", "second"):
        kind = (pl.col("source_type_pair").str.starts_with("nc") if side == "first" else
                pl.col("source_type_pair") == "nc_x_nc")
        names = {"track": side, "track_id": "track_id_" + side, "source_type": "source_" + side}
        events = (events.with_columns(pl.when(kind).then(pl.lit("ncei_nc")).otherwise(pl.lit("ncei_xyz"))
                                     .alias("source_" + side))
                  .join(ids.rename(names), on=[names["track_id"], names["source_type"]], how="inner"))
    events = events.sort("event")
    x, y = compute_bins(events["crossing_lon"].to_numpy(), events["crossing_lat"].to_numpy(), cells_per_degree=60)
    key = encode_cell_key(x, y)
    west, south = x // 600, y // 600
    return events.with_columns(
        pl.Series("key", key), pl.Series("fold", spatial_fold(spatial_blocks(x, y))),
        pl.Series("tile", west + 36 * south), pl.Series("no_mb", np.isnan(mb.lookup(key))),
        (pl.col("depth_second_m") - pl.col("depth_first_m")).alias("diff_m"),
    )


def representative_crossovers(events):
    """Keep the crossing nearest the centre of each pair's one-minute cell."""
    x, y = decode_cell_key(events["key"].to_numpy())
    lon = (x + .5) / 60 - 180
    lat = (y + .5) / 60 - 90
    distance2 = ((events["crossing_lon"].to_numpy() - lon) * np.cos(np.deg2rad(lat))) ** 2
    distance2 += (events["crossing_lat"].to_numpy() - lat) ** 2
    return (events.with_columns(pl.min_horizontal("first", "second").alias("pair_a"),
                                pl.max_horizontal("first", "second").alias("pair_b"),
                                pl.Series("distance2", distance2))
            .filter((pl.col("depth_first_m") > 0) & (pl.col("depth_second_m") > 0))
            .sort("distance2", "event").unique(subset=["pair_a", "pair_b", "key"], keep="first")
            .drop("distance2", "pair_a", "pair_b").sort("event"))


def slices(frame, column, size):
    values = frame[column].to_numpy()
    return np.searchsorted(values, np.arange(size + 1))


def crossover_evidence(events, biases):
    p = pl.col
    tiles = events.group_by("tile").agg(pl.len().alias("tile_n"), p("diff_m").median().alias("tile_median"))
    events = events.join(tiles, on="tile").with_columns((p("diff_m") - p("tile_median")).abs().alias("ad"))
    events = events.with_columns((p("ad").median().over("tile") * 1.4826).alias("tile_nmad"))
    first, second = (events[name].to_numpy() for name in ("first", "second"))
    fallback = p("source_type_pair").replace_strict(global_disposition.FALLBACK_NMAD_M)
    threshold = pl.when(p("tile_n") >= global_disposition.MIN_TILE_EVENTS).then(p("tile_nmad")).otherwise(fallback)
    events = events.with_columns((threshold * global_disposition.MISFIT_FACTOR).alias("threshold"),
                                 (p("diff_m") + pl.Series(biases[first] - biases[second])).alias("post"))
    sides = pl.concat([events.select(p(side).alias("track"), (sign * p("diff_m")).alias("raw"), "post", "threshold")
                      for side, sign in (("first", -1), ("second", 1))])
    return sides.group_by("track").agg(
        pl.len().alias("n_crossovers"), p("raw").abs().median().alias("crossover_raw_median_abs_diff_m"),
        p("post").abs().median().alias("crossover_post_median_abs_diff_m"),
        p("raw").median().alias("crossover_median_signed_diff_m"),
        (p("post").abs() / p("threshold")).median().alias("crossover_post_threshold_ratio_median"),
    ).to_pandas().set_index("track")


def replay_r3(cells, tracks, ends, events, fold):
    fit = []
    for left, right in zip(ends[:-1], ends[1:]):
        group = cells.slice(int(left), int(right - left))
        training = group.filter((pl.col("fold") != fold) & pl.col("mb").is_finite())
        dz = training["median_depth_m"].to_numpy() - training["mb"].to_numpy()
        fit.append(bias_decision(pd.Series(dz), pd.Series(training["n_unique_triples"].to_numpy())))
    table = pd.DataFrame(fit, columns=["bias_m", "nmad_m", "applied", "gate_reason"]).join(tracks)
    table["pre_offset_m"] = table.bias_m.where(table.applied, 0.0)
    evidence = crossover_evidence(events.filter(pl.col("fold") != fold), table.pre_offset_m.to_numpy())
    table = table.join(evidence)
    table["n_crossovers"] = table.n_crossovers.fillna(0).astype(int)
    rules = (
        *disposition.HARD_QC_RULES,
        *disposition.crossover_disposition_rules(
            "applied", "gate_reason", "bias_m",
            lambda row: row.n_crossovers >= global_disposition.NMIN_CROSSOVERS
            and np.isfinite(row.crossover_post_threshold_ratio_median)
            and row.crossover_post_threshold_ratio_median > 1.0,
            "post_correction_misfit_above_3x_global_tile_nmad",
        ),
    )
    table[["A_action", "A_reason"]] = apply_rules(table, rules, disposition.DEFAULT_DISPOSITION)
    table["A_offset_m"] = table.pre_offset_m.where(table.A_action.eq("correct"), 0.0)
    return table


def scale_decision(group, fold, a_offset, velocity):
    """Use block-balanced medians of ratios (L1 fit to relative residuals)."""
    train = group.filter((pl.col("fold") != fold) & pl.col("mb").is_finite()
                         & (pl.col("mb") >= 500) & (pl.col("mb_sigma") <= 150))
    count = len(train)
    ratios = (train.with_columns((pl.col("median_depth_m") / pl.col("mb")).alias("ratio"))
              .group_by("block").agg(pl.col("ratio").median(), pl.len()).filter(pl.col("len") >= 3)["ratio"].to_numpy())
    n_blocks = len(ratios)
    if n_blocks < 6 or count < 20:
        return "keep_A", 1.0, None, n_blocks, count, None
    k = float(np.median(ratios))
    edge = int(binom.ppf(0.025, n_blocks, 0.5))
    lo, hi = np.sort(ratios)[[edge, n_blocks - 1 - edge]]
    significant = (lo > 1.01 or hi < 0.99)
    candidates = np.asarray(SCALE_FACTORS)
    if 1400 <= velocity <= 1600:
        candidates = np.append(candidates, velocity / 1500)
    candidates = np.unique(np.r_[candidates, 1 / candidates])
    candidates = candidates[abs(candidates - 1) >= 0.01]
    match = float(candidates[np.argmin(abs(np.log(k / candidates)))])
    tolerance = 0.006 if abs(match - 1) < 0.05 else 0.025
    near = abs(k / match - 1) <= tolerance
    consistent = np.mean(abs(ratios / match - 1) <= 2 * tolerance) >= 0.8
    raw, mb = (train[name].to_numpy() for name in ("median_depth_m", "mb"))
    a_err, b_err = abs(raw - a_offset - mb), abs(raw / match - mb)
    frac = float(np.mean(a_err > gross(mb)))
    if (significant and near and consistent and np.median(b_err) <= 0.8 * np.median(a_err)
            and np.mean(b_err > gross(mb)) <= frac):
        return "correct_scale", match, k, n_blocks, count, frac
    if significant and not near and frac >= 0.5:
        return "reject_unmatched_scale", 1.0, k, n_blocks, count, frac
    return "keep_A", 1.0, k, n_blocks, count, frac


def fit_actions(cells, tracks, ends, events):
    tables = []
    for fold in (*FOLDS, FULL):
        if fold == FULL:
            a = tracks.copy()
            a["A_action"], a["A_reason"] = a.disposition, a.reason
            a["A_offset_m"] = a.bias_m.where(a.disposition.eq("correct"), 0.0)
        else:
            a = replay_r3(cells, tracks[["track_id", "source_type", "disposition", "velocity",
                                         "hard_qc_zero_cells", "hard_qc_backward_time"]], ends, events, fold)
        decisions = []
        for i, (left, right) in enumerate(zip(ends[:-1], ends[1:])):
            row = a.iloc[i]
            decisions.append(scale_decision(cells.slice(int(left), int(right - left)), fold if fold != FULL else -1,
                                            row.A_offset_m, row.velocity)
                             if row.A_action != "reject" else ("A_reject", 1.0, None, 0, 0, None))
        decisions = pd.DataFrame(decisions, columns=["B_action", "scale_k", "fitted_k", "n_blocks", "n_controls", "A_train_gross"])
        a = a.join(decisions)
        a["B_offset_m"] = a.A_offset_m.where(a.B_action.ne("correct_scale"), 0.0)
        keep = ["track_id", "source_type", "disposition", "A_action", "A_reason", "A_offset_m", "B_action",
                "B_offset_m", "scale_k", "fitted_k", "n_blocks", "n_controls", "A_train_gross", "velocity"]
        tables.append(a[keep].assign(track=np.arange(len(a), dtype=np.int32), fold=fold))
        print(f"fold {fold}: A/B actions ready", flush=True)
    return tables


def continuity(points):
    lon, lat = points.lon.to_numpy(), points.lat.to_numpy()
    dt = np.diff(points.time.to_numpy()) / np.timedelta64(1, "s")
    cadence = dt[np.isfinite(dt) & (dt > 0)]
    time_limit = max(120, 5 * np.median(cadence)) if len(cadence) else np.inf
    dx = (np.diff(lon) + 180) % 360 - 180
    dy = np.diff(lat)
    km = 111.195 * np.hypot(dx * np.cos(np.deg2rad((lat[1:] + lat[:-1]) / 2)), dy)
    link = (abs(np.diff(points.point_index_in_track.to_numpy())) == 1) & (np.hypot(dx, dy) <= GAP_BREAK_DEG)
    link &= ~np.isfinite(dt) | ((dt >= 0) & (dt <= time_limit))
    return np.r_[True, link], np.r_[0, np.cumsum(km)], np.r_[0, np.cumsum(~link)]


def pdr_pairs(depth, link, dist, leg, keys):
    delta = np.diff(depth)
    candidates = []
    for i in np.flatnonzero(link[1:] & (abs(delta) >= 650) & (abs(delta) <= 1650)):
        if i < 2 or i + 2 >= len(delta) or leg[i - 2] != leg[i + 3]:
            continue
        j = np.argmin(abs(PDR_STEPS - abs(delta[i])))
        step = PDR_STEPS[j]
        if abs(abs(delta[i]) - step) > 0.10 * step:
            continue
        if np.max(abs(delta[[i - 2, i - 1, i + 1, i + 2]])) > 0.20 * step:
            continue
        candidates.append((i + 1, int(round(step / 750)), float(delta[i])))
    last = {}
    for end, order, jump in candidates:
        sign = int(np.sign(jump))
        opposite = (order, -sign)
        start, entry_jump = last.get(opposite, (-1, 0))
        if (start >= 0 and end - start >= 3 and leg[start] == leg[end] and dist[end] - dist[start] <= 300
                and abs(entry_jump + jump) <= 0.12 * abs(entry_jump)
                and len(np.unique(keys[start:end])) >= 3):
            yield start, end, (entry_jump - jump) / 2
        last[order, sign] = end, jump


def residual_segments(residual, limit, keys, dist, leg):
    bad = np.flatnonzero(abs(residual) > limit)
    if not len(bad):
        return
    supported = np.r_[0, np.cumsum(np.isfinite(residual))]
    before, after = bad[:-1], bad[1:]
    split = ((leg[before] != leg[after]) | (dist[after] - dist[before] > 25)
             | (supported[after] - supported[before + 1] > 0)
             | (np.sign(residual[before]) != np.sign(residual[after])))
    for group in np.split(bad, np.flatnonzero(split) + 1):
        if len(np.unique(keys[group])) >= 3:
            yield int(group[0]), int(group[-1]) + 1, len(np.unique(keys[group]))


class TrackCrossovers:
    def __init__(self, track, event_sides, ends):
        a, b = ends[track:track + 2]
        side = event_sides.slice(int(a), int(b - a))
        self.row = side["event_row"].to_numpy()
        self.first = side["is_first"].to_numpy()
        self.matched = None

    def match(self, points, indices, candidate):
        """Recover audit endpoint identity with position, depth and time."""
        n_events = len(self.row)
        if not n_events or not candidate.any():
            return np.empty(0, np.int64), np.empty(0, np.int64), np.empty(0, np.int64)
        ev = WORK["event_arrays"]
        row = self.row
        findex = np.where(self.first, 0, 1)
        xy = ev["xy"][row]
        depth = ev["depth"][row, findex]
        event_time = ev["time"][row, findex]
        raw_xy = points[["lon", "lat"]].to_numpy()
        raw_z = points.depth_m_positive_down.to_numpy()
        raw_time = time_to_seconds(points.time)
        raw_to_selected = np.full(len(points), -1, dtype=np.int64)
        raw_to_selected[indices] = np.arange(len(indices))
        changed = np.zeros(len(points), dtype=bool)
        changed[indices] = candidate
        dxy = np.diff(raw_xy, axis=0)
        length = np.hypot(dxy[:, 0], dxy[:, 1])
        seg = np.flatnonzero((changed[1:] | changed[:-1]) & (length > 0) & (length <= GAP_BREAK_DEG)
                             & np.isfinite(raw_z[1:]) & np.isfinite(raw_z[:-1]))
        tree = cKDTree(xy)
        matches = []
        for start in range(0, len(seg), 512):
            batch = seg[start:start + 512]
            radius = length[batch] / 2 + 2e-7
            candidates = tree.query_ball_point((raw_xy[batch] + raw_xy[batch + 1]) / 2, radius)
            count = np.fromiter(map(len, candidates), dtype=np.int64, count=len(batch))
            if not count.sum():
                continue
            event = np.concatenate(candidates).astype(np.int64)
            pair = np.repeat(batch, count)
            delta = xy[event] - raw_xy[pair]
            unit = dxy[pair] / length[pair, None]
            along = (delta * unit).sum(axis=1)
            across = abs(delta[:, 0] * unit[:, 1] - delta[:, 1] * unit[:, 0])
            fraction = (along / length[pair]).clip(0, 1)
            model_depth = raw_z[pair] + fraction * (raw_z[pair + 1] - raw_z[pair])
            model_time = raw_time[pair] + fraction * (raw_time[pair + 1] - raw_time[pair])
            good = ((across <= 2e-7) & (along >= -2e-7) & (along <= length[pair] + 2e-7)
                    & (abs(model_depth - depth[event]) <= 0.02)
                    & (~np.isfinite(event_time[event]) | (abs(model_time - event_time[event]) <= 0.05)))
            pair, fraction = pair[good], fraction[good]
            left = np.where(fraction < 1 - 1e-8, raw_to_selected[pair], -1)
            right = np.where(fraction > 1e-8, raw_to_selected[pair + 1], -1)
            if len(pair):
                matches.append(np.column_stack([event[good], left, right]))
        if not matches:
            return np.empty(0, np.int64), np.empty(0, np.int64), np.empty(0, np.int64)
        return tuple(np.concatenate(matches).T)

    def pdr_support(self, start, end, offset, fold, action):
        event, left, right = self.matched
        inside = ((left >= start) & (left < end)) | ((right >= start) & (right < end))
        event = np.unique(event[inside])
        row = self.row[event]
        ev = WORK["event_arrays"]
        first = self.first[event]
        side = np.where(first, 0, 1)
        track, other = ev["track"][row, side], ev["track"][row, 1 - side]
        keep = (ev["no_mb"][row] & (ev["fold"][row] != fold) & action["B_keep"][other]
                & (ev["depth"][row] > 0).all(axis=1))
        row, side, track, other = row[keep], side[keep], track[keep], other[keep]
        d = ev["depth"][row, side] / action["k"][track] - action["offset"][track]
        other_depth = ev["depth"][row, 1 - side] / action["k"][other] - action["offset"][other]
        residual = d - other_depth
        agree = (abs(residual - offset) <= max(150, 0.25 * abs(offset))) & (abs(residual - offset) < 0.5 * abs(residual))
        return int(len(np.unique(other[agree]))), int(len(residual)), int(agree.sum())


def cell_positions(keys, lookup):
    match = np.searchsorted(lookup, keys).clip(max=len(lookup) - 1)
    assert np.array_equal(keys, lookup[match])
    return match


def screen_track(track):
    w = WORK
    a, b = w["ends"][track:track + 2]
    group = w["cells"].slice(int(a), int(b - a))
    if group.is_empty() or not any(act["B_keep"][track] for act in w["actions"]):
        return [], [], [], []
    path = w["paths"][track]
    points = pd.read_parquet(path, columns=POINT_COLS)
    basic = points.loc[points.point_check_pass_basic]
    if basic.time.notna().all():
        basic = basic.sort_values(["time", "point_index_in_track"], kind="stable")
    else:
        basic = basic.sort_values("point_index_in_track", kind="stable")
    indices = basic.index.to_numpy()
    lon, lat = basic.lon.to_numpy(), basic.lat.to_numpy()
    x, y = compute_bins(lon, lat, cells_per_degree=60)
    keys = encode_cell_key(x, y)
    cell_keys = group["key"].to_numpy()
    if not np.array_equal(np.unique(keys), cell_keys):
        raise ValueError(f"checked points do not reproduce the r3 cell bins for {path}")
    pos = cell_positions(keys, cell_keys)
    depth = basic.depth_m_positive_down.to_numpy()
    link, dist, leg = continuity(basic)
    pairs = list(pdr_pairs(depth, link, dist, leg, keys))
    cx = TrackCrossovers(track, w["sides"], w["side_ends"])
    if pairs:
        candidate = np.zeros(len(basic), dtype=bool)
        for begin, end, _ in pairs:
            candidate[begin:end] = True
        cx.matched = cx.match(points, indices, candidate)
    mb, mb_fold, sigma, raw_median = (group[k].to_numpy() for k in ("mb", "fold", "mb_sigma", "median_depth_m"))
    outputs, point_rows, segments, cross_rows = [], [], [], []
    event_candidates = np.zeros(len(basic), dtype=bool)
    variants = []
    point_idx = basic.point_index_in_track.to_numpy()
    for fold, action in enumerate(w["actions"]):
        if not action["B_keep"][track]:
            continue
        control = np.where(mb_fold != fold, mb, np.nan) if fold != FULL else mb
        k, offset = action["k"][track], action["offset"][track]
        z = depth / k - offset
        res = z - control[pos]
        cell_r = raw_median / k - offset - control
        error_scale = np.sqrt(2 * (75.0 ** 2 + (0.035 * control) ** 2) + sigma ** 2)
        pdr = np.zeros(len(basic), dtype=bool)
        for start, end, raw_jump in pairs:
            jump = raw_jump / k
            r = res[start:end]
            p = pos[start:end]
            support = np.isfinite(r)
            agrees = support & (abs(r - jump) <= np.maximum(150, 0.25 * abs(jump))) & (abs(r - jump) < 0.5 * abs(r))
            n_cells, n_agree = len(np.unique(p[support])), len(np.unique(p[agrees]))
            others, n_events, n_events_agree = cx.pdr_support(start, end, jump, -1 if fold == FULL else fold, action)
            mb_support = n_cells >= 3 and n_agree >= 0.7 * n_cells
            cross_support = n_cells < 3 and others >= 2 and n_events_agree >= 0.7 * n_events
            if mb_support or cross_support:
                pdr[start:end] = True
            segments.append((track, fold, "all", "pdr", point_idx[start], point_idx[end - 1], end - start,
                             dist[end - 1] - dist[start], jump, n_cells, n_agree, others, n_events,
                             n_events_agree, mb_support or cross_support))
        for arm, multiplier in ARMS.items():
            if fold == FULL and arm in {"C_tight", "C_loose"}:
                continue
            grid = abs(cell_r) > multiplier * error_scale
            run = np.zeros(len(basic), dtype=bool)
            if arm != "grid":
                for start, end, n_cells in residual_segments(res, multiplier * error_scale[pos], keys, dist, leg):
                    run[start:end] = True
                    segments.append((track, fold, arm, "residual", point_idx[start], point_idx[end - 1], end - start,
                                     dist[end - 1] - dist[start], np.nan, n_cells, n_cells, 0, 0, 0, True))
            mask = grid[pos].astype(np.uint8)
            if arm != "grid":
                mask |= run.astype(np.uint8) * 2 | pdr.astype(np.uint8) * 4
            removed = mask != 0
            if not removed.any():
                continue
            touched = np.unique(pos[removed])
            # Reaggregate only cells that lost selected soundings.
            survivor = (~removed) & np.isin(pos, touched)
            remaining = aggregate_points(basic.loc[survivor, ["lon", "lat", "depth_m_positive_down"]], std_fill=0)
            medians = np.full(len(cell_keys), np.nan)
            if not remaining.empty:
                remaining_key = encode_cell_key(remaining.lon_bin.to_numpy(), remaining.lat_bin.to_numpy())
                medians[cell_positions(remaining_key, cell_keys)] = remaining.median_depth_m.to_numpy() / k - offset
            event_candidates |= removed
            variants.append((fold, arm, removed))
            point_rows.append(pl.DataFrame({"track": np.repeat(track, removed.sum()).astype(np.int32),
                                            "fold": np.repeat(fold, removed.sum()).astype(np.int8), "arm": [arm] * removed.sum(),
                                            "point_index_in_track": point_idx[removed], "key": keys[removed], "rule_mask": mask[removed]}))
            outputs.append(pl.DataFrame({"track": np.repeat(track, len(touched)).astype(np.int32),
                                         "fold": np.repeat(fold, len(touched)).astype(np.int8), "arm": [arm] * len(touched),
                                         "key": cell_keys[touched], "depth_screened_m": medians[touched]}))
    if event_candidates.any():
        evt, left, right = cx.match(points, indices, event_candidates)
        if len(evt):
            for fold, arm, removed in variants:
                removed_with_missing = np.r_[removed, False]
                hits = np.unique(cx.row[evt[removed_with_missing[left] | removed_with_missing[right]]])
                if len(hits):
                    cross_rows.append(pl.DataFrame({"fold": np.repeat(fold, len(hits)).astype(np.int8),
                                                   "arm": [arm] * len(hits), "event_row": hits}))
    return outputs, point_rows, segments, cross_rows


def good_depth(name):
    return pl.col(name).is_finite() & (pl.col(name) > 0)


def final_cells(cells, published, actions, screened, fold):
    base = cells.select("key", "track", "cell_id", "median_depth_m", "mb", "fold").rename(
        {"median_depth_m": "raw_depth_m", "fold": "block_fold"}
    ).join(actions.select("track", "A_action", "A_offset_m", "B_action", "B_offset_m", "scale_k"),
           on="track", validate="m:1")
    if fold == FULL:
        a = published.filter(pl.col("track_disposition") != "reject").select("track", "key", pl.col("median_depth_m").alias("A"))
        base = base.join(a, on=["track", "key"], how="left", validate="1:1")
    else:
        base = base.with_columns(pl.when(pl.col("A_action") != "reject")
                                 .then(pl.col("raw_depth_m") - pl.col("A_offset_m")).alias("A"))
    base = base.with_columns(
        pl.when(~pl.col("B_action").is_in(["A_reject", "reject_unmatched_scale"]))
        .then(pl.col("raw_depth_m") / pl.col("scale_k") - pl.col("B_offset_m")).alias("B")
    )
    arms = [arm for arm in ARMS if fold != FULL or arm in {"grid", "C"}]
    for arm in arms:
        edits = screened.filter((pl.col("fold") == fold) & (pl.col("arm") == arm)).select("track", "key", "depth_screened_m")
        base = (base.join(edits.with_columns(pl.lit(True).alias("changed")), on=["track", "key"], how="left", validate="1:1")
                .with_columns(pl.when(pl.col("changed")).then(pl.col("depth_screened_m")).otherwise(pl.col("B")).alias(arm))
                .drop("changed", "depth_screened_m"))
    cols = ["A", "B", *arms]
    return base.with_columns(pl.when(good_depth(name)).then(pl.col(name)).alias(name) for name in cols), cols


def crossover_differences(ev, actions, blocked, fold, cols):
    a = ev["fold"] == fold
    a &= ev["no_mb"] & (ev["depth"] > 0).all(axis=1)
    selected = np.flatnonzero(a)
    tr = ev["track"][selected]
    z = ev["depth"][selected]
    a_depth = z - actions["A_offset"][tr]
    a_keep = (actions["A_keep"][tr] & (a_depth > 0)).all(axis=1)
    b_depth = z / actions["k"][tr] - actions["offset"][tr]
    b_keep = (actions["B_keep"][tr] & (b_depth > 0)).all(axis=1)
    dz_a, dz_b = a_depth[:, 0] - a_depth[:, 1], b_depth[:, 0] - b_depth[:, 1]
    output = pl.DataFrame({"event_row": selected, "fold": fold, "A": np.where(a_keep, dz_a, np.nan),
                           "B": np.where(b_keep, dz_b, np.nan)})
    for arm in cols[2:]:
        masked = blocked.filter((pl.col("fold") == fold) & (pl.col("arm") == arm))["event_row"].to_numpy()
        output = output.with_columns(pl.Series(arm, np.where(b_keep & ~np.isin(selected, masked), dz_b, np.nan)))
    return output


def summarize_errors(frame, cols, domain, fold):
    cross = domain == "crossover"
    ref = np.zeros(len(frame)) if cross else frame["mb"].to_numpy()
    values = {name: frame[name].to_numpy() - ref for name in cols}
    gross_limit = 500 if cross else gross(ref)
    common = np.isfinite(values["A"]) & np.isfinite(values["B"]) & np.isfinite(values["C"])
    rows = []
    for arm, dz in values.items():
        present = np.isfinite(dz)
        for cohort, mask in (("retained", present), ("A_B_C_common", present & common)):
            r = dz[mask]
            limit = gross_limit if cross else gross_limit[mask]
            n_big = int((abs(r) > limit).sum())
            rows.append({"domain": domain, "fold": fold, "arm": arm, "cohort": cohort, "n": len(r),
                         "n_gross": n_big, "gross_rate": n_big / len(r) if len(r) else np.nan,
                         "nmad_m": nmad(r), "abs_p95_m": np.quantile(abs(r), .95) if len(r) else np.nan,
                         "median_abs_m": np.median(abs(r)) if len(r) else np.nan})
    return rows


def coverage(base, cols, fold):
    rows = []
    for arm in cols:
        old = pl.col("A").is_not_null()
        now = pl.col(arm).is_not_null()
        empty = pl.col("mb").is_nan()
        n_only, n_only_lost, n_only_gained = (
            base.filter(empty).group_by("key").agg(old.any().alias("old"), now.any().alias("now"))
            .select(pl.col("now").sum(), (pl.col("old") & ~pl.col("now")).sum().alias("lost"),
                    (~pl.col("old") & pl.col("now")).sum().alias("gained")).row(0)
        )
        stats = base.select(now.sum().alias("n_track_cells"), (old & ~now).sum().alias("lost"),
                            (now & ~old).sum().alias("gained"), (empty & old & ~now).sum().alias("lost_track_cells_without_mb"),
                            (old & now & (pl.col("A") != pl.col(arm))).sum().alias("changed_depths")).row(0, named=True)
        rows.append(dict(fold=fold, arm=arm, sb_only_cells=n_only, sb_only_lost=n_only_lost, sb_only_gained=n_only_gained, **stats))
    return rows


SEGMENT_SCHEMA = [("track", pl.Int32), ("fold", pl.Int8), ("arm", pl.String), ("rule", pl.String),
                  ("first_point_index", pl.Int64), ("last_point_index", pl.Int64), ("n_points", pl.Int64),
                  ("length_km", pl.Float64), ("jump_m", pl.Float64), ("n_mb_cells", pl.Int64),
                  ("n_mb_agree", pl.Int64), ("n_crossover_tracks_agree", pl.Int64), ("n_crossovers", pl.Int64),
                  ("n_crossovers_agree", pl.Int64), ("remove", pl.Boolean)]


def collect_screening(workers, n_tracks, out, ids):
    tables = [[], [], [], []]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i, result in enumerate(pool.map(screen_track, range(n_tracks)), 1):
            for table, rows in zip(tables, result):
                table.extend(rows)
            if i % 500 == 0:
                print(f"screened {i}/{n_tracks} tracks", flush=True)
    screened, points, segments, cross = tables
    point_decisions = pl.concat(points) if points else pl.DataFrame(schema={
        "track": pl.Int32, "fold": pl.Int8, "arm": pl.String, "point_index_in_track": pl.Int64,
        "key": pl.Int64, "rule_mask": pl.UInt8,
    })
    point_decisions.join(ids, on="track").drop("track").write_parquet(out / "point_decisions.parquet")
    pl.DataFrame(segments, schema=SEGMENT_SCHEMA, orient="row").join(ids, on="track").drop("track").write_parquet(
        out / "segment_decisions.parquet"
    )
    edits = pl.concat(screened) if screened else pl.DataFrame(schema={
        "track": pl.Int32, "fold": pl.Int8, "arm": pl.String, "key": pl.Int64, "depth_screened_m": pl.Float64,
    })
    blocked = pl.concat(cross).unique() if cross else pl.DataFrame(schema={
        "fold": pl.Int8, "arm": pl.String, "event_row": pl.Int64,
    })
    return edits, blocked


def evaluate(cells, published, action_tables, edits, blocked, events, ids, out):
    report, cover = [], []
    holdout = {"track_cell": [], "geographic_cell": [], "crossover": []}
    frozen = (published.filter((pl.col("track_disposition") != "reject") & good_depth("median_depth_m"))
              .select("track", "key", pl.col("median_depth_m").alias("A_r3_published")))
    for fold, table in enumerate(action_tables):
        base, cols = final_cells(cells, published, pl.from_pandas(table), edits, fold)
        cover.extend(coverage(base, cols, fold))
        if fold == FULL:
            for arm in cols:
                base.filter(pl.col(arm).is_not_null()).select("track", "cell_id", pl.col(arm).alias("median_depth_m")) \
                    .join(ids, on="track").drop("track").write_parquet(out / f"final_{arm}.parquet")
            base.filter(pl.any_horizontal(pl.col(name).is_not_null() for name in cols)).select(
                "track", "cell_id", "raw_depth_m", "mb", "A_action", "B_action", "scale_k", *cols
            ).join(ids, on="track").drop("track").write_parquet(out / "full_cell_decisions.parquet")
            continue
        mb = (base.filter((pl.col("block_fold") == fold) & pl.col("mb").is_finite())
              .select("track", "key", "cell_id", "mb", *cols).with_columns(pl.lit(fold).alias("fold")))
        assert mb["grid"].equals(mb["B"])
        mb = mb.join(frozen, on=["track", "key"], how="left", validate="1:1")
        observed_cols = [*cols, "A_r3_published"]
        geo = mb.group_by("key", "cell_id").agg(pl.col("mb").first(), pl.col("fold").first(),
                                                *(pl.col(arm).median() for arm in observed_cols))
        xover = crossover_differences(events, WORK["actions"][fold], blocked, fold, cols)
        tr = events["track"][xover["event_row"].to_numpy()]
        frozen_actions = WORK["actions"][FULL]
        frozen_depth = events["depth"][xover["event_row"].to_numpy()] - frozen_actions["A_offset"][tr]
        frozen_keep = (frozen_actions["A_keep"][tr] & (frozen_depth > 0)).all(axis=1)
        xover = xover.with_columns(pl.Series("A_r3_published", np.where(
            frozen_keep, frozen_depth[:, 0] - frozen_depth[:, 1], np.nan
        )))
        for domain, frame in (("track_cell", mb), ("geographic_cell", geo), ("crossover", xover)):
            holdout[domain].append(frame)
            report.extend(summarize_errors(frame, observed_cols, domain, fold))
        base.select("track", "cell_id", "A_action", "B_action", "scale_k", *cols).join(ids, on="track").drop("track") \
            .write_parquet(out / f"fold_{fold}_cell_decisions.parquet")
    for domain, batches in holdout.items():
        merged = pl.concat(batches)
        assert not merged.select(["track", "key"] if domain == "track_cell" else
                                 ["key"] if domain == "geographic_cell" else ["event_row"]).is_duplicated().any()
        report.extend(summarize_errors(merged, cols=["A", "B", *ARMS, "A_r3_published"], domain=domain, fold=-1))
        if domain == "track_cell":
            merged = merged.join(ids, on="track").drop("track")
        elif domain == "crossover":
            row = merged["event_row"].to_numpy()
            merged = merged.with_columns(pl.Series("event", WORK["event_arrays"]["source_event"][row]))
        merged.write_parquet(out / f"heldout_{domain}.parquet")
    pl.DataFrame(report).write_csv(out / "evaluation.csv")
    pl.DataFrame(cover).write_csv(out / "coverage.csv")


WORK = {}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--workers", default=6, type=int, choices=range(1, 13), metavar="1-12")
    args = parser.parse_args(argv)
    out = args.output_root.resolve()
    if out.is_relative_to(Path.cwd().resolve()):
        parser.error("--output-root must be outside the repository")
    out.mkdir(parents=True, exist_ok=False)
    pa.set_cpu_count(1)
    pa.set_io_thread_count(2)
    quality = pl.read_parquet(QUALITY).sort("track_id", "source_type").with_row_index("track").cast({"track": pl.Int32})
    ids = quality.select("track", "track_id", "source_type")
    entry = pl.read_parquet(ENTRY, columns=["track_id", "source_type", "output_path"])
    paths = ids.join(entry, on=["track_id", "source_type"], how="left", validate="1:1")["output_path"].to_list()
    headers = (pl.read_parquet(HEADERS).select("track_id", "header_survey_id_mismatch",
                                             pl.col("sound_velocity_assumed_header").cast(pl.Float64, strict=False).alias("velocity"))
               .filter(~pl.col("header_survey_id_mismatch")).group_by("track_id").agg(pl.col("velocity").first()))
    tracks = quality.join(headers, on="track_id", how="left").sort("track").to_pandas()
    tracks["hard_qc_zero_cells"] |= tracks.hard_qc_carried_from_six_region
    raw = load_cells(SB / "file_cells_1min_r3", ids)
    published = (pl.read_parquet(sorted((SB / "file_cells_1min_final_r3").glob("*.parquet")),
                                 columns=CELL_COLS + ["track_disposition"])
                 .join(ids, on=["track_id", "source_type"], how="inner", validate="m:1").with_columns(cell_key()))
    assert len(raw) == tracks.n_cells.sum()
    assert not raw.select("track", "key").is_duplicated().any()
    assert not published.select("track", "key").is_duplicated().any()
    assert len(raw.join(published, on=["track", "key"], how="anti")) == 0
    mb = Multibeam()
    raw = raw.join(mb.controls(raw), on="key", how="left", validate="m:1").sort("track", "key")
    ends = slices(raw, "track", len(tracks))
    events = load_crossovers(ids.join(raw.select("track").unique(), on="track", how="semi"), mb)
    print(f"loaded {len(raw)} file cells and {len(events)} selected-source crossover events", flush=True)
    n_r3_events = len(events)
    tables = fit_actions(raw, tracks, ends, events)
    pl.from_pandas(pd.concat(tables, ignore_index=True)).drop("track").write_parquet(out / "track_actions.parquet")
    events = representative_crossovers(events)
    print(f"{len(events)} representative track-pair/cell crossovers", flush=True)
    actions = [dict(k=t.scale_k.to_numpy(), offset=t.B_offset_m.to_numpy(), A_offset=t.A_offset_m.to_numpy(),
                    A_keep=t.A_action.ne("reject").to_numpy(),
                    B_keep=~t.B_action.isin(["A_reject", "reject_unmatched_scale"]).to_numpy()) for t in tables]
    ev = dict(xy=events.select("crossing_lon", "crossing_lat").to_numpy(),
              depth=events.select("depth_first_m", "depth_second_m").to_numpy(),
              time=np.column_stack([events[name].to_numpy().astype("datetime64[ns]") for name in ("time_first", "time_second")]),
              track=events.select("first", "second").to_numpy(), no_mb=events["no_mb"].to_numpy(),
              fold=events["fold"].to_numpy(), source_event=events["event"].to_numpy())
    nat = np.isnat(ev["time"])
    ev["time"] = np.where(nat, np.nan, ev["time"].astype(np.int64) / 1e9)
    row = pl.Series("event_row", np.arange(len(events)))
    sides = pl.concat([events.select(pl.col(side).alias("track"), pl.lit(side == "first").alias("is_first"))
                       .with_columns(row) for side in ("first", "second")]).sort("track")
    WORK.update(paths=paths, cells=raw, ends=ends, actions=actions, sides=sides,
                side_ends=slices(sides, "track", len(tracks)), event_arrays=ev)
    screened, blocked = collect_screening(args.workers, len(tracks), out, ids)
    evaluate(raw, published, tables, screened, blocked, ev, ids, out)
    params = {"folds": list(FOLDS), "diagnostic_fold": FULL, "block_deg": 1,
              "full_fit_fold": FULL, "scale_candidates_and_reciprocals": SCALE_FACTORS,
              "pdr_steps_m": PDR_STEPS.tolist(), "tvu_a_m": 75, "tvu_b": .035, "tvu_multipliers": ARMS,
              "input_paths": [str(path) for path in (MB, QUALITY, CROSS, ENTRY, HEADERS, SWATH, JAMSTEC)],
              "n_selected_source_crossovers": n_r3_events, "n_representative_crossovers": len(events),
              "n_tracks": len(tracks), "n_raw_track_cells": len(raw)}
    (out / "parameters.json").write_text(json.dumps(params, indent=2) + "\n")
    print(f"completed {out}", flush=True)
    return 0
