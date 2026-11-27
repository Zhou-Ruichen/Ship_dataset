import json
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from ncei.trackline.global_grid import aggregate_sb, merge_layers, positive_sb_cells
from ncei.trackline.global_grid_audit import audit_multibeam
from ncei.trackline.validation_products import core_frame
from ncei.trackline.validation_swath import combine_multibeam


def grid_rows(lon_bins):
    return pd.DataFrame({
        "cell_id": [f"1min_5400_{lon}" for lon in lon_bins],
        "lon_bin": lon_bins,
        "lat_bin": 5400,
        "lon_center": [-180 + (lon + 0.5) / 60 for lon in lon_bins],
        "lat_center": 0.5 / 60,
    })


class GlobalGridR3Tests(unittest.TestCase):
    def test_multibeam_audit_uses_configured_tvu_and_cruise_cells(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            strict = root / "strict.parquet"
            pd.DataFrame({
                "cell_id": ["cell-1", "cell-2"], "source_provider": "jamstec",
                "representative_depth_m": [100.0, 100.0],
                "ncei_swath_median_depth_m": [106.0, 108.0],
            }).to_parquet(strict, index=False)
            (root / "cells_1min").mkdir()
            pd.DataFrame({"cell_id": ["cell-2"], "median_depth_m": [110.0]}).to_parquet(
                root / "cells_1min/cruise.parquet", index=False,
            )
            (root / "run_parameters.json").write_text(json.dumps({
                "effective_config": {"tvu": {"a_m": 1, "b": 0.023, "difference_multiplier": 2 ** 1.5}},
            }))
            result = audit_multibeam(strict, root)
        self.assertEqual(result["all_overlap"]["exceeds_limit"], 1)
        self.assertEqual(result["top10_contributing_cruises"], [
            {"cruise": "cruise", "n_combined_outlier_cells": 1, "n_cruise_also_exceeds": 1},
        ])

    def test_multibeam_precedence_keeps_jamstec_estimate_and_swath_evidence(self):
        jamstec = core_frame(grid_rows([0]).assign(
            representative_depth_m=200.0, source_provider="jamstec", source_dataset="NCEI_multibeam",
            quality_tier="medium_confidence", validation_weight=0.7,
        ))
        swath = grid_rows([0, 1]).assign(
            median_depth_m=[300.0, 400.0], n_cruises=[5, 1], n_file_cells=[8, 1],
            n_points_total=[120, 10], quality_tier=["A_tier", "C_tier"],
            validation_weight=[1.0, 0.4], vertical_datum_unharmonized=[True, False],
        )
        xyz = core_frame(grid_rows([1, 2]).assign(
            representative_depth_m=600.0, source_provider="ncei_multibeam", validation_weight=0.8,
        ))
        combined = combine_multibeam(jamstec, swath, xyz)
        self.assertEqual(combined.source_provider.tolist(), ["jamstec", "ncei_swath", "ncei_multibeam"])
        self.assertEqual(combined.representative_depth_m.tolist(), [200.0, 400.0, 600.0])
        self.assertEqual(combined.validation_weight.tolist(), [0.7, 0.4, 0.8])
        self.assertEqual(combined.loc[0, "source_dataset"], "JAMSTEC")
        self.assertEqual(combined.loc[0, "ncei_swath_median_depth_m"], 300.0)
        self.assertEqual(combined.loc[0, "n_cruises_ncei_swath"], 5)

    def test_sb_exclusions_precede_median_and_mb_keeps_precedence(self):
        sb = grid_rows([0, 0, 1, 2, 21600]).assign(
            track_id=["a", "b", "c", "d", "e"], median_depth_m=[-5.0, 18.0, 0.0, 80.0, 80.0],
        )
        kept, removed = positive_sb_cells(sb)
        self.assertEqual(removed.removal_reason.tolist(), [
            "nonpositive_final_depth", "nonpositive_final_depth", "out_of_range_bin",
        ])
        mb = grid_rows([0]).assign(
            representative_depth_m=400.0, source_provider="jamstec", vertical_datum_unharmonized=False,
            ncei_swath_median_depth_m=300.0, n_cruises_ncei_swath=4,
        )
        grid = merge_layers(mb, aggregate_sb(kept), round_label="_r3")
        self.assertEqual(grid.depth_m.tolist(), [400.0, 80.0])
        self.assertEqual(grid.source_provider.tolist(), ["jamstec", "ncei_singlebeam"])
        self.assertEqual(grid.vertical_datum_unharmonized.tolist(), [False, True])
        self.assertEqual(grid.sb_median_depth_m.tolist(), [18.0, 80.0])
