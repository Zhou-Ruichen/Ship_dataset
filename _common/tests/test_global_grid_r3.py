import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from _common.io_manifest import git_revision, sha256_file
from ncei.trackline import global_disposition, global_grid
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


class R3ManifestWorktreeTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.primary = Path(directory) / "primary"
        self.primary.mkdir()
        self.worktree = Path(directory) / "worktree"
        self.git("init", "-q")
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-q",
                 "--allow-empty", "-m", "primary")
        self.git("worktree", "add", "--quiet", "--detach", str(self.worktree))
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-q", "--allow-empty",
                 "-m", "worktree", cwd=self.worktree)

    def git(self, *args, cwd=None):
        subprocess.run(["git", *args], cwd=cwd or self.primary, check=True, capture_output=True)

    def assert_digests(self, digests, paths):
        self.assertEqual(digests, {str(path): sha256_file(path) for path in paths})

    def test_global_grid_digests_partitions_and_diagnostics_at_durable_paths(self):
        strict = self.primary / "strict.parquet"
        sb = self.primary / "sb_r3"
        sb.mkdir()
        output = self.primary / "grid_r3"
        grid_rows(list(range(5))).assign(
            representative_depth_m=200., source_provider="jamstec", ncei_swath_median_depth_m=201.,
            n_cruises_ncei_swath=2, vertical_datum_unharmonized=True,
        ).to_parquet(strict)
        sb_file = sb / "track.parquet"
        grid_rows(list(range(11))).assign(
            track_id="a", median_depth_m=[190.] * 10 + [-10.], track_disposition="keep_raw",
        ).to_parquet(sb_file)
        linked_strict, linked_sb = self.worktree / "strict", self.worktree / "sb"
        linked_strict.symlink_to(strict)
        linked_sb.symlink_to(sb)
        args = ["--round", "_r3", "--strict-mb", str(linked_strict), "--final-sb", str(linked_sb), "--output-root"]
        with patch.object(global_grid, "REPO_ROOT", self.worktree):
            with self.assertRaisesRegex(ValueError, "Archive this product"):
                global_grid.main([*args, str(self.worktree / "grid_r3")])
            global_grid.main([*args, str(output)])
        manifest = json.loads((output / "product_manifest.json").read_text())
        self.assertEqual(manifest["code_commit"], git_revision(self.worktree))
        self.assertEqual(manifest["source_paths"], [str(strict), str(sb)])
        self.assertEqual(manifest["output_paths"], [str(output)])
        self.assertNotIn(str(self.worktree), manifest["created_by"])
        self.assert_digests(manifest["input_sha256"], [strict, sb_file])
        self.assert_digests(manifest["output_sha256"], [
            output / "lat_band_10deg=0/part-00000.parquet",
            output / "_diagnostics/rejected_sb_cells.parquet",
        ])

    def test_disposition_uses_primary_round_paths_and_hashes_direct_inputs_and_outputs(self):
        module = global_disposition
        paths = module.DispositionPaths.under(self.primary, r3=True)
        final = self.primary / "ncei/derived/singlebeam/file_cells_1min_final_r3"
        tile = module.TILES[0]
        for root in (paths.raw, paths.adjusted):
            root.mkdir(parents=True)
            pd.DataFrame({"track_id": ["a"], "bias_applied": [False]}).to_parquet(root / "track.parquet")
        quality = pd.DataFrame({"track_id": ["a"], "disposition": ["keep_raw"]})

        def controls(actual_paths, final_root, *, positive_only):
            self.assertEqual(actual_paths, paths)
            self.assertEqual(final_root, final)
            self.assertTrue(positive_only)
            paths.final_controls()[0].write_bytes(b"control")
            return {tile: {"mb_rows": 1, "sb_rows": 1, "total_rows": 2}}

        with (patch.object(module, "REPO_ROOT", self.worktree), patch.object(module, "TILES", (tile,)),
              patch.object(module, "build_quality", return_value=(quality, pd.DataFrame())) as build_quality,
              patch.object(module, "build_controls", side_effect=controls),
              patch.object(module, "validate_regions", return_value=pd.DataFrame({"matched": [True]}))):
            inputs = paths.input_files()
            for path in inputs:
                if not path.exists():
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(path.name.encode())
            module.main(["--final-output-root", str(final)])
            build_quality.assert_called_once_with(paths)
            outputs = [path for path in paths.output_paths(final) if path != final] + [final / "track.parquet"]
        manifest = json.loads((final / "product_manifest.json").read_text())
        self.assertEqual(manifest, json.loads((paths.quality / "product_manifest.json").read_text()))
        self.assertEqual(manifest["round"], "_r3")
        self.assertEqual(manifest["code_commit"], git_revision(self.worktree))
        self.assertEqual(manifest["input_manifest"], str(paths.manifest))
        self.assertNotIn(str(self.worktree), json.dumps(manifest))
        self.assert_digests(manifest["input_sha256"], inputs)
        self.assert_digests(manifest["output_sha256"], outputs)
        self.assertFalse(module.DispositionPaths.under(self.primary, r3=False).quality.exists())
