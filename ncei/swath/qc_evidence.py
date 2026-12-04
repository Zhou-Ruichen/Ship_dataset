"""Cross-cruise and independent ship-grid depth residual evidence."""

from __future__ import annotations

import numpy as np
import pandas as pd

from _common.cells import decode_cell_key
from _common.file_disposition import apply_priority_action
from _common.overlap_residuals import leave_one_group_out_residuals, nmad, residuals_to_cell_reference, safe_rmse

from .aggregation import PING_TIME_COLUMNS
from .cross_track import CENTRAL_DEPTH, OUTER_DEPTH

NORMAL_IQR = 1.349
STAT_COLUMNS = (
    "n_overlap", "reference_median_m", "median_m", "mean_m", "std_m", "nmad_m",
    "abs_p95_m", "rmse_m", "slope", "correlation", "tvu_at_reference_median_m",
    "median_cell_variance_m2", "bias_limit_m",
    "n_inconsistent", "inconsistent_fraction",
)


def cross_cruise_residuals(cells: pd.DataFrame, min_other_groups: int, *, file_cells: bool,
                          include_cell_iqr: bool = False, external_cruises: pd.DataFrame | None = None) -> pd.DataFrame:
    """Give each other survey one cell value and omit the entire target survey."""
    group = "survey_group" if "survey_group" in cells else "cruise"
    depths = cells[["cell", group, "depth_m"]]
    if include_cell_iqr:
        depths = depths.assign(sigma_m=cells["iqr_depth_m"].fillna(0) / NORMAL_IQR if "iqr_depth_m" in cells else 0.0)
    reference = depths.groupby(["cell", group], sort=False, as_index=False).median() if file_cells else depths
    if external_cruises is not None:
        reference = pd.concat([reference, external_cruises[reference.columns]], ignore_index=True)
    if group == "survey_group" and reference.duplicated(["cell", group]).any():
        reference = reference.groupby(["cell", group], sort=False, as_index=False).median()
    reference = reference.loc[reference.cell.duplicated(keep=False)]
    overlap = depths.loc[depths.cell.isin(reference.cell)]
    residuals = leave_one_group_out_residuals(
        overlap, "depth_m", group, reference=reference, cell_col="cell",
        min_other_groups=min_other_groups,
    ).rename(columns={"reference_median": "loo_reference_m", "residual": "loo_residual_m"})
    if include_cell_iqr:
        spreads = leave_one_group_out_residuals(
            overlap, "sigma_m", group, reference=reference, cell_col="cell",
            min_other_groups=min_other_groups,
        )
        residuals["loo_reference_sigma_m"] = spreads.reference_median
    return residuals



def file_cross_track_diagnostics(cells: pd.DataFrame, external_cruises: pd.DataFrame | None = None) -> pd.DataFrame:
    """Use each other survey's median of central file-cell depths as one vote."""
    group = "survey_group" if "survey_group" in cells else "cruise"
    keys = ["cell", group]
    reference_columns = [*keys, CENTRAL_DEPTH]
    central = cells.loc[cells[CENTRAL_DEPTH].notna(), reference_columns]
    reference = central.groupby(keys, sort=False, as_index=False).median()
    if external_cruises is not None and CENTRAL_DEPTH in external_cruises:
        depth = external_cruises[CENTRAL_DEPTH]
        outside = external_cruises.loc[np.isfinite(depth) & depth.gt(0), reference_columns]
        reference = pd.concat([reference, outside], ignore_index=True)
    targets = cells.loc[cells[CENTRAL_DEPTH].notna() | cells[OUTER_DEPTH].notna(),
                        ["unit", *keys, CENTRAL_DEPTH, OUTER_DEPTH]]
    queries = targets[reference_columns].drop_duplicates(keys)
    comparison = leave_one_group_out_residuals(queries, CENTRAL_DEPTH, group, reference=reference, cell_col="cell")
    targets = targets.merge(queries[keys].join(comparison.reference_median), on=keys, validate="many_to_one")
    residuals = targets[[OUTER_DEPTH, CENTRAL_DEPTH]].sub(targets.reference_median, axis=0)
    summary = residuals.groupby(targets.unit, sort=False).agg(
        n_outer_cells=(OUTER_DEPTH, "count"), median_outer_residual_m=(OUTER_DEPTH, "median"),
        n_central15_cells=(CENTRAL_DEPTH, "count"), median_central15_residual_m=(CENTRAL_DEPTH, "median"),
    ).reindex(pd.Index(cells.unit.unique(), name="unit"))
    counts = ["n_outer_cells", "n_central15_cells"]
    summary[counts] = summary[counts].fillna(0).astype("int64")
    return summary

