"""Geometry of decoded soundings and their cross-track cell statistics."""

from __future__ import annotations

import numpy as np
import pandas as pd

ACROSSTRACK = "acrosstrack_m"
ANGLE = "geometric_acrosstrack_angle_deg"
FRACTION = "cross_track_fraction"
CENTRAL = "central15"
SHARD_COLUMNS = [FRACTION, CENTRAL]
CENTRAL_DEPTH = "median_depth_central15_m"
OUTER_DEPTH = "median_depth_abs_u_gt0p75_m"
DEPTH_COLUMNS = [OUTER_DEPTH, CENTRAL_DEPTH]


def fraction(acrosstrack: pd.Series, depth: pd.Series, ping: pd.Series) -> np.ndarray:
    """Normalize each side of a ping using its finite-depth U3 slots."""
    x = acrosstrack.where(np.isfinite(acrosstrack) & np.isfinite(depth))
    port = (-x.clip(upper=0)).groupby(ping, sort=False).transform("max").to_numpy()
    starboard = x.clip(lower=0).groupby(ping, sort=False).transform("max").to_numpy()
    values = x.to_numpy()
    scale = np.where(values < 0, port, starboard)
    result = np.where(values == 0, 0.0, np.nan)
    return np.divide(values, scale, out=result, where=scale > 0)


def cell_statistics(points: pd.DataFrame, keys: np.ndarray, cells: np.ndarray) -> dict:
    """Summarize the selected sounding population of each cell."""
    abs_u = points[FRACTION].abs()
    outer = abs_u.gt(0.75).to_numpy()
    central = points[CENTRAL].to_numpy(dtype=bool)
    depth = points.depth_m_positive_down
    outer_depth = depth[outer].groupby(keys[outer], sort=False).agg(["size", "median"])
    central_depth = depth[central].groupby(keys[central], sort=False).agg(["size", "median"])
    return {
        "min_abs_cross_track_fraction": abs_u.groupby(keys, sort=False).min().reindex(cells).to_numpy(),
        "n_points_abs_u_gt0p75": outer_depth["size"].reindex(cells, fill_value=0).to_numpy(),
        "n_points_central15": central_depth["size"].reindex(cells, fill_value=0).to_numpy(),
        CENTRAL_DEPTH: central_depth["median"].reindex(cells).to_numpy(),
        OUTER_DEPTH: outer_depth["median"].reindex(cells).to_numpy(),
    }
