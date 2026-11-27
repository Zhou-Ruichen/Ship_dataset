import unittest

import numpy as np
import pandas as pd

from _common.cells import (
    aggregate_points,
    cell_id_from_bins,
    compute_bins,
    compute_lat_band,
    decode_cell_key,
    encode_cell_key,
)


class CellAggregationTest(unittest.TestCase):
    def setUp(self):
        self.points = pd.DataFrame({
            "lon": [0.001, 0.001, 0.001, 0.021],
            "lat": [0.001] * 4,
            "depth_m_positive_down": [100.0, 100.0, 400.0, 500.0],
            "elev_m": [-100.0, -100.0, -400.0, -500.0],
            "date_raw": [1, None, 1, None],
        })

    def test_trackline_schema_and_exact_duplicate_triples(self):
        result = aggregate_points(self.points)
        self.assertEqual(result.cell_id.tolist(), ["1min_5400_10800", "1min_5400_10801"])
        self.assertEqual(result.lon_bin.dtype, np.int64)
        self.assertEqual(result.n_points_pass.tolist(), [3, 1])
        self.assertEqual(result.n_unique_triples.tolist(), [2, 1])
        self.assertEqual(result.median_depth_m.tolist(), [100.0, 500.0])
        self.assertEqual(result.median_depth_m_unique_triples.tolist(), [250.0, 500.0])
        self.assertTrue(np.isnan(result.std_depth_m.iloc[1]))

    def test_jamstec_schema_and_additional_aggregations(self):
        result = aggregate_points(
            self.points, multiply_bins=False, bin_dtype=np.int32,
            median_col="median_depth_m_positive_down", mean_col="mean_depth_m_positive_down",
            count_col="n_points", std_fill=0.0, duplicate_cols=None, keep_quantiles=True,
            extra_aggs={"mean_elev_m": ("elev_m", "mean"), "n_date_nonnull": ("date_raw", "count")},
        )
        self.assertEqual(result.lon_bin.dtype, np.int32)
        self.assertEqual(result.median_depth_m_positive_down.tolist(), [100.0, 500.0])
        self.assertEqual(result.n_points.tolist(), [3, 1])
        self.assertEqual(result.n_date_nonnull.tolist(), [2, 0])
        self.assertEqual(result.mean_elev_m.tolist(), [-200.0, -500.0])
        self.assertEqual(result.q75_depth_m.tolist(), [250.0, 500.0])
        self.assertEqual(result.std_depth_m.iloc[1], 0.0)
        self.assertNotIn("n_unique_triples", result)

    def test_pole_and_antimeridian_bins(self):
        for cells_per_degree in (None, 60):
            lon_bin, lat_bin = compute_bins(
                np.array([-180.0, 180.0, np.nextafter(180.0, 0)]),
                np.array([-90.0, 90.0, np.nextafter(90.0, 0)]),
                cells_per_degree=cells_per_degree,
            )
            decoded = decode_cell_key(encode_cell_key(lon_bin, lat_bin))
            np.testing.assert_array_equal(decoded, ([0, 0, 21599], [0, 10799, 10799]))
            np.testing.assert_array_equal(
                cell_id_from_bins(lat_bin, lon_bin), ["1min_0_0", "1min_10799_0", "1min_10799_21599"],
            )

    def test_latitude_band_dtype_and_polar_cap(self):
        latitude = pd.Series([-90.0, -1.0, 90.0])
        regular = compute_lat_band(latitude)
        nullable = compute_lat_band(latitude, nullable=True)
        self.assertEqual(regular.tolist(), [-90, -10, 80])
        self.assertEqual(regular.dtype, np.int64)
        self.assertEqual(nullable.dtype, pd.Int64Dtype())
