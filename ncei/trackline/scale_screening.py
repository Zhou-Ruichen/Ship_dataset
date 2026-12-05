"""Block-balanced singlebeam scale screening against strict multibeam cells."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.dataset as ds

from _common.cells import encode_cell_key

TRACK_KEYS = ["track_id", "source_type"]
SCALE_COLUMNS = ["scale_factor", "scale_action", "scale_reason"]
SCALE_FACTORS = (1.8288, 1500 / 800, 1463 / 800, 0.75, 2.0, 1 / 0.3048,
                 1500 / 1463, 1500 / (800 * 1.8288))
SCALE_REASONS = {
    "A_reject": "additive_disposition_rejected",
    "insufficient_controls": "insufficient_scale_controls",
    "correct_scale": "matched_conversion_and_improved_residuals",
    "reject_unmatched_scale": "unmatched_significant_scale_and_high_gross_fraction",
    "keep_A": "scale_correction_criteria_not_met",
}
NEIGHBORS = ((0, 1), (0, -1), (1, 0), (-1, 0), (1, 1), (1, -1), (-1, 1), (-1, -1))
CELL_COLUMNS = [*TRACK_KEYS, "cell_id", "lon_bin", "lat_bin", "median_depth_m"]


@dataclass(frozen=True)
class ScaleRule:
    min_mb_depth_m: float = 500.0
    max_mb_sigma_m: float = 150.0
    min_controls: int = 20
    min_controls_per_block: int = 3
    min_blocks: int = 6
    sign_interval_tail: float = 0.025
    min_relative_shift: float = 0.01
    near_unity_shift: float = 0.05
    near_unity_tolerance: float = 0.006
    conversion_tolerance: float = 0.025
    block_tolerance_multiplier: float = 2.0
    min_matching_block_fraction: float = 0.8
    max_median_error_ratio: float = 0.8
    min_reject_gross_fraction: float = 0.5
    gross_min_m: float = 500.0
    gross_depth_fraction: float = 0.2
    header_velocity_range_m_s: tuple[float, float] = (1400.0, 1600.0)
    nominal_velocity_m_s: float = 1500.0


SCALE_RULE = ScaleRule()


def spatial_blocks(lon_bin, lat_bin):
    return (lon_bin // 60).astype(np.int64) + 360 * (lat_bin // 60).astype(np.int64)


def gross(depth):
    return np.maximum(SCALE_RULE.gross_min_m, SCALE_RULE.gross_depth_fraction * depth)


@lru_cache(maxsize=None)
def sign_interval_edge(n_blocks: int) -> int:
    """The 0.025 quantile of Binomial(n_blocks, 0.5), scaled at its mode."""
    middle = n_blocks // 2
    k = np.arange(middle, 0, -1)
    lower = np.r_[np.cumprod(k / (n_blocks - k + 1))[::-1], 1.0]
    weights = np.r_[lower, lower[:middle + n_blocks % 2][::-1]]
    return int(np.searchsorted(np.cumsum(weights), SCALE_RULE.sign_interval_tail * weights.sum()))


def scale_decision(group: pd.DataFrame, a_offset: float, velocity: float) -> tuple:
    """Fit SB = k × MB using medians of ratios with one vote per 1° block."""
    rule = SCALE_RULE
    train = group.loc[group.mb.ge(rule.min_mb_depth_m) & np.isfinite(group.mb) & group.mb_sigma.le(rule.max_mb_sigma_m)]
    count = len(train)
    blocks = (train.median_depth_m / train.mb).groupby(train.block).agg(["median", "size"])
    ratios = blocks.loc[blocks["size"].ge(rule.min_controls_per_block), "median"].to_numpy()
    n_blocks = len(ratios)
    if n_blocks < rule.min_blocks or count < rule.min_controls:
        return "keep_A", 1.0, None, n_blocks, count, None
    k = float(np.median(ratios))
    edge = sign_interval_edge(n_blocks)
    lo, hi = np.sort(ratios)[[edge, n_blocks - 1 - edge]]
    significant = lo > 1 + rule.min_relative_shift or hi < 1 - rule.min_relative_shift
    candidates = np.asarray(SCALE_FACTORS)
    minimum, maximum = rule.header_velocity_range_m_s
    if minimum <= velocity <= maximum:
        candidates = np.append(candidates, velocity / rule.nominal_velocity_m_s)
    candidates = np.unique(np.r_[candidates, 1 / candidates])
    candidates = candidates[abs(candidates - 1) >= rule.min_relative_shift]
    # The source fits admit shallow/nonpositive SB errors. Their ratio cannot match a positive conversion.
    match = float(candidates[np.argmin(abs(np.log(k / candidates)))]) if k > 0 else float(candidates[0])
    tolerance = rule.near_unity_tolerance if abs(match - 1) < rule.near_unity_shift else rule.conversion_tolerance
    near = abs(k / match - 1) <= tolerance
    matching_blocks = abs(ratios / match - 1) <= rule.block_tolerance_multiplier * tolerance
    consistent = np.mean(matching_blocks) >= rule.min_matching_block_fraction
    raw, mb = (train[name].to_numpy() for name in ("median_depth_m", "mb"))
    a_err, b_err = abs(raw - a_offset - mb), abs(raw / match - mb)
    frac = float(np.mean(a_err > gross(mb)))
    if (significant and near and consistent and np.median(b_err) <= rule.max_median_error_ratio * np.median(a_err)
            and np.mean(b_err > gross(mb)) <= frac):
        return "correct_scale", match, k, n_blocks, count, frac
    if significant and not near and frac >= rule.min_reject_gross_fraction:
        return "reject_unmatched_scale", 1.0, k, n_blocks, count, frac
    return "keep_A", 1.0, k, n_blocks, count, frac


def read_raw_cells(root: Path, columns: list[str] = CELL_COLUMNS) -> pd.DataFrame:
    return ds.dataset(sorted(root.glob("*.parquet")), format="parquet").to_table(columns=columns).to_pandas()


def read_velocities(path: Path) -> pd.Series:
    columns = ["track_id", "header_survey_id_mismatch", "sound_velocity_assumed_header"]
    headers = pd.read_parquet(path, columns=columns)
    velocity = pd.to_numeric(headers.sound_velocity_assumed_header, errors="coerce")
    usable = headers.loc[headers.header_survey_id_mismatch.eq(False)]
    return velocity.loc[usable.index].groupby(usable.track_id).agg(lambda values: values.iloc[0])


def colocated_controls(sb: pd.DataFrame, mb: pd.DataFrame) -> pd.DataFrame:
    """Add the greater of within-cell sigma and half the adjacent-cell relief."""
    depth = mb.set_index(encode_cell_key(mb.lon_bin, mb.lat_bin)).representative_depth_m
    cells = sb.merge(mb[["cell_id", "representative_depth_m", "mb_file_sigma_m"]], on="cell_id",
                     how="inner", validate="many_to_one").rename(columns={"representative_depth_m": "mb"})
    controls = cells[["cell_id", "lon_bin", "lat_bin", "mb", "mb_file_sigma_m"]].drop_duplicates("cell_id")
    x, y = (controls[name].to_numpy() for name in ("lon_bin", "lat_bin"))
    block = spatial_blocks(x, y)
    relief = np.zeros(len(x))
    for dx, dy in NEIGHBORS:
        xx, yy = (x + dx) % 21600, y + dy
        delta = abs(depth.reindex(encode_cell_key(xx, yy)).to_numpy() - controls.mb.to_numpy())
        relief = np.fmax(relief, np.where(spatial_blocks(xx, yy) == block, delta, np.nan))
    controls = controls.assign(block=block, mb_sigma=np.fmax(controls.mb_file_sigma_m, relief / 2))
    return cells.merge(controls[["cell_id", "block", "mb_sigma"]], on="cell_id", validate="many_to_one")


def fit_scale_actions(controls: pd.DataFrame, additive: pd.DataFrame, velocity: pd.Series) -> pd.DataFrame:
    """Fit the full-data B actions using the additive disposition as arm A."""
    columns = ["scale_action", "scale_factor", "fitted_k", "n_blocks", "n_controls", "A_train_gross"]
    additive = additive.set_index(TRACK_KEYS, verify_integrity=True)
    grouped = controls.groupby(TRACK_KEYS, sort=False)
    rows = []
    for identity, row in zip(additive.index, additive.itertuples()):
        if row.disposition == "reject":
            decision = ("A_reject", 1.0, None, 0, 0, None)
        elif identity not in grouped.indices:
            decision = ("keep_A", 1.0, None, 0, 0, None)
        else:
            offset = row.bias_m if row.disposition == "correct" else 0.0
            decision = scale_decision(grouped.get_group(identity), offset, velocity.get(identity[0], np.nan))
        rows.append(decision)
    out = pd.DataFrame(rows, index=additive.index, columns=columns)
    reasons = out.scale_action.mask(out.scale_action.eq("keep_A") & out.fitted_k.isna(), "insufficient_controls")
    return out.assign(scale_reason=reasons.map(SCALE_REASONS)).reset_index()
