"""Geographic cell indexing and point statistics for ship bathymetry."""

from __future__ import annotations

import numpy as np
import pandas as pd

CELL_SIZE_DEG = 1.0 / 60.0
_LON_BIN_SPAN = 21_601


def compute_bins(lon, lat, cell_deg=CELL_SIZE_DEG, *, cells_per_degree=None, dtype=np.int64):
    """Return longitude and latitude bins; preserve the chosen rounding arithmetic."""
    if cells_per_degree is not None:
        lon_bin = (lon + 180.0) * cells_per_degree
        lat_bin = (lat + 90.0) * cells_per_degree
    else:
        lon_bin = (lon + 180.0) / cell_deg
        lat_bin = (lat + 90.0) / cell_deg
    n_lon = round(360.0 * cells_per_degree) if cells_per_degree is not None else round(360.0 / cell_deg)
    n_lat = round(180.0 * cells_per_degree) if cells_per_degree is not None else round(180.0 / cell_deg)
    lon_bin = np.where(lon == 180.0, 0, np.where(lon < 180.0, np.minimum(lon_bin, n_lon - 1), lon_bin))
    lat_bin = np.where(lat <= 90.0, np.minimum(lat_bin, n_lat - 1), lat_bin)
    return np.floor(lon_bin).astype(dtype), np.floor(lat_bin).astype(dtype)


def encode_cell_key(lon_bin, lat_bin, *, lon_span=_LON_BIN_SPAN):
    return lat_bin.astype(np.int64) * lon_span + lon_bin.astype(np.int64)


def decode_cell_key(key, *, lon_span=_LON_BIN_SPAN):
    return key % lon_span, key // lon_span


def cell_id_from_bins(
    lat_bin: np.ndarray | pd.Series,
    lon_bin: np.ndarray | pd.Series,
    cell_size: str = "1min",
) -> np.ndarray | pd.Series:
    if isinstance(lat_bin, pd.Series):
        return cell_size + "_" + lat_bin.astype(str) + "_" + lon_bin.astype(str)
    return np.char.add(np.char.add(f"{cell_size}_", lat_bin.astype(str)), np.char.add("_", lon_bin.astype(str)))


def cell_centers(lon_bin, lat_bin, cell_deg=CELL_SIZE_DEG, *, cells_per_degree=None):
    if cells_per_degree is not None:
        return (-180.0 + (lon_bin + 0.5) / cells_per_degree,
                -90.0 + (lat_bin + 0.5) / cells_per_degree)
    return -180.0 + (lon_bin + 0.5) * cell_deg, -90.0 + (lat_bin + 0.5) * cell_deg


def compute_lat_band(lat_center: pd.Series, *, nullable: bool = False) -> pd.Series:
    """Return the 10-degree latitude band lower edge, capped at the poles."""
    latitude = pd.to_numeric(lat_center, errors="coerce") if nullable else lat_center
    band = np.floor(latitude.astype(float) / 10.0) * 10.0
    return band.clip(-90, 80).astype("Int64" if nullable else "int64")


