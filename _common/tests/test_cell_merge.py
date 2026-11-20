import unittest

import pandas as pd

from _common.cell_merge import merge_cells


class CellMergeTest(unittest.TestCase):
    def test_file_balanced_count_and_dominant_source(self):
        files = pd.DataFrame({
            "cell_id": ["x", "x", "x", "y"],
            "file": ["a", "b", "c", "a"],
            "cruise": ["p", "q", "q", "p"],
            "file_median": [100.0, 200.0, 400.0, 500.0],
            "n_points": [1, 2, 100, 1],
        })
        result = merge_cells(
            files,
            value_col="file_median",
            id_cols={"n_files": "file", "n_cruises": "cruise"},
            extra_aggs={"n_points_total": ("n_points", "sum")},
            dominant_weight="n_points",
            dominant_cols={"dominant_file": "file"},
        ).set_index("cell_id")
        self.assertEqual(result.loc["x", "median"], 200.0)
        self.assertEqual(result.loc["x", "q25"], 150.0)
        self.assertEqual(result.loc["x", "q75"], 300.0)
        self.assertEqual(result.loc["x", "n_cruises"], 2)
        self.assertEqual(result.loc["x", "n_file_cells"], 3)
        self.assertEqual(result.loc["x", "n_points_total"], 103)
        self.assertEqual(result.loc["x", "dominant_file"], "c")
        self.assertTrue(pd.isna(result.loc["y", "std"]))
