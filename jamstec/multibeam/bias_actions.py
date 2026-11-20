"""Apply JAMSTEC file and cruise residual thresholds and reviewed exceptions."""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from _common.file_disposition import DispositionRule, first_match

from .rules import load_extreme_bias_rules

EXCLUDE_MIN_OVERLAP = 50


EXCLUDE_ABS_MEDIAN = 500.0


REVIEW_ABS_MEDIAN_LOW = 50.0


REVIEW_ABS_MEDIAN_HIGH = 500.0


HIGH_VARIANCE_RMSE = 500.0


RECOMMENDATION_RULES = (
    DispositionRule(
        "exclude_candidate", lambda row: pd.notna(row.file_prefix) and row.abs_file_median >= EXCLUDE_ABS_MEDIAN,
        lambda row: f"{row.file_prefix}: abs(other_file_median)={row.abs_file_median:.1f}m >= {EXCLUDE_ABS_MEDIAN}m",
    ),
    DispositionRule(
        "review_candidate", lambda row: pd.notna(row.file_prefix) and row.abs_file_median >= REVIEW_ABS_MEDIAN_LOW,
        lambda row: f"{row.file_prefix}: abs(other_file_median)={row.abs_file_median:.1f}m in [{REVIEW_ABS_MEDIAN_LOW},{REVIEW_ABS_MEDIAN_HIGH})m",
    ),
    DispositionRule("keep", lambda row: pd.isna(row["median"]), "insufficient overlap data for classification"),
    DispositionRule(
        "exclude_candidate", lambda row: pd.notna(row.cruise_prefix) and row.abs_median > EXCLUDE_ABS_MEDIAN,
        lambda row: f"{row.cruise_prefix}: abs(other_cruise_median)={row.abs_median:.1f}m > {EXCLUDE_ABS_MEDIAN}m",
    ),
    DispositionRule(
        "exclude_candidate", lambda row: row.n_other_cruise >= EXCLUDE_MIN_OVERLAP and row.abs_median >= EXCLUDE_ABS_MEDIAN,
        lambda row: f"n_other_cruise={int(row.n_other_cruise)}, abs(median)={row.abs_median:.1f}m >= {EXCLUDE_ABS_MEDIAN}m",
    ),
    DispositionRule(
        "review_candidate",
        lambda row: row.n_other_cruise >= EXCLUDE_MIN_OVERLAP and REVIEW_ABS_MEDIAN_LOW <= row.abs_median < REVIEW_ABS_MEDIAN_HIGH,
        lambda row: f"n_other_cruise={int(row.n_other_cruise)}, abs(median)={row.abs_median:.1f}m in [{REVIEW_ABS_MEDIAN_LOW},{REVIEW_ABS_MEDIAN_HIGH})m",
    ),
    DispositionRule(
        "high_variance_review", lambda row: row.abs_median < REVIEW_ABS_MEDIAN_LOW and pd.notna(row.rmse) and row.rmse >= HIGH_VARIANCE_RMSE,
        lambda row: f"median={row['median']:.1f}m < {REVIEW_ABS_MEDIAN_LOW}m, RMSE={row.rmse:.1f}m >= {HIGH_VARIANCE_RMSE}m",
    ),
)


def _classify_action(
    n_other_cruise: float,
    other_cruise_med: float,
    other_cruise_rmse: float,
    candidate_id: str,
    candidate_type: str,
    other_file_med: float = None,
) -> tuple[str, str]:
    """Classify recommended action for a candidate."""
    rules = load_extreme_bias_rules()
    matched_ids = [
        rule.Index for rule in rules.itertuples()
        if rule.candidate_type == candidate_type
        and str(rule.cruise_equals) in candidate_id
        and str(rule.filename_contains) in candidate_id
    ]
    matched = rules.loc[matched_ids]

    file_rules = matched[matched["evidence_field"].eq("other_file")]
    cruise_rules = matched[matched["evidence_field"].eq("other_cruise")]
    evidence = pd.Series({
        "file_prefix": None if file_rules.empty else file_rules.iloc[0]["reason_prefix"],
        "cruise_prefix": None if cruise_rules.empty else cruise_rules.iloc[0]["reason_prefix"],
        "abs_file_median": abs(other_file_med) if pd.notna(other_file_med) else np.nan,
        "abs_median": abs(other_cruise_med) if pd.notna(other_cruise_med) else np.nan,
        "median": other_cruise_med,
        "rmse": other_cruise_rmse,
        "n_other_cruise": n_other_cruise,
    })
    return first_match(evidence, RECOMMENDATION_RULES, ("keep", "no significant bias or variance detected"))


def apply_recommendations(
    file_audit: pd.DataFrame, cruise_audit: pd.DataFrame, logger: logging.Logger,
) -> pd.DataFrame:
    """Apply action classification to file and cruise audits. Returns combined actions TSV."""
    actions = []

    for _, row in file_audit.iterrows():
        action, reason = _classify_action(
            n_other_cruise=row.get("n_other_cruise_overlap_cells", 0),
            other_cruise_med=row.get("residual_other_cruise_median", np.nan),
            other_cruise_rmse=row.get("residual_other_cruise_rmse", np.nan),
            candidate_id=row["file_id"],
            candidate_type="file",
            other_file_med=row.get("residual_other_file_median", np.nan),
        )
        file_audit.loc[row.name, "recommended_action"] = action
        file_audit.loc[row.name, "action_reason"] = reason
        actions.append({
            "candidate_type": "file",
            "candidate_id": row["file_id"],
            "cruise_id_guess": row.get("cruise_id_guess", ""),
            "recommended_action": action,
            "action_reason": reason,
        })

    for _, row in cruise_audit.iterrows():
        action, reason = _classify_action(
            n_other_cruise=row.get("n_other_cruise_overlap_cells", 0),
            other_cruise_med=row.get("residual_other_cruise_median", np.nan),
            other_cruise_rmse=row.get("residual_other_cruise_rmse", np.nan),
            candidate_id=row["cruise_id_guess"],
            candidate_type="cruise",
        )
        cruise_audit.loc[row.name, "recommended_action"] = action
        cruise_audit.loc[row.name, "action_reason"] = reason
        actions.append({
            "candidate_type": "cruise",
            "candidate_id": row["cruise_id_guess"],
            "cruise_id_guess": row["cruise_id_guess"],
            "recommended_action": action,
            "action_reason": reason,
        })

    actions_df = pd.DataFrame(actions)
    logger.info(f"  Actions: {dict(actions_df['recommended_action'].value_counts())}")
    return actions_df