def tvu(depth, config: dict):
    return np.hypot(config["a_m"], config["b"] * depth)


def depth_evidence(cells: pd.DataFrame, jamstec: pd.DataFrame, config: dict, min_other_groups: int,
                   *, file_cells: bool, external_cruises: pd.DataFrame | None = None) -> pd.DataFrame:
    use_cell_iqr = config.get("use_cell_iqr", False)
    cap_own_sigma = use_cell_iqr and config.get("cap_own_sigma_at_reference", False)
    loo = cross_cruise_residuals(cells, min_other_groups, file_cells=file_cells, include_cell_iqr=use_cell_iqr,
                                 external_cruises=external_cruises)
    independent = residuals_to_cell_reference(
        cells[["cell", "depth_m"]].reset_index(names="row"), jamstec,
        "depth_m", "jamstec_reference_m", cell_cols="cell", how="inner",
        validate="many_to_one", residual_col="jamstec_residual_m",
    ).set_index("row").drop(columns=["cell", "depth_m"])
    joined = loo.join(independent, how="outer").drop(columns="n_other_rows")
    overlap = cells.loc[joined.index].join(joined)
    overlap["n_other_groups"] = overlap.n_other_groups.fillna(0).astype("int32")
    cell_iqr = overlap.get("iqr_depth_m", pd.Series(0.0, index=overlap.index))
    overlap["own_sigma_m"] = cell_iqr.fillna(0) / NORMAL_IQR if use_cell_iqr else 0.0
    for prefix in ("loo", "jamstec"):
        sigma_col = f"{prefix}_reference_sigma_m"
        depth = overlap[f"{prefix}_reference_m"]
        if sigma_col not in overlap:
            overlap[sigma_col] = pd.Series(0.0, index=overlap.index).where(depth.notna())
        sigma_ref = overlap[sigma_col]
        if cap_own_sigma:
            sigma_ref = sigma_ref.fillna(0)
            sigma_own = np.minimum(overlap.own_sigma_m, sigma_ref)
            variance = (sigma_own ** 2 + sigma_ref ** 2).where(depth.notna())
        else:
            variance = overlap.own_sigma_m ** 2 + sigma_ref ** 2
        overlap[f"{prefix}_cell_variance_m2"] = variance
        depth_tvu = tvu(depth, config)
        overlap[f"{prefix}_limit_m"] = (
            config["spread_difference_multiplier"] * np.sqrt(2 * depth_tvu ** 2 + variance)
            if use_cell_iqr else config["difference_multiplier"] * depth_tvu
        )
        overlap[f"{prefix}_inconsistent"] = overlap[f"{prefix}_residual_m"].abs() > overlap[f"{prefix}_limit_m"]
    return overlap


def summarize_reference(overlap: pd.DataFrame, prefix: str, config: dict) -> pd.DataFrame:
    reference = f"{prefix}_reference_m"
    residual = f"{prefix}_residual_m"
    variance = f"{prefix}_cell_variance_m2"
    comparable = overlap.loc[overlap[residual].notna(), ["unit", "depth_m", reference, residual,
                                                          f"{prefix}_inconsistent", variance]].copy()
    comparable["abs_residual"] = comparable[residual].abs()
    grouped = comparable.groupby("unit", sort=False)
    result = grouped.agg(
        n_overlap=(residual, "size"), reference_median_m=(reference, "median"),
        median_m=(residual, "median"), mean_m=(residual, "mean"), std_m=(residual, "std"),
        nmad_m=(residual, nmad), rmse_m=(residual, safe_rmse),
        n_inconsistent=(f"{prefix}_inconsistent", "sum"),
        median_cell_variance_m2=(variance, "median"),
    )
    result["abs_p95_m"] = grouped.abs_residual.quantile(0.95)
    result["inconsistent_fraction"] = result.n_inconsistent / result.n_overlap
    result["tvu_at_reference_median_m"] = tvu(result.reference_median_m, config)
    result["bias_limit_m"] = (np.hypot(result.tvu_at_reference_median_m, np.sqrt(result.median_cell_variance_m2))
                              if config.get("use_cell_iqr", False) else result.tvu_at_reference_median_m)
    centered = comparable[[reference, "depth_m"]] - grouped[[reference, "depth_m"]].transform("mean")
    moments = pd.DataFrame({
        "unit": comparable.unit,
        "cross": centered[reference] * centered.depth_m,
        "reference_ss": centered[reference] ** 2,
        "observed_ss": centered.depth_m ** 2,
    }).groupby("unit", sort=False).sum()
    result["slope"] = moments.cross / moments.reference_ss.where(moments.reference_ss.gt(0))
    denominator = np.sqrt(moments.reference_ss * moments.observed_ss)
    result["correlation"] = (moments.cross / denominator.where(denominator.gt(0))).clip(-1, 1)
    return result[list(STAT_COLUMNS)].add_prefix(f"{prefix}_")