def aggregate_points(
    points: pd.DataFrame,
    *,
    cell_deg: float = CELL_SIZE_DEG,
    cell_size: str = "1min",
    multiply_bins: bool = True,
    bin_dtype: type = np.int64,
    median_col: str = "median_depth_m",
    mean_col: str = "mean_depth_m",
    count_col: str = "n_points_pass",
    std_fill: float | None = None,
    duplicate_cols: tuple[str, str, str] | None = ("lon", "lat", "depth_m_positive_down"),
    keep_quantiles: bool = False,
    extra_aggs: dict | None = None,
) -> pd.DataFrame:
    """Aggregate already selected soundings, preserving the requested depth schema.

    Pass ``multiply_bins=False`` to divide by ``cell_deg`` instead of
    multiplying by its reciprocal. ``duplicate_cols`` identifies exact point
    triples.
    """
    dedup_triples = duplicate_cols is not None
    geometry = ["cell_id", "lon_bin", "lat_bin", "lon_center", "lat_center"]
    duplicates = ["n_unique_triples", "duplicate_ratio"] if dedup_triples else []
    depth_stats = [median_col, mean_col, "std_depth_m", "min_depth_m", "max_depth_m"]
    quantiles = ["q25_depth_m", "q75_depth_m"]
    spread = quantiles if keep_quantiles else ["range_depth_m"]
    extra_aggs = extra_aggs or {}
    depth_medians = ["median_depth_m_all_points", "median_depth_m_unique_triples"] if dedup_triples else []
    columns = [*geometry, count_col, *duplicates, *depth_stats, *spread, *extra_aggs, "iqr_depth_m",
               *depth_medians]
    if points.empty:
        return pd.DataFrame(columns=columns)

    cells_per_degree = 1.0 / cell_deg if multiply_bins else None
    coordinate_dtype = np.float64 if multiply_bins else None
    lon = points["lon"].to_numpy(dtype=coordinate_dtype)
    lat = points["lat"].to_numpy(dtype=coordinate_dtype)
    depth = points["depth_m_positive_down"].to_numpy(dtype=coordinate_dtype)
    lon_bin, lat_bin = compute_bins(lon, lat, cell_deg, cells_per_degree=cells_per_degree, dtype=bin_dtype)
    lon_span = int(360.0 / cell_deg if cells_per_degree is None else 360.0 * cells_per_degree) + 1
    key = encode_cell_key(lon_bin, lat_bin, lon_span=lon_span)
    values = pd.DataFrame({"cell_key": key, "depth_m_positive_down": depth})
    for column, _ in extra_aggs.values():
        values[column] = points[column].to_numpy()

    depth_column = "depth_m_positive_down"
    grouped = values.groupby("cell_key", sort=False)
    std = (lambda values: values.std(ddof=1) if len(values) > 1 else float("nan")) if std_fill is None else "std"
    aggregations = {
        count_col: (depth_column, "size"),
        median_col: (depth_column, "median"),
        mean_col: (depth_column, "mean"),
        "std_depth_m": (depth_column, std),
        "min_depth_m": (depth_column, "min"),
        "max_depth_m": (depth_column, "max"),
        **extra_aggs,
    }
    if keep_quantiles:
        aggregations.update({
            "q25_depth_m": (depth_column, lambda values: values.quantile(0.25)),
            "q75_depth_m": (depth_column, lambda values: values.quantile(0.75)),
        })
    stats = grouped.agg(**aggregations)
    if not keep_quantiles:
        result = grouped[depth_column].quantile([0.25, 0.75]).unstack(level=-1)
        stats[quantiles] = result
        stats["range_depth_m"] = stats["max_depth_m"] - stats["min_depth_m"]
    stats["iqr_depth_m"] = stats["q75_depth_m"] - stats["q25_depth_m"]
    if std_fill is not None:
        stats["std_depth_m"] = stats["std_depth_m"].fillna(std_fill)

    if duplicate_cols is not None:
        columns_by_name = {"lon": lon, "lat": lat, depth_column: depth}
        triples = pd.DataFrame({
            "cell_key": key,
            **{column: columns_by_name[column] if column in columns_by_name else points[column].to_numpy()
               for column in dict.fromkeys((*duplicate_cols, depth_column))},
        })
        unique = triples.drop_duplicates(subset=["cell_key", *duplicate_cols]).groupby("cell_key", sort=False)[depth_column]
        stats["n_unique_triples"] = unique.size()
        stats["duplicate_ratio"] = 1.0 - stats["n_unique_triples"] / stats[count_col]
        stats["median_depth_m_all_points"] = stats[median_col]
        stats["median_depth_m_unique_triples"] = unique.median()

    lon_bin, lat_bin = decode_cell_key(stats.index.to_numpy(), lon_span=lon_span)
    stats["lon_bin"], stats["lat_bin"] = lon_bin.astype(bin_dtype), lat_bin.astype(bin_dtype)
    stats["lon_center"], stats["lat_center"] = cell_centers(
        lon_bin, lat_bin, cell_deg, cells_per_degree=cells_per_degree,
    )
    stats["cell_id"] = cell_id_from_bins(stats["lat_bin"], stats["lon_bin"], cell_size)
    return stats[columns].sort_values("cell_id").reset_index(drop=True)


def attach_constant_cols(cell_df: pd.DataFrame, *, columns: list[str], **constants) -> pd.DataFrame:
    """Append constant metadata and select the product's ordered schema."""
    for column in columns:
        if column not in cell_df and column not in constants:
            raise ValueError(f"missing required output column: {column}")
    return cell_df.assign(**constants)[columns]
