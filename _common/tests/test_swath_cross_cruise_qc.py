import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd
from pandas.testing import assert_frame_equal

from _common.cells import encode_cell_key
from ncei.swath import aggregation, qc, qc_evidence, qc_products, selection


class SwathCrossCruiseQCTest(unittest.TestCase):
    def setUp(self):
        self.config = json.loads(qc.DEFAULT_CONFIG.read_text())

    def test_reference_excludes_whole_cruise_and_gives_other_cruises_one_vote(self):
        cells = pd.DataFrame({
            "cruise": [0, 0, 1, 1, 1, 2, 0, 0, 2],
            "cell": [1, 1, 1, 1, 1, 1, 2, 2, 2],
            "depth_m": [900.0, 2000.0, 40.0, 80.0, 120.0, 220.0, 800.0, 1000.0, 200.0],
        })
        result = qc_evidence.cross_cruise_residuals(cells, 2, file_cells=True)
        self.assertEqual(result.loc[0, "loo_reference_m"], 150.0)
        self.assertEqual(result.loc[1, "loo_reference_m"], 150.0)
        self.assertEqual(result.loc[0, "loo_residual_m"], 750.0)
        self.assertEqual(result.loc[0, "n_other_groups"], 2)
        self.assertEqual(result.loc[6, "n_other_groups"], 1)
        self.assertTrue(np.isnan(result.loc[6, "loo_reference_m"]))

    def test_rules_evaluate_thresholds_and_jamstec_only_review(self):
        evidence = pd.DataFrame({
            "loo_n_overlap": [20, 19, 20, 20, 50, 50, 1, 0, 20, 20],
            "loo_median_m": [1.0, 0.0, 24.0, 23.0, -500.0, -50.0, 20.0, np.nan, 1.0, 1.0],
            "loo_tvu_at_reference_median_m": 23.0,
            "loo_inconsistent_fraction": [0.5, 0.5, 0.0, 0.05, 0.0, 0.0, 1.0, np.nan, 0.05, 0.049],
            "max_inconsistent_segment_cells": [2, 2, 0, 3, 0, 0, 1, 0, 2, 3],
            "loo_rmse_m": [60, 60, 60, 60, 500, 510, 500, np.nan, 60, 60],
            "jamstec_n_overlap": [0, 0, 0, 0, 0, 0, 0, 20, 0, 0],
            "jamstec_median_m": [np.nan] * 7 + [24.0, np.nan, np.nan],
            "jamstec_tvu_at_reference_median_m": 23.0,
        })
        actions = qc_evidence.evaluate_rules(evidence, self.config)
        self.assertEqual(actions.tvu_action.tolist(),
                         ["exclude", "keep", "review", "review", "review", "review", "keep", "review", "keep", "keep"])
        self.assertEqual(actions.jamstec_action.tolist(),
                         ["keep", "keep", "keep", "keep", "exclude", "review", "high_variance_review", "keep", "keep", "keep"])
        self.assertEqual(actions.at[3, "tvu_reason"], "inconsistent_cells_clustered")
        self.assertEqual(actions.at[7, "tvu_reason"], "systematic_bias_jamstec_evidence_only")

    def test_exclusion_rounds_recompute_and_stop_when_stable_or_capped(self):
        cells = pd.DataFrame({
            "unit": np.repeat([0, 1, 2, 3], 20), "cruise": np.repeat([0, 1, 2, 3], 20),
            "cell": np.tile(np.arange(20), 4), "depth_m": np.repeat([100.0, 101.0, 102.0, 1000.0], 20),
            "n_points": 100,
        })
        reference = pd.DataFrame({"cell": pd.Series(dtype="int64"), "jamstec_reference_m": pd.Series(dtype=float)})
        rounds = list(qc.decision_rounds(cells, reference, self.config, "tvu", file_cells=False))
        self.assertEqual([item[1] for item in rounds], ["continue", "stable"])
        first = rounds[0][3]
        last = rounds[1][3]
        self.assertEqual(first.index[first.tvu_action.eq("exclude")].tolist(), [3])
        self.assertEqual(first.loc[0, "loo_reference_median_m"], 102.0)
        self.assertEqual(last.loc[0, "loo_reference_median_m"], 101.5)
        self.assertNotIn(3, last.index)
        capped = list(qc.decision_rounds(cells, reference, {**self.config, "max_rounds": 1},
                                        "tvu", file_cells=False))
        self.assertEqual([item[1] for item in capped], ["round_limit"])

    def test_file_ping_range_uses_selected_soundings_and_preserves_original_columns(self):
        beams = pd.DataFrame({
            "lon": [10.0, 10.001, 11.0, 10.0, 10.0], "lat": 4.0,
            "depth_raw": [200.0, 201.0, 200.0, 200.0, -210.0], "valid_ping_navigation": True,
            "native_quality_state": ["good", "good", "good", "flagged", "good"],
            "epoch_us": [1_000_002, 1_000_001, 1_000_000, 900_000, 950_000],
        })
        candidates, _ = selection.grid_candidates(beams, set(), include_ping_time=True)
        original = candidates.loc[candidates.depth_raw.gt(0), ["lon", "lat", "depth_raw"]].rename(
            columns={"depth_raw": "depth_m_positive_down"}
        )
        expected = aggregation.aggregate_cells(original, "CR", [58]).assign(filekey="source")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            shard = root / "soundings.parquet"
            candidates.to_parquet(shard, index=False)
            aggregation.aggregate_file(shard, root, "CR", "source", 58, 1)
            actual = pd.read_parquet(root / "source.parquet")
        assert_frame_equal(actual.drop(columns=aggregation.PING_TIME_COLUMNS), expected)
        self.assertEqual(actual[aggregation.PING_TIME_COLUMNS].to_numpy().tolist(),
                         [[1_000_001, 1_000_002], [1_000_000, 1_000_000]])

    def test_file_segments_and_antimeridian_neighbors(self):
        cells = pd.DataFrame({
            "cell": [1, 2, 3, 4, 5], "ping_time_start_us": [4, 1, 3, 2, 20],
            "ping_time_end_us": [6, 1, 4, 2, 22],
        })
        flags = pd.Series(True, index=[0, 1, 2, 4])
        self.assertEqual(qc_evidence.time_segments(cells, flags, 2), {1: 1, 2: 2, 0: 2, 4: 3})
        keys = pd.Series(encode_cell_key(np.array([0, 21_599, 5]), np.array([10, 11, 11])))
        self.assertEqual(qc_evidence.spatial_segments(keys).tolist(), [1, 1, 2])

    def test_balanced_grids_and_datum_flags(self):
        cells = pd.DataFrame({
            "unit": [0, 1, 2, 3, 3], "cruise": [0, 0, 0, 1, 1],
            "cell": [20, 20, 20, 20, 21], "depth_m": [300.0, 320.0, 340.0, 390.0, 120.0],
            "n_points": [50, 25, 10, 40, 55],
        })
        self.assertEqual(qc_products.tidal_datum(["TIDAL_DATUM=UNKNOWN"]), ("UNKNOWN", "unknown"))
        units = pd.DataFrame({"has_unknown_tidal_datum": [False, True, False, False],
                              "has_missing_tidal_datum": False, "has_missing_processing_metadata": False})
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            qc_products.write_grids(cells, units, pd.Index(["first", "second"]), root, self.config,
                                    file_cells=True)
            first = pd.read_parquet(root / "cells_1min/first.parquet").iloc[0]
            combined = pd.read_parquet(root / "combined_cells_1min.parquet").set_index("lon_bin")
        self.assertEqual(first.median_depth_m, 320.0)
        self.assertEqual(combined.loc[20, "median_depth_m"], 355.0)
        self.assertEqual(combined.loc[20, "quality_tier"], "A_tier")
        self.assertEqual(combined.loc[21, "quality_tier"], "B_tier")
        self.assertTrue(combined.loc[20, "vertical_datum_unharmonized"])
        self.assertTrue(combined.loc[21, "vertical_datum_unharmonized"])


if __name__ == "__main__":
    unittest.main()