def spatial_segments(cells: pd.Series) -> np.ndarray:
    """Label eight-connected cells, including neighbors across the antimeridian."""
    if len(cells) == 1:
        return np.ones(1, dtype="int32")
    longitude, latitude = decode_cell_key(cells.to_numpy(dtype=np.int64))
    coordinates = list(zip(longitude.tolist(), latitude.tolist()))
    unsorted = set(coordinates)
    labels = {}
    segment = 0
    for coordinate in coordinates:
        if coordinate not in unsorted:
            continue
        segment += 1
        unsorted.remove(coordinate)
        neighbors = [coordinate]
        while neighbors:
            lon, lat = neighbors.pop()
            labels[lon, lat] = segment
            for dlon, dlat in ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)):
                adjacent = (lon + dlon) % 21_600, lat + dlat
                if adjacent in unsorted:
                    unsorted.remove(adjacent)
                    neighbors.append(adjacent)
    return np.fromiter((labels[coordinate] for coordinate in coordinates), dtype=np.int32, count=len(cells))


def time_segments(cells: pd.DataFrame, flags: pd.Series, max_gap_us: int) -> dict[int, int]:
    """Connect inconsistent ping intervals without crossing intervening cells."""
    start_col, end_col = PING_TIME_COLUMNS
    flagged = flags.reindex(cells.index, fill_value=False)
    ordered = cells.loc[flagged].sort_values([start_col, end_col, "cell"])
    interleaved = np.sort(cells.loc[~flagged, start_col].to_numpy(dtype=np.int64))
    labels = {}
    last_end = None
    segment = 0
    for row, start, end in zip(ordered.index, ordered[start_col], ordered[end_col]):
        interrupted = False
        if last_end is not None and start > last_end:
            next_index = interleaved.searchsorted(last_end, side="right")
            interrupted = next_index < len(interleaved) and interleaved[next_index] < start
        if interrupted or last_end is None or start - last_end > max_gap_us:
            segment += 1
            last_end = end
        else:
            last_end = max(last_end, end)
        labels[row] = segment
    return labels


def identify_segments(cells: pd.DataFrame, overlap: pd.DataFrame, config: dict,
                      *, file_cells: bool) -> tuple[pd.DataFrame, pd.DataFrame]:
    bad = overlap.loc[overlap.loo_inconsistent]
    columns = ["unit", "segment", "segment_basis", "n_cells", "lon_bin_min", "lon_bin_max", "lat_bin_min", "lat_bin_max",
               *PING_TIME_COLUMNS]
    if bad.empty:
        overlap["segment"] = pd.Series(0, index=overlap.index, dtype="int32")
        return overlap, pd.DataFrame(columns=columns)
    coordinates = bad[["unit", "cell"]].copy()
    coordinates["lon_bin"], coordinates["lat_bin"] = decode_cell_key(coordinates.cell.to_numpy(dtype=np.int64))
    segment_labels = []
    file_groups = None
    if file_cells and set(PING_TIME_COLUMNS) <= set(cells):
        file_groups = cells.loc[cells.unit.isin(bad.unit.unique())].groupby("unit", sort=False)
    for unit, group in coordinates.groupby("unit", sort=False):
        times = None if file_groups is None else file_groups.get_group(unit)[["cell", *PING_TIME_COLUMNS]]
        if times is not None and times[PING_TIME_COLUMNS].notna().all(axis=None):
            max_gap = round(config["max_ping_gap_seconds"] * 1_000_000)
            assignments = time_segments(times, pd.Series(True, index=group.index), max_gap)
            labels = pd.Series(assignments, dtype="int32").reindex(group.index)
            times = times.loc[group.index, PING_TIME_COLUMNS]
            basis = "cell_ping_time"
        else:
            labels = spatial_segments(group.cell)
            times = pd.DataFrame({column: pd.NA for column in PING_TIME_COLUMNS}, index=group.index)
            basis = "spatial_8_neighbor"
        segment_labels.append(times.assign(segment=labels, segment_basis=basis))
    coordinates = coordinates.join(pd.concat(segment_labels))
    overlap["segment"] = coordinates.segment.reindex(overlap.index, fill_value=0).astype("int32")
    segments = coordinates.groupby(["unit", "segment", "segment_basis"], sort=False, as_index=False).agg(
        n_cells=("cell", "size"), lon_bin_min=("lon_bin", "min"), lon_bin_max=("lon_bin", "max"),
        lat_bin_min=("lat_bin", "min"), lat_bin_max=("lat_bin", "max"),
        ping_time_start_us=("ping_time_start_us", "min"), ping_time_end_us=("ping_time_end_us", "max"),
    )
    segments[PING_TIME_COLUMNS] = segments[PING_TIME_COLUMNS].astype("Int64")
    return overlap, segments


