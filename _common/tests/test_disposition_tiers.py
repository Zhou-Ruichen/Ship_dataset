import unittest

import pandas as pd

from _common.cell_tiers import classify_tiers
from _common.file_disposition import DispositionRule, apply_priority_action, apply_rules
from ncei.trackline.disposition import disposition_row


class DispositionTierTest(unittest.TestCase):
    def test_crossover_rejection_precedes_large_unapplied_bias(self):
        row = pd.Series({
            "hard_qc_backward_time": False, "hard_qc_zero_cells": False,
            "step23_applied": False, "step23_gate_reason": "not_significant", "step23_candidate_bias_m": -630.0,
            "n_crossovers": 230, "crossover_median_signed_diff_m": -260.0,
            "crossover_post_median_abs_diff_m": 400.0,
        })
        self.assertEqual(disposition_row(row, 300.0), ("reject", "post_correction_misfit_above_3x_region_nmad"))
        self.assertEqual(disposition_row(row, 400.0), ("flag_large_unapplied_bias", "large_refused_bias_crossover_consistent"))

    def test_first_match_and_priority(self):
        evidence = pd.DataFrame({"overlap": [4, 12, 12], "abs_median": [1000, 20, 1000]})
        rules = (
            DispositionRule("exclude", lambda row: row.overlap >= 10 and row.abs_median >= 500, "large residual"),
            DispositionRule("review", lambda row: row.overlap >= 10, "review overlap"),
        )
        assigned = apply_rules(evidence, rules, ("keep", "insufficient overlap"))
        self.assertEqual(assigned.action.tolist(), ["keep", "review", "exclude"])
        self.assertEqual(assigned.reason.tolist(), ["insufficient overlap", "review overlap", "large residual"])
        assigned["priority"] = [0, 1, 2]
        count = apply_priority_action(assigned, evidence.overlap.ge(4), priority_col="priority",
                                      priority=1, assignments={"action": "review"})
        self.assertEqual(count, 1)
        self.assertEqual(assigned.action.tolist(), ["review", "review", "exclude"])

    def test_tier_thresholds_and_precedence(self):
        evidence = pd.DataFrame({
            "cruises": [2, 1, 2, 2],
            "points": [100, 50, 49, 100],
            "iqr": [50.0, 50.0, 50.0, float("nan")],
            "range": [500.0, 500.0, 500.0, 501.0],
        })
        result = classify_tiers(
            evidence, a=(("cruises", ">=", 2), ("points", ">=", 100), ("iqr", "<=", 50)),
            b=(("points", ">=", 50), ("range", "<=", 500)),
            weights={"A_tier": 1.0, "B_tier": 0.7, "C_tier": 0.4},
        )
        self.assertEqual(result.quality_tier.tolist(), ["A_tier", "B_tier", "C_tier", "C_tier"])
        self.assertEqual(result.validation_weight.tolist(), [1.0, 0.7, 0.4, 0.4])
