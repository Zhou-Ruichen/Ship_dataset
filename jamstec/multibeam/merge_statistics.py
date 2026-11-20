"""Construct the JAMSTEC merged-cell schema for 04b and 06c."""

import numpy as np
import pandas as pd

from _common.cell_merge import merge_cells


def merge_file_cells(file_cells: pd.DataFrame, cell_size: str) -> pd.DataFrame:
    if file_cells.empty:
        return pd.DataFrame()

    file_cells["_weighted_depth"] = file_cells["mean_depth_m_positive_down"].values * file_cells["n_points"].values
    file_cells["_is_3col"] = file_cells["data_layout"].eq("lon_lat_depth_3col").astype(np.int32)
    file_cells["_is_6col"] = file_cells["data_layout"].eq("lon_lat_depth_time_sonar_6col").astype(np.int32)
    result = merge_cells(
        file_cells,
        value_col="median_depth_m_positive_down",
        id_cols={"n_files": "file_id", "n_cruises_guess": "cruise_id_guess", "n_subzips": "subzip_id"},
        extra_aggs={
            "lon_bin": ("lon_bin", "first"),
            "lat_bin": ("lat_bin", "first"),
            "lon_center": ("lon_center", "first"),
            "lat_center": ("lat_center", "first"),
            "n_points_total": ("n_points", "sum"),
            "_sum_weighted_depth": ("_weighted_depth", "sum"),
            "_min_depth_file_cell": ("min_depth_m", "min"),
            "_max_depth_file_cell": ("max_depth_m", "max"),
            "n_3col_file_cells": ("_is_3col", "sum"),
            "n_6col_file_cells": ("_is_6col", "sum"),
        },
        dominant_weight="n_points",
        dominant_cols={
            "dominant_file_id": "file_id", "dominant_cruise_id_guess": "cruise_id_guess",
            "dominant_track_kind": "track_kind", "dominant_data_layout": "data_layout",
        },
    )
    result["n_3col_file_cells"] = result["n_3col_file_cells"].astype(np.int32)
    result["n_6col_file_cells"] = result["n_6col_file_cells"].astype(np.int32)

    # Derived columns
    result["cell_size"] = cell_size
    result["median_depth_file_balanced"] = result["median"]
    result["median_elev_file_balanced"] = -result["median_depth_file_balanced"]
    result["mean_depth_file_balanced"] = result["mean"]
    result["mean_elev_file_balanced"] = -result["mean_depth_file_balanced"]

    # Weighted mean depth (point-weighted)
    result["weighted_mean_depth_point_weighted"] = (
        result["_sum_weighted_depth"] / result["n_points_total"]
    )
    result["weighted_mean_elev_point_weighted"] = -result["weighted_mean_depth_point_weighted"]

    # Between-file-cell variability
    result["std_depth_between_file_cells"] = result["std"].fillna(0.0)
    result["q25_depth_between_file_cells"] = result["q25"]
    result["q75_depth_between_file_cells"] = result["q75"]
    result["iqr_depth_between_file_cells"] = result["q75"] - result["q25"]

    # Min/max/range across file-cells
    result["min_depth_file_cell"] = result["_min_depth_file_cell"]
    result["max_depth_file_cell"] = result["_max_depth_file_cell"]
    result["range_depth_file_cell"] = result["_max_depth_file_cell"] - result["_min_depth_file_cell"]

    result["source_dataset"] = "NCEI_multibeam"

    # Select and reorder output columns
    output_cols = [
        "cell_id", "cell_size", "lon_bin", "lat_bin", "lon_center", "lat_center",
        "median_depth_file_balanced", "median_elev_file_balanced",
        "mean_depth_file_balanced", "mean_elev_file_balanced",
        "weighted_mean_depth_point_weighted", "weighted_mean_elev_point_weighted",
        "std_depth_between_file_cells",
        "q25_depth_between_file_cells", "q75_depth_between_file_cells",
        "iqr_depth_between_file_cells",
        "min_depth_file_cell", "max_depth_file_cell", "range_depth_file_cell",
        "n_points_total", "n_file_cells", "n_files", "n_cruises_guess", "n_subzips",
        "n_3col_file_cells", "n_6col_file_cells",
        "dominant_file_id", "dominant_cruise_id_guess",
        "dominant_track_kind", "dominant_data_layout",
        "source_dataset",
    ]
    result = result[output_cols]

    return result
