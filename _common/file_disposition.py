"""Apply caller-defined file or track disposition rules to measured evidence."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class DispositionRule:
    action: str
    matches: Callable[[pd.Series], bool]
    reason: str | Callable[[pd.Series], str]


def first_match(
    evidence: pd.Series, rules: Sequence[DispositionRule], default: tuple[str, str],
) -> tuple[str, str]:
    for rule in rules:
        if rule.matches(evidence):
            reason = rule.reason(evidence) if callable(rule.reason) else rule.reason
            return rule.action, reason
    return default


def apply_rules(
    evidence: pd.DataFrame,
    rules: Sequence[DispositionRule],
    default: tuple[str, str],
) -> pd.DataFrame:
    """Return the action and reason of the first matching rule for each row."""
    records = [first_match(row, rules, default) for _, row in evidence.iterrows()]
    return pd.DataFrame(records, columns=["action", "reason"], index=evidence.index)


def apply_priority_action(
    evidence: pd.DataFrame,
    eligible: pd.Series,
    *,
    priority_col: str,
    priority: int,
    assignments: dict,
) -> int:
    """Apply a configured action to eligible rows that have a lower priority."""
    selected = eligible & evidence[priority_col].lt(priority)
    for column, value in assignments.items():
        evidence.loc[selected, column] = value
    evidence.loc[selected, priority_col] = priority
    return int(selected.sum())
