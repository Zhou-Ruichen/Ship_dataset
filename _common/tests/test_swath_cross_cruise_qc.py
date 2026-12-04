import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd
from pandas.testing import assert_frame_equal

from _common.cells import encode_cell_key
from ncei.swath import aggregation, cli, cross_track, qc, qc_evidence, qc_products, selection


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

    def test_navigation_file_and_cell_exclusions_leave_other_same_cell_observations(self):
        cells = pd.DataFrame({
            "unit": [0, 1, 1, 2], "cruise": [0, 0, 0, 1], "cell": [1, 1, 2, 1],
            "depth_m": [1000.0, 2000.0, 40.0, 50.0], "n_points": [10, 5, 20, 30],
        })
        units = pd.DataFrame({"cruise_id": ["A", "A", "B"], "unit_id": ["00a", "00b", "00a"]})
        units.index.name = "unit"
        with tempfile.TemporaryDirectory() as temporary:
            files = Path(temporary) / "files.tsv"
            file_cells = Path(temporary) / "cells.parquet"
            files.write_text("cruise\tfilekey\nA\t00a\n")
            pd.DataFrame({"cruise": ["A"], "filekey": ["00b"], "cell_id": ["1min_0_1"]}).to_parquet(file_cells)
            retained, removed = qc_products.apply_file_exclusions(cells, units, files, file_cells)
        self.assertEqual(retained.index.tolist(), [2, 3])
        self.assertEqual(removed.removal_reason.tolist(), ["navigation_file", "navigation_file_cell"])

    def test_cruise_exclusion_is_complete_and_leaves_no_reference_cells(self):
        cells = pd.DataFrame({"unit": [0, 1, 2], "cruise": [0, 1, 2], "cell": 1,
                              "depth_m": [1800.0, 450.0, 451.0], "n_points": 20})
        units = pd.DataFrame({"cruise_id": ["A", "B", "C"], "unit_id": ["a1", "b1", "c1"]})
        units.index.name = "unit"
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pd.DataFrame({"cruise": ["A", "A", "B", "C"],
                          "filekey": ["a1", "a2", "b1", "c1"]}).to_parquet(root / "files.parquet")
            files = root / "exclude.tsv"
            header = "cruise\tfilekey\treason\n"
            files.write_text(header + "A\ta1\tlate_return_bottom_detection\n")
            with self.assertRaisesRegex(ValueError, "complete source file manifest"):
                qc_products.cruise_file_exclusion_reason(root, files)
            files.write_text(header + "A\ta1\tlate_return_bottom_detection\nA\ta2\tlate_return_bottom_detection\n")
            reason = qc_products.cruise_file_exclusion_reason(root, files)
            retained, removed = qc_products.apply_file_exclusions(
                cells, units, files, None, reason=reason, allow_empty=True
            )
        self.assertEqual(removed.removal_reason.tolist(), ["late_return_bottom_detection"])
        np.testing.assert_array_equal(retained.unit, [1, 2])
        self.assertTrue(qc_evidence.cross_cruise_residuals(retained, 2, file_cells=True).loo_residual_m.isna().all())

    def test_rules_evaluate_thresholds_and_jamstec_only_review(self):
        evidence = pd.DataFrame({
            "loo_n_overlap": [20, 19, 20, 20, 50, 50, 1, 0, 20, 20],
            "loo_median_m": [1.0, 0.0, 24.0, 23.0, -500.0, -50.0, 20.0, np.nan, 1.0, 1.0],
            "loo_bias_limit_m": 23.0,
            "loo_inconsistent_fraction": [0.5, 0.5, 0.0, 0.05, 0.0, 0.0, 1.0, np.nan, 0.05, 0.049],
            "max_inconsistent_segment_cells": [2, 2, 0, 3, 0, 0, 1, 0, 2, 3],
            "loo_rmse_m": [60, 60, 60, 60, 500, 510, 500, np.nan, 60, 60],
            "jamstec_n_overlap": [0, 0, 0, 0, 0, 0, 0, 20, 0, 0],
            "jamstec_median_m": [np.nan] * 7 + [24.0, np.nan, np.nan],
            "jamstec_bias_limit_m": 23.0,
        })
        actions = qc_evidence.evaluate_rules(evidence, self.config)
        self.assertEqual(actions.tvu_action.tolist(),
                         ["exclude", "keep", "review", "review", "review", "review", "keep", "review", "keep", "keep"])
        self.assertEqual(actions.jamstec_action.tolist(),
                         ["keep", "keep", "keep", "keep", "exclude", "review", "high_variance_review", "keep", "keep", "keep"])
        self.assertEqual(actions.at[3, "tvu_reason"], "inconsistent_cells_clustered")
        self.assertEqual(actions.at[7, "tvu_reason"], "systematic_bias_jamstec_evidence_only")

    def test_cell_iqr_uses_equal_cruise_spread_and_preserves_tvu_without_iqr(self):
        cells = pd.DataFrame({
            "unit": [0, 1, 2, 3, 4, 5], "cruise": [0, 0, 1, 1, 1, 2], "cell": 1,
            "depth_m": [110.0, 100.0, 100.0, 100.0, 100.0, 100.0], "n_points": 100,
            "iqr_depth_m": np.array([2.0, 90.0, 1.0, 3.0, 5.0, 5.0]) * qc_evidence.NORMAL_IQR,
        })
        jamstec = pd.DataFrame({"cell": [1], "jamstec_reference_m": [100.0]})
        tvu = {**self.config["tvu"], "use_cell_iqr": False, "cap_own_sigma_at_reference": False}
        iqr = {**tvu, "use_cell_iqr": True}
        plain = qc_evidence.depth_evidence(cells, jamstec, tvu, 2, file_cells=True)
        extended = qc_evidence.depth_evidence(cells, jamstec, iqr, 2, file_cells=True)
        cell = extended.loc[0]
        depth_tvu = qc_evidence.tvu(100, tvu)
        self.assertTrue(plain.loc[0, "loo_inconsistent"])
        self.assertFalse(cell.loo_inconsistent)
        self.assertEqual(cell.loo_reference_sigma_m, 4.0)
        self.assertEqual(cell.own_sigma_m, 2.0)
        self.assertEqual(cell.jamstec_reference_sigma_m, 0.0)
        self.assertAlmostEqual(cell.loo_limit_m, 2 * np.sqrt(2 * depth_tvu ** 2 + 20))
        summary = qc_evidence.summarize_reference(extended, "loo", iqr).loc[0]
        self.assertAlmostEqual(summary.loo_bias_limit_m, np.sqrt(depth_tvu ** 2 + 20))
        missing = qc_evidence.depth_evidence(cells.assign(iqr_depth_m=np.nan), jamstec, iqr, 2, file_cells=True)
        np.testing.assert_allclose(missing.loo_limit_m, plain.loo_limit_m)
        np.testing.assert_array_equal(missing.loo_inconsistent, plain.loo_inconsistent)

    def test_capped_cell_iqr_limits_target_spread_and_falls_back_to_tvu(self):
        cells = pd.DataFrame({
            "unit": [0, 1, 2, 0, 1, 2, 0, 1, 2], "cruise": [0, 1, 2] * 3,
            "cell": np.repeat([1, 2, 3], 3), "depth_m": [120.0, 100.0, 100.0] * 3,
            "iqr_depth_m": np.array([90.0, 2.0, 6.0, 2.0, 2.0, 6.0, 90.0, np.nan, np.nan])
            * qc_evidence.NORMAL_IQR,
        })
        jamstec = pd.DataFrame({"cell": [1, 2, 3], "jamstec_reference_m": 100.0})
        tvu = self.config["tvu"]
        capped = {**tvu, "use_cell_iqr": True, "cap_own_sigma_at_reference": True}
        evidence = qc_evidence.depth_evidence(cells, jamstec, capped, 2, file_cells=False)
        target = evidence.loc[evidence.unit.eq(0)]
        depth_tvu = qc_evidence.tvu(100, tvu)
        np.testing.assert_allclose(target.own_sigma_m, [90, 2, 90])
        np.testing.assert_allclose(target.loo_reference_sigma_m, [4, 4, 0])
        np.testing.assert_allclose(target.loo_cell_variance_m2, [32, 20, 0])
        np.testing.assert_allclose(target.loo_limit_m, 2 * np.sqrt(2 * depth_tvu ** 2 + np.array([32, 20, 0])))
        np.testing.assert_allclose(target.jamstec_limit_m, tvu["difference_multiplier"] * depth_tvu)
        loo = qc_evidence.summarize_reference(evidence, "loo", capped)
        independent = qc_evidence.summarize_reference(evidence, "jamstec", capped)
        self.assertAlmostEqual(loo.loc[0, "loo_bias_limit_m"], np.sqrt(depth_tvu ** 2 + 20))
        self.assertAlmostEqual(independent.loc[0, "jamstec_bias_limit_m"], depth_tvu)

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

    def test_qc_rejects_out_of_range_polar_bin(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            cruise = root / "file_cells_1min" / "CR"
            cruise.mkdir(parents=True)
            cells = pd.DataFrame({"lon_bin": [0], "lat_bin": [10_799],
                                  "median_depth_m": [200.0], "n_points_pass": [2]})
            path = cruise / "source.parquet"
            cells.to_parquet(path)
            self.assertEqual(len(qc_products.read_swath(root, file_cells=True)[0]), 1)
            cells.assign(lat_bin=10_800).to_parquet(path)
            with self.assertRaisesRegex(ValueError, "Invalid 1-arcmin bins"):
                qc_products.read_swath(root, file_cells=True)

    def test_file_segments_and_antimeridian_neighbors(self):
        cells = pd.DataFrame({
            "cell": [1, 2, 3, 4, 5], "ping_time_start_us": [4, 1, 3, 2, 20],
            "ping_time_end_us": [6, 1, 4, 2, 22],
        })
        flags = pd.Series(True, index=[0, 1, 2, 4])
        self.assertEqual(qc_evidence.time_segments(cells, flags, 2), {1: 1, 2: 2, 0: 2, 4: 3})
        cells.loc[3, "ping_time_start_us"] = 3
        self.assertEqual(qc_evidence.time_segments(cells, flags, 2), {1: 1, 2: 1, 0: 1, 4: 2})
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
                              "has_missing_tidal_datum": False, "has_missing_processing_metadata": False,
                              "has_mblist_crash": [True, True, True, False]})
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
        self.assertTrue(first.has_mblist_crash)
        self.assertTrue(combined.loc[20, "has_mblist_crash"])
        self.assertFalse(combined.loc[21, "has_mblist_crash"])

    def test_cross_track_diagnostics_leave_selection_and_qc_unchanged(self):
        x = pd.Series([-20., -5., 0., 10., 40., -60., -10., 0., np.nan])
        depth = pd.Series([100.] * 5 + [np.nan, 100., 100., 100.])
        np.testing.assert_equal(cross_track.fraction(x, depth, pd.Series([0] * 5 + [1] * 4)),
                                [-1., -.25, 0., .25, 1., np.nan, -1., 0., np.nan])
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            jamstec = root / qc_products.JAMSTEC_REFERENCE
            jamstec.parent.mkdir(parents=True)
            geometry = None
            for cruise, name, central, outer in [("target", "t", 104., 82.),
                                                  ("other", "a", 100., 110.),
                                                  ("other", "b", 120., 130.),
                                                  ("another", "c", 130., 140.)]:
                points = pd.DataFrame(dict(lon=[10.] * 3, lat=[-20.] * 3,
                                           depth_m_positive_down=[central, outer, outer + 2.],
                                           cross_track_fraction=[.25, -1., 1.], central15=[True, False, False]))
                product = aggregation.aggregate_cells(points, cruise, [183])
                original = aggregation.aggregate_cells(points.drop(columns=cross_track.SHARD_COLUMNS), cruise, [183])
                assert_frame_equal(product[original.columns], original, check_exact=True)
                columns = ["min_abs_cross_track_fraction", "n_points_abs_u_gt0p75", "n_points_central15",
                           "median_depth_central15_m", "median_depth_abs_u_gt0p75_m"]
                self.assertEqual(product[columns].iloc[0].tolist(),
                                 [.25, 2, 1, central, outer + 1.])
                geometry = product[["lon_bin", "lat_bin"]]
                for folder, frame in (("new", product), ("old", original)):
                    dest = root / folder / "file_cells_1min" / cruise / f"{name}.parquet"
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    frame.to_parquet(dest, index=False)
            geometry.assign(ship_depth_m=100.).to_parquet(jamstec, index=False)
            for folder in ("old", "new"):
                self.assertEqual(cli.main(["qc", "--input-root", str(root / folder),
                                           "--qc-output-root", str(root / f"qc_{folder}"),
                                           "--data-root", str(root), "--unit", "file", "--rule", "tvu"]), 0)
            diagnostic = pd.read_parquet(root / "qc_new/file_cross_track_diagnostics.parquet").set_index("unit_id")
            target = diagnostic.loc["t"]
            self.assertEqual((target.n_outer_cells, target.n_central15_cells), (1, 1))
            self.assertEqual((target.median_outer_residual_m, target.median_central15_residual_m), (-37., -16.))
            for name in ("unit_actions.parquet", "combined_cells_1min.parquet", "evidence/round_01.parquet"):
                assert_frame_equal(pd.read_parquet(root / "qc_old" / name), pd.read_parquet(root / "qc_new" / name),
                                   check_exact=True)

    def test_file_cli_retains_review_unit_and_removes_its_inconsistent_segment(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs, outputs = root / "inputs", root / "outputs"
            grid = pd.DataFrame({"lon_bin": 15, "lat_bin": np.arange(201, 226)})
            times = np.arange(25, dtype="int64") * 1_000_000 + 1_000_000_000_000_000
            for cruise, filekey, depth in (
                ("target", "excluded", 1_000.0), ("target", "segment", np.r_[np.full(3, 200.0), np.full(22, 100.0)]),
                ("first", "first", 100.0), ("second", "second", 101.0), ("third", "third", 102.0),
            ):
                destination = inputs / "file_cells_1min" / cruise / f"{filekey}.parquet"
                destination.parent.mkdir(parents=True, exist_ok=True)
                product = grid.assign(median_depth_m=depth, n_points_pass=40, ping_time_start_us=times,
                                      ping_time_end_us=times)
                if cruise == "target":
                    product = product.assign(has_mblist_crash=True)
                product.to_parquet(destination, index=False)
            reference = root / qc_products.JAMSTEC_REFERENCE
            reference.parent.mkdir(parents=True)
            grid.assign(ship_depth_m=101.0).to_parquet(reference, index=False)

            self.assertEqual(cli.main(["qc", "--input-root", str(inputs), "--qc-output-root", str(outputs),
                                       "--data-root", str(root), "--unit", "file", "--rule", "tvu"]), 0)
            group_path, grouped_output = root / "groups.parquet", root / "grouped"
            names = ["first", "second", "target", "third"]
            pd.DataFrame(dict(cruise=names, group_id=names, adopted=True)).to_parquet(group_path, index=False)
            self.assertEqual(cli.main(["qc", "--input-root", str(inputs), "--qc-output-root", str(grouped_output),
                                       "--data-root", str(root), "--unit", "file", "--rule", "tvu",
                                       "--survey-groups", str(group_path)]), 0)
            for name in ("combined_cells_1min.parquet", "residual_summary.parquet"):
                assert_frame_equal(pd.read_parquet(outputs / name), pd.read_parquet(grouped_output / name))
            actions = pd.read_parquet(outputs / "unit_actions.parquet").set_index("unit_id")
            segments = pd.read_parquet(outputs / "segments/round_02.parquet")
            target = pd.read_parquet(outputs / "cells_1min/target.parquet")
            combined = pd.read_parquet(outputs / "combined_cells_1min.parquet")
            self.assertEqual(actions.loc["excluded", "applied_action"], "exclude")
            self.assertEqual(actions.loc["segment", "applied_action"], "review")
            self.assertEqual(actions.loc["segment", "n_inconsistent_cell_cells"], 3)
            self.assertEqual(segments.loc[0, "segment_basis"], "cell_ping_time")
            self.assertEqual(segments.loc[0, "ping_time_end_us"], times[2])
            self.assertEqual(len(target), 22)
            self.assertEqual(len(combined), 25)
            self.assertTrue(combined.quality_tier.eq("A_tier").all())
            self.assertTrue(actions.loc["segment", "has_mblist_crash"])
            self.assertTrue(target.has_mblist_crash.all())
            self.assertEqual(int(combined.has_mblist_crash.sum()), 22)


if __name__ == "__main__":
    unittest.main()