def summarize_units(cells: pd.DataFrame, overlap: pd.DataFrame, segments: pd.DataFrame, config: dict) -> pd.DataFrame:
    result = cells.groupby("unit", sort=False).size().to_frame("n_cells")
    for prefix in ("loo", "jamstec"):
        result = result.join(summarize_reference(overlap, prefix, config))
    result["max_inconsistent_segment_cells"] = segments.groupby("unit").n_cells.max().astype("int64")
    counts = ["loo_n_overlap", "jamstec_n_overlap", "loo_n_inconsistent", "jamstec_n_inconsistent",
              "max_inconsistent_segment_cells"]
    result[counts] = result[counts].fillna(0).astype("int64")
    result["opposite_median_sign"] = result.loo_median_m.mul(result.jamstec_median_m).lt(0)
    return result


def evaluate_rules(evidence: pd.DataFrame, config: dict) -> pd.DataFrame:
    """Evaluate both policies on the same evidence and retain each predicate."""
    result = evidence.copy()
    tvu_cfg, jam_cfg = config["tvu"], config["jamstec"]
    median = result.loo_median_m.abs()
    sufficient = result.loo_n_overlap.ge(tvu_cfg["min_overlap"])
    fraction = result.loo_inconsistent_fraction
    result["tvu_sufficient_overlap"] = sufficient
    result["tvu_exclude_fraction_met"] = fraction.ge(tvu_cfg["exclude_fraction"])
    result["tvu_systematic_bias"] = sufficient & median.gt(result.loo_bias_limit_m)
    result["tvu_segment_review"] = (
        fraction.ge(tvu_cfg["review_fraction"]) & fraction.lt(tvu_cfg["exclude_fraction"])
        & result.max_inconsistent_segment_cells.ge(tvu_cfg["min_segment_cells"])
    )
    result["tvu_jamstec_only_review"] = (
        ~sufficient & result.jamstec_n_overlap.ge(tvu_cfg["min_overlap"])
        & result.jamstec_median_m.abs().gt(result.jamstec_bias_limit_m)
    )
    result["jamstec_sufficient_overlap"] = result.loo_n_overlap.ge(jam_cfg["min_overlap"])
    result["jamstec_exclude_median_met"] = median.ge(jam_cfg["exclude_abs_median_m"])
    result["jamstec_review_median_met"] = (
        median.ge(jam_cfg["review_abs_median_m"]) & median.lt(jam_cfg["exclude_abs_median_m"])
    )
    result["jamstec_high_variance_met"] = (
        median.lt(jam_cfg["review_abs_median_m"]) & result.loo_rmse_m.ge(jam_cfg["high_variance_rmse_m"])
    )
    rules = {
        "tvu": [
            (result.tvu_jamstec_only_review, "review", "systematic_bias_jamstec_evidence_only"),
            (result.tvu_segment_review, "review", "inconsistent_cells_clustered"),
            (result.tvu_systematic_bias, "review", "systematic_bias_other_cruises"),
            (sufficient & result.tvu_exclude_fraction_met, "exclude", "inconsistent_fraction"),
        ],
        "jamstec": [
            (result.jamstec_high_variance_met, "high_variance_review", "high_rmse_small_median"),
            (result.jamstec_sufficient_overlap & result.jamstec_review_median_met, "review", "median_review_interval"),
            (result.jamstec_sufficient_overlap & result.jamstec_exclude_median_met, "exclude", "large_median"),
        ],
    }
    for name, policy in rules.items():
        action_col, reason_col = f"{name}_action", f"{name}_reason"
        result[action_col] = "keep"
        result[reason_col] = np.where(result.loo_n_overlap.eq(0), "no_eligible_other_cruise_overlap",
                                      "no_matching_rule")
        result["_priority"] = 0
        for priority, (eligible, action, reason) in enumerate(policy, 1):
            apply_priority_action(result, eligible, priority_col="_priority", priority=priority,
                                  assignments={action_col: action, reason_col: reason})
    return result.drop(columns="_priority")
