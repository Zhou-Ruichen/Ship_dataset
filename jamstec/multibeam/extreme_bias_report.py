"""Render the extreme bias processing report."""

from __future__ import annotations

import logging
import os
from datetime import datetime
from pathlib import Path

import pandas as pd


def write_report(
    report_path: Path,
    file_audit: pd.DataFrame,
    cruise_audit: pd.DataFrame,
    actions_df: pd.DataFrame,
    affected_df: pd.DataFrame,
    n_candidate_files: int,
    n_candidate_cruises: int,
    n_candidate_fc_rows: int,
    run_label: str,
    elapsed_s: float,
    logger: logging.Logger,
    *,
    exclude_abs_median,
    exclude_min_overlap,
    high_variance_rmse,
    review_abs_median_high,
    review_abs_median_low,
):
    lines = [
        f"# Extreme Bias Investigation Report — {run_label} (1min)",
        f"",
        f"Generated: {datetime.now().isoformat()}",
        f"",
        f"## Summary",
        f"",
        f"| Metric | Value |",
        f"|--------|-------|",
        f"| Candidate files | {n_candidate_files} |",
        f"| Candidate cruises | {n_candidate_cruises} |",
        f"| Candidate file-cell rows | {n_candidate_fc_rows:,} |",
        f"| Elapsed | {elapsed_s:.1f}s |",
        f"| Backend | pandas |",
        f"",
    ]

    if len(actions_df) > 0:
        lines.append(f"## Recommended actions")
        lines.append(f"")
        vc = actions_df["recommended_action"].value_counts()
        for action, count in vc.items():
            lines.append(f"- {action}: {count}")
        lines.append(f"")

    if len(file_audit) > 0:
        lines.append(f"## File audit highlights")
        lines.append(f"")
        for _, r in file_audit.head(20).iterrows():
            fid = str(r["file_id"])[:60]
            lines.append(
                f"- {fid}: action={r.get('recommended_action', 'N/A')}, "
                f"other_cruise_med={r.get('residual_other_cruise_median', float('nan')):.1f}m, "
                f"other_file_med={r.get('residual_other_file_median', float('nan')):.1f}m, "
                f"n_overlap={int(r.get('n_overlap_file_cells', 0))}"
            )
        lines.append(f"")

    if len(cruise_audit) > 0:
        lines.append(f"## Cruise audit highlights")
        lines.append(f"")
        for _, r in cruise_audit.iterrows():
            cid = str(r["cruise_id_guess"])
            lines.append(
                f"- {cid}: action={r.get('recommended_action', 'N/A')}, "
                f"other_cruise_med={r.get('residual_other_cruise_median', float('nan')):.1f}m, "
                f"n_overlap={int(r.get('n_overlap_file_cells', 0))}"
            )
        lines.append(f"")

    if len(affected_df) > 0:
        lines.append(f"## Affected cells (exclude/review candidates)")
        lines.append(f"")
        lines.append(f"| candidate_type | candidate_id | n_cells_total | n_lost_all | n_retained |")
        lines.append(f"|----------------|--------------|---------------|------------|------------|")
        for _, r in affected_df.iterrows():
            cid = str(r["candidate_id"])[:50]
            lines.append(
                f"| {r['candidate_type']} | {cid} | {int(r['n_cells_total']):,} | "
                f"{int(r['n_cells_lost_all_coverage']):,} | {int(r['n_cells_retained_coverage']):,} |"
            )
        lines.append(f"")

    lines.append(f"## Thresholds")
    lines.append(f"")
    lines.append(f"| Threshold | Value |")
    lines.append(f"|-----------|-------|")
    lines.append(f"| exclude: min other-cruise overlap | {exclude_min_overlap} |")
    lines.append(f"| exclude: abs(other_cruise_median) | >= {exclude_abs_median} m |")
    lines.append(f"| review: abs(other_cruise_median) | [{review_abs_median_low}, {review_abs_median_high}) m |")
    lines.append(f"| high_variance: RMSE | >= {high_variance_rmse} m |")
    lines.append(f"")

    content = "\n".join(lines)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = report_path.with_suffix(".md.tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, report_path)
    logger.info(f"Report written to {report_path}")
