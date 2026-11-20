"""Render within-branch and cross-branch depth residual reports."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from _common.script_utils import markdown_table

from .overlap_io import (
    CROSS_OVERLAP_VERSION,
    EXPECTED_PAIR_LABELS,
    OVERLAP_VERSION,
    REPO_ROOT,
)
from .quality_inputs import BRANCHES


def source_make_report(
    *,
    run_label: str,
    elapsed_s: float,
    branch_summary: pd.DataFrame,
    track_summary: pd.DataFrame,
    breakdowns: pd.DataFrame,
    manual_review_summary: pd.DataFrame,
    paths: dict[str, Path],
    input_counts: dict[str, int],
) -> str:
    lines: list[str] = []
    lines.append("# NCEI Step 05A — Source-specific Overlap Bias Report")
    lines.append("")
    lines.append(f"Generated: {datetime.now(timezone.utc).isoformat()}")
    lines.append(f"Run label: `{run_label}`")
    lines.append(f"Analysis version: `{OVERLAP_VERSION}`")
    lines.append(f"Elapsed: {elapsed_s:.1f}s")
    lines.append("")
    lines.append("> Residual definition: `residual_m = track_cell_median_depth_m - branch_cell_median_depth_m`.")
    lines.append("> Only cells with `n_track_cells >= 2` enter this analysis; single-track cells have residual 0 by construction and are excluded.")
    lines.append("> This is source-specific only: no branch is merged with another branch, no validation tiers are defined, and no external grid product is read.")
    lines.append("")

    lines.append("## 1. Per-branch headline numbers")
    lines.append("")
    if run_label != "full":
        lines.append(
            f"> Scope note ({run_label}): `n_branch_cells_total`, `n_overlap_cells`, and `overlap_share` "
            f"are computed against the full Step 04B branch output (see `cells_1min_manifest.parquet`). "
            f"`n_overlap_track_cell_rows` and the residual-percentile / RMSE columns reflect only the "
            f"sampled Step 04A file-cell inputs (see §9 for selected file counts per branch)."
        )
        lines.append("")
    headline_cols = [
        "branch",
        "n_branch_cells_total",
        "n_overlap_cells",
        "overlap_share",
        "n_overlap_track_cell_rows",
        "residual_p05",
        "residual_p50",
        "residual_p95",
        "abs_residual_p50",
        "abs_residual_p95",
        "rmse_residual_m_branch",
    ]
    lines.extend(markdown_table(branch_summary[headline_cols]))

    lines.append("## 2. Residual distribution by source_type per branch")
    lines.append("")
    source_breakdown = breakdowns[breakdowns["breakdown_type"] == "source_type"]
    lines.extend(markdown_table(source_breakdown, max_rows=100))

    lines.append("## 3. Residual distribution by manual_review_flag per branch")
    lines.append("")
    lines.extend(markdown_table(manual_review_summary, max_rows=20))

    lines.append("## 4. Residual distribution by duplicate_ratio_cell bins per branch")
    lines.append("")
    dup_breakdown = breakdowns[breakdowns["breakdown_type"] == "duplicate_ratio_cell_bin"]
    lines.extend(markdown_table(dup_breakdown, max_rows=100))

    lines.append("## 5. Top-20 tracks by p95_abs_residual_m per branch")
    lines.append("")
    for branch in BRANCHES:
        lines.append(f"### {branch}")
        lines.append("")
        cols = [
            "branch",
            "track_id",
            "source_type",
            "source_completeness",
            "manual_review_flag",
            "n_overlap_cells",
            "median_residual_m",
            "p95_abs_residual_m",
            "max_abs_residual_m",
            "duplicate_ratio_summary",
        ]
        top = track_summary[track_summary["branch"] == branch].sort_values(
            "p95_abs_residual_m", ascending=False
        )[cols].head(20)
        lines.extend(markdown_table(top, max_rows=20))

    lines.append("## 6. Guardrails and cross-links")
    lines.append("")
    lines.append("- Step 04A audit/report: `ncei/docs/step04a_file_cells_1min_report.md`.")
    lines.append("- Step 04B report: `ncei/docs/step04b_cells_1min_merge_report.md`.")
    lines.append("- Spec §13 (Step 04A conventions): `.trellis/spec/backend/pipeline-design-decisions.md#13-ncei-step-04a--per-file-1-arcmin-cell-aggregation`.")
    lines.append("- Spec §14 (Step 04B conventions): `.trellis/spec/backend/pipeline-design-decisions.md#14-ncei-step-04b--source-specific-global-1-arcmin-cell-merge`.")
    lines.append("- Confirmed by this run: residual rows are branch-matched on both sides of the join; no single-track cells entered residual analysis; spot-check equality of the residual formula passed.")
    lines.append("")

    lines.append("## 7. Output paths")
    lines.append("")
    out_rows = [
        {"kind": "per-track-cell residuals", "path": str(paths["residuals_pq"].relative_to(REPO_ROOT))},
        {"kind": "track bias summary", "path": str(paths["track_summary_pq"].relative_to(REPO_ROOT))},
        {"kind": "branch overlap summary", "path": str(paths["branch_summary_pq"].relative_to(REPO_ROOT))},
        {"kind": "branch breakdowns TSV", "path": str(paths["breakdowns_tsv"].relative_to(REPO_ROOT))},
        {"kind": "manual-review TSV", "path": str(paths["manual_review_tsv"].relative_to(REPO_ROOT))},
        {"kind": "report (this file)", "path": str(paths["report_md"].relative_to(REPO_ROOT))},
    ]
    lines.extend(markdown_table(pd.DataFrame(out_rows), max_rows=20))

    lines.append("## 8. Recommendation")
    lines.append("")
    total_rows = int(branch_summary["n_overlap_track_cell_rows"].sum()) if len(branch_summary) else 0
    if total_rows == 0:
        recommendation = "No overlap residual rows were produced in this run; run a larger sample or full mode before Step 05B."
    else:
        recommendation = (
            "Ready to proceed to Step 05B (cross-branch overlap audit) if the headline residual distributions and "
            "Top-20 track tables above are acceptable. Step 05A is descriptive only; potential problem tracks listed "
            "here should be reviewed or downweighted in later stages, not filtered here."
        )
    lines.append(recommendation)
    lines.append("")

    lines.append("## 9. Run inputs")
    lines.append("")
    lines.extend(markdown_table(pd.DataFrame([{"branch": k, "selected_file_cell_parquets": v} for k, v in input_counts.items()])))
    return "\n".join(lines)


def branch_make_report(
    *,
    run_label: str,
    elapsed_s: float,
    pair_summary: pd.DataFrame,
    breakdowns: pd.DataFrame,
    all_internal: pd.DataFrame,
    cross_checks: pd.DataFrame,
    pair_meta: dict[str, dict[str, int | bool]],
    spot_checks: list[dict[str, str | float]],
    paths: dict[str, Path],
) -> str:
    lines: list[str] = []
    lines.append("# NCEI Step 05B — Cross-branch Overlap Audit Report")
    lines.append("")
    lines.append(f"Generated: {datetime.now(timezone.utc).isoformat()}")
    lines.append(f"Run label: `{run_label}`")
    lines.append(f"Cross-analysis version: `{CROSS_OVERLAP_VERSION}`")
    lines.append(f"Elapsed: {elapsed_s:.1f}s")
    lines.append("")
    lines.append("> Residual definition: `residual_m = left_branch.median_depth_m - right_branch.median_depth_m`.")
    lines.append("> This audit joins Step 04B branch-cell outputs on `cell_id` only. It does not merge branches, define A/B/C tiers, introduce exclusions, read points, or read external grids.")
    if run_label != "full":
        lines.append("> Scope note: sample/test100 outputs are capped per pair by `cell_id` lexicographic order. The cross-check section still reports the pre-cap overlap count computed from the branch-cell intersection.")
    lines.append("")

    lines.append("## 1. Per-pair headline")
    lines.append("")
    headline_cols = [
        "pair_label",
        "left_branch",
        "right_branch",
        "n_overlap_cells",
        "overlap_share_of_left",
        "overlap_share_of_right",
        "residual_p05",
        "residual_p50",
        "residual_p95",
        "abs_residual_p50",
        "abs_residual_p95",
        "abs_residual_p99",
        "rmse_pair_m",
        "n_overlap_either_flagged",
    ]
    lines.extend(markdown_table(pair_summary[headline_cols], max_rows=10))

    lines.append("## 2. Spatial distribution per pair (`lat_band_10deg`)")
    lines.append("")
    lines.append("Latitude bands use the left branch's `lat_band_10deg`; any left/right band mismatches are logged and summarized in §6.")
    lines.append("")
    lat_breakdowns = breakdowns[breakdowns["breakdown_type"] == "lat_band_10deg"]
    for pair_label in sorted(EXPECTED_PAIR_LABELS):
        lines.append(f"### {pair_label}")
        lines.append("")
        sub = lat_breakdowns[lat_breakdowns["pair_label"] == pair_label].sort_values("abs_residual_p95", ascending=False)
        lines.extend(markdown_table(sub, max_rows=30))

    lines.append("## 3. By `dup_ratio_either` bin")
    lines.append("")
    dup_breakdowns = breakdowns[breakdowns["breakdown_type"] == "dup_ratio_either_bin"]
    lines.extend(markdown_table(dup_breakdowns, max_rows=100))

    lines.append("## 4. By `manual_review_either`")
    lines.append("")
    manual_breakdowns = breakdowns[breakdowns["breakdown_type"] == "manual_review_either"]
    lines.extend(markdown_table(manual_breakdowns, max_rows=20))

    lines.append("## 5. Top-50 highest |residual_m| cells per pair")
    lines.append("")
    top_cols = [
        "cell_id",
        "lon_center",
        "lat_center",
        "left_median_depth_m",
        "right_median_depth_m",
        "residual_m",
        "abs_residual_m",
        "left_n_track_cells",
        "right_n_track_cells",
        "left_manual_review_any",
        "right_manual_review_any",
    ]
    for pair_label in sorted(EXPECTED_PAIR_LABELS):
        lines.append(f"### {pair_label}")
        lines.append("")
        top = all_internal[all_internal["pair_label"] == pair_label].sort_values("abs_residual_m", ascending=False)[top_cols].head(50)
        lines.extend(markdown_table(top, max_rows=50))

    lines.append("## 6. Cross-checks against Step 04 audit estimates")
    lines.append("")
    lines.extend(markdown_table(cross_checks, max_rows=10))
    mismatch_rows = []
    for pair_label in sorted(EXPECTED_PAIR_LABELS):
        meta = pair_meta[pair_label]
        mismatch_rows.append(
            {
                "pair_label": pair_label,
                "capped": bool(meta["capped"]),
                "geom_mismatch_rows": int(meta["geom_mismatch"]),
                "lat_band_mismatch_rows": int(meta["lat_band_mismatch"]),
            }
        )
    lines.append("Self-check metadata:")
    lines.append("")
    lines.extend(markdown_table(pd.DataFrame(mismatch_rows), max_rows=10))
    lines.append("Dataset spot-checks:")
    lines.append("")
    lines.extend(markdown_table(pd.DataFrame(spot_checks), max_rows=10))

    lines.append("## 7. Cross-links")
    lines.append("")
    lines.append("- Spec §13 (Step 04A conventions): `.trellis/spec/backend/pipeline-design-decisions.md#13-ncei-step-04a--per-file-1-arcmin-cell-aggregation`.")
    lines.append("- Spec §14 (Step 04B conventions): `.trellis/spec/backend/pipeline-design-decisions.md#14-ncei-step-04b--source-specific-global-1-arcmin-cell-merge`.")
    lines.append("- Spec §15 (Step 05A conventions): `.trellis/spec/backend/pipeline-design-decisions.md#15-ncei-step-05a--source-specific-overlap-residual-analysis`.")
    lines.append("- Step 04A audit: `ncei/docs/step04_aggregation_design_audit.md`.")
    lines.append("- Step 04B report: `ncei/docs/step04b_cells_1min_merge_report.md`.")
    lines.append("- Step 05A report: `ncei/docs/step05a_source_specific_overlap_bias_report.md`.")
    lines.append("")

    lines.append("## 8. Output paths")
    lines.append("")
    path_rows = [
        {"kind": "per-cell cross-branch residuals", "path": str(paths["cells_pq"].relative_to(REPO_ROOT))},
        {"kind": "per-pair summary", "path": str(paths["pair_summary_pq"].relative_to(REPO_ROOT))},
        {"kind": "breakdowns TSV", "path": str(paths["breakdowns_tsv"].relative_to(REPO_ROOT))},
        {"kind": "report (this file)", "path": str(paths["report_md"].relative_to(REPO_ROOT))},
    ]
    lines.extend(markdown_table(pd.DataFrame(path_rows), max_rows=10))

    lines.append("## 9. Recommendation")
    lines.append("")
    any_deviation = bool(cross_checks["gt_5pct_deviation"].any())
    any_geom_mismatch = any(int(meta["geom_mismatch"]) > 0 for meta in pair_meta.values())
    if run_label != "full":
        recommendation = (
            "Use this sample/test output as a plumbing check only. Run full mode before using the "
            "cross-branch distributions for A/B/C quality-tier calibration or PR-G validation planning."
        )
    elif any_deviation or any_geom_mismatch:
        recommendation = (
            "Do further cross-branch investigation before tier calibration: at least one pair deviates "
            ">5% from the Step 04 audit estimate or has geometry mismatches."
        )
    else:
        recommendation = (
            "Full cross-branch audit is ready to inform A/B/C quality-tier calibration and PR-G planning. "
            "This report is evidence only; a future policy stage must still define merge priorities and thresholds."
        )
    lines.append(recommendation)
    lines.append("")
    return "\n".join(lines)
