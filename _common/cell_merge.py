"""Aggregate equally weighted file-cell medians and coverage per grid cell."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

import pandas as pd


def merge_cells(
    file_cells: pd.DataFrame,
    *,
    value_col: str,
    id_cols: Mapping[str, str],
    row_count: str = "n_file_cells",
    group_cols: Sequence[str] = ("cell_id",),
    extra_aggs: Mapping[str, tuple[str, str | Callable]] | None = None,
    dominant_weight: str | None = None,
    dominant_cols: Mapping[str, str] | None = None,
    std: str | Callable = "std",
    sort: bool = True,
) -> pd.DataFrame:
    """Summarize file-cell medians with one vote per input row."""
    grouped = file_cells.groupby(list(group_cols), sort=sort)
    result = grouped.agg(
        **{row_count: (value_col, "size")},
        **{output: (source, "nunique") for output, source in id_cols.items()},
        median=(value_col, "median"),
        mean=(value_col, "mean"),
        std=(value_col, std),
        **(extra_aggs or {}),
    )
    values = grouped[value_col]
    quantiles = values.quantile([0.25, 0.75]).unstack(level=-1)
    result["q25"] = quantiles[0.25]
    result["q75"] = quantiles[0.75]
    result = result.reset_index()

    if dominant_weight is not None:
        selected = file_cells.loc[grouped[dominant_weight].idxmax(), [*group_cols, *dominant_cols.values()]]
        selected = selected.rename(columns={source: output for output, source in dominant_cols.items()})
        result = result.merge(selected, on=list(group_cols), how="left")
    return result
