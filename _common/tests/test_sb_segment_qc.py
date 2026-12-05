import unittest

import numpy as np
import pytest

pl = pytest.importorskip("polars")

from ncei.trackline.sb_segment_qc import pdr_pairs, residual_segments, scale_decision


class TestSinglebeamSegmentQC(unittest.TestCase):
    def test_training_blocks_and_paired_jumps(self):
        # The held-out block alone supports a different scale.
        depth = np.full(120, 4000.)
        blocks = np.repeat(np.arange(12), 10)
        fold = np.repeat([0] * 6 + [1] * 6, 10)
        cells = pl.DataFrame({"mb": depth, "mb_sigma": np.zeros(120), "block": blocks,
                              "fold": fold, "median_depth_m": depth * np.where(fold == 0, .75, 1.875)})
        # No-MB cells never contribute to a fold's ratios or pressure to reject.
        cells = pl.concat([cells, cells.with_columns(pl.lit(float("nan")).alias("mb"))])
        self.assertEqual(scale_decision(cells, 0, 0, np.nan)[:2], ("correct_scale", 1.875))
        self.assertEqual(scale_decision(cells, 1, 0, np.nan)[:2], ("correct_scale", .75))
        self.assertEqual(scale_decision(cells, 1, 0, np.nan)[4], 60)
        depth = np.full(20, 4000.)
        depth[4:14] += 1500
        keys = np.arange(len(depth))
        self.assertEqual(list(pdr_pairs(depth, np.ones(20, bool), keys, keys * 0, keys)), [(4, 14, 1500)])
        residual = np.array([800., 800., np.nan, 800., 0., 800.])
        self.assertEqual(list(residual_segments(residual, np.full(6, 500.), keys[:6], keys[:6], keys[:6] * 0)),
                         [(0, 4, 3)])
