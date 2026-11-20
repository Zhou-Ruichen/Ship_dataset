import unittest

import numpy as np
import pandas as pd

from _common.overlap_residuals import leave_one_group_out_residuals, mad_raw, nmad


class OverlapResidualTest(unittest.TestCase):
    def setUp(self):
        self.cells = pd.DataFrame({
            "cell_id": ["x", "x", "x", "x", "y", "y", "z"],
            "file": ["a", "b", "c", "d", "a", "b", "e"],
            "cruise": ["p", "p", "q", "r", "p", "p", "s"],
            "depth": [400.0, 100.0, 200.0, 300.0, 700.0, 900.0, 1000.0],
        })

    def test_cruise_and_file_leave_one_out_match_numpy(self):
        for group_col in ("cruise", "file"):
            rows = self.cells.iloc[[3, 0, 2, 6, 4]]
            actual = leave_one_group_out_residuals(rows, "depth", group_col, reference=self.cells)
            expected = []
            for _, row in rows.iterrows():
                peers = self.cells.loc[
                    self.cells.cell_id.eq(row.cell_id) & self.cells[group_col].ne(row[group_col]), "depth",
                ]
                expected.append(row.depth - np.median(peers) if len(peers) else np.nan)
            np.testing.assert_array_equal(actual.residual, expected)
            self.assertEqual(actual.index.tolist(), rows.index.tolist())

    def test_distinct_cruise_support_and_missing_depth(self):
        cells = self.cells.copy()
        cells.loc[0, "depth"] = np.nan
        actual = leave_one_group_out_residuals(cells, "depth", "cruise", min_other_groups=2)
        np.testing.assert_array_equal(actual.n_other_groups, [2, 2, 2, 2, 0, 0, 0])
        np.testing.assert_array_equal(actual.reference_median, [250, 250, np.nan, np.nan, np.nan, np.nan, np.nan])

    def test_mad_and_nmad(self):
        series = pd.Series([-2.0, 0.0, 2.0, 4.0, 100.0])
        self.assertEqual(mad_raw(series), 2.0)
        self.assertEqual(nmad(series), 2.0 * 1.4826)
