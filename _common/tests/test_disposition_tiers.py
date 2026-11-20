import unittest

import pandas as pd

from _common.cell_tiers import classify_tiers
from _common.file_disposition import DispositionRule, apply_priority_action, apply_rules


class DispositionTierTest(unittest.TestCase):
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
