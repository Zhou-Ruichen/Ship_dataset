"""Assign validation tiers from cell coverage and spread thresholds."""

from __future__ import annotations

import operator
from collections.abc import Mapping, Sequence

import pandas as pd


def classify_tiers(
    cells: pd.DataFrame,
    *,
    a: Sequence[tuple[str, str, float]],
    b: Sequence[tuple[str, str, float]],
    weights: Mapping[str, float],
) -> pd.DataFrame:
    """Return A/B/C labels and weights; A takes precedence over B."""
    compare = {">=": operator.ge, "<=": operator.le}

    def matches(conditions):
        mask = pd.Series(True, index=cells.index)
        for column, relation, threshold in conditions:
            mask &= compare[relation](cells[column], threshold)
        return mask

    tier = pd.Series("C_tier", index=cells.index, name="quality_tier")
    tier.loc[matches(b)] = "B_tier"
    tier.loc[matches(a)] = "A_tier"
    return pd.DataFrame({"quality_tier": tier, "validation_weight": tier.map(weights)})
