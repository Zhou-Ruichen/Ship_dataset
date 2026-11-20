"""Depth residuals and robust statistics for collocated ship observations."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd


def residuals_to_cell_reference(
    file_cells: pd.DataFrame,
    cells: pd.DataFrame,
    value_col: str,
    ref_col: str,
    *,
    cell_cols: str | Sequence[str] = "cell_id",
    how: str = "left",
    validate: str | None = None,
    residual_col: str = "residual",
) -> pd.DataFrame:
    """Attach reference values and subtract their depths from file-cell depths."""
    merged = file_cells.merge(cells, on=cell_cols, how=how, validate=validate)
    merged[residual_col] = merged[value_col] - merged[ref_col]
    return merged


def _included_rank(
    target_rank: np.ndarray,
    excluded_ranks: np.ndarray,
    group_start: np.ndarray,
    group_size: np.ndarray,
) -> np.ndarray:
    """Find ranks in the full cell after restoring the omitted group's rows."""
    if not len(excluded_ranks):
        return target_rank
    lower = np.zeros(len(target_rank), dtype=np.int64)
    upper = group_size.copy()
    while True:
        active = lower < upper
        if not active.any():
            return target_rank + lower
        middle = (lower[active] + upper[active]) // 2
        rank = excluded_ranks[group_start[active] + middle]
        go_right = rank <= target_rank[active]
        lower[active] = np.where(go_right, middle + 1, lower[active])
        upper[active] = np.where(go_right, upper[active], middle)


def leave_one_group_out_residuals(
    file_cells: pd.DataFrame,
    value_col: str,
    group_col: str,
    *,
    reference: pd.DataFrame | None = None,
    cell_col: str = "cell_id",
    min_other_groups: int = 0,
) -> pd.DataFrame:
    """Match each row to the median of file-cell depths outside its own group.

    Set ``group_col`` to the cruise or file identifier. Each contributing file
    cell has one vote. Set ``min_other_groups`` to require distinct support.
    ``reference`` may include more rows than the candidates. The result has the
    candidate index and columns reference_median, residual, n_other_rows and
    n_other_groups. Missing group identifiers never match, as in the original
    inequality-based selection.
    """
    reference = file_cells if reference is None else reference
    keys = [cell_col, group_col]
    depths = reference[[*keys, value_col]].sort_values([cell_col, value_col], kind="stable").reset_index(drop=True)
    depths["_rank"] = depths.groupby(cell_col, sort=False).cumcount()
    depths["_offset"] = np.arange(len(depths)) - depths["_rank"]
    depths["_missing"] = depths[value_col].isna()
    cells = depths.groupby(cell_col, sort=False).agg(
        _offset=("_offset", "first"),
        _size=(value_col, "size"),
        _groups=(group_col, "nunique"),
        _missing_count=("_missing", "sum"),
    )

    grouped_depths = depths.loc[depths[group_col].notna()].sort_values(keys, kind="stable").reset_index(drop=True)
    groups = grouped_depths.groupby(keys, sort=False)
    compressed_ranks = (grouped_depths["_rank"] - groups.cumcount()).to_numpy(dtype=np.int64)
    grouped_depths["_position"] = np.arange(len(grouped_depths))
    omitted = groups.agg(
        _start=("_position", "first"),
        _omit=(value_col, "size"),
        _omit_missing=("_missing", "sum"),
    )

    candidates = file_cells[keys].join(cells, on=cell_col).join(omitted, on=keys)
    absent = candidates["_omit"].isna().to_numpy()
    n_other_rows = (candidates["_size"].fillna(0) - candidates["_omit"].fillna(0)).to_numpy(dtype=np.int64)
    n_other_groups = candidates["_groups"].fillna(0).to_numpy(dtype=np.int64) - (~absent)
    no_missing = candidates["_missing_count"].fillna(0).eq(candidates["_omit_missing"].fillna(0)).to_numpy()
    valid = (n_other_rows > 0) & (n_other_groups >= min_other_groups) & no_missing
    reference_median = np.full(len(candidates), np.nan)
    if valid.any():
        query = candidates.iloc[valid]
        rank = n_other_rows[valid]
        start = query["_start"].fillna(0).to_numpy(dtype=np.int64)
        size = query["_omit"].fillna(0).to_numpy(dtype=np.int64)
        offset = query["_offset"].to_numpy(dtype=np.int64)
        lower = _included_rank((rank - 1) // 2, compressed_ranks, start, size) + offset
        upper = _included_rank(rank // 2, compressed_ranks, start, size) + offset
        values = depths[value_col].to_numpy()
        reference_median[valid] = np.stack((values[lower], values[upper]), axis=1).mean(axis=1)
    return pd.DataFrame({
        "reference_median": reference_median,
        "residual": file_cells[value_col].to_numpy() - reference_median,
        "n_other_rows": n_other_rows,
        "n_other_groups": n_other_groups,
    }, index=file_cells.index)


def safe_quantile(values: pd.Series, q: float) -> float:
    values = pd.to_numeric(values, errors="coerce").dropna()
    return float(values.quantile(q)) if len(values) else float("nan")


def safe_rmse(values: pd.Series, *, pandas_reduction: bool = False) -> float:
    if pandas_reduction:
        return float(np.sqrt((values ** 2).mean()))
    array = pd.to_numeric(values, errors="coerce").dropna().to_numpy(dtype=np.float64)
    return float(np.sqrt(np.mean(array * array))) if len(array) else float("nan")


def mad_raw(values: pd.Series) -> float:
    """Median absolute deviation without the 1.4826 NMAD scale."""
    return float((values - values.median()).abs().median())


def residual_stats(values: pd.Series) -> dict[str, float]:
    """Summarize finite-support residuals using unscaled MAD."""
    values = values.dropna()
    if values.empty:
        return {name: np.nan for name in ("median", "mad", "rmse", "p05", "p95")}
    return {
        "median": values.median(),
        "mad": mad_raw(values),
        "rmse": safe_rmse(values, pandas_reduction=True),
        "p05": values.quantile(0.05),
        "p95": values.quantile(0.95),
    }


def nmad(values: pd.Series | np.ndarray) -> float:
    """Compute NMAD, retaining NumPy's propagation of missing values."""
    array = np.asarray(values, dtype=float)
    if len(array) == 0:
        return float("nan")
    center = np.median(array)
    return float(1.4826 * np.median(np.abs(array - center)))
