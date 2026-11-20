"""Render the merge cells processing report."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from _common.script_utils import markdown_table

from .run_labels import suffix_for_run


def percentile_row(branch: str, s: pd.Series, name: str) -> dict:
    q = s.quantile([0.0, 0.25, 0.5, 0.75, 0.9, 0.99, 1.0]) if len(s) else pd.Series([np.nan] * 7)
    return {
        "branch": branch,
        "metric": name,
        "p0": float(q.iloc[0]),
        "p25": float(q.iloc[1]),
        "p50": float(q.iloc[2]),
        "p75": float(q.iloc[3]),
        "p90": float(q.iloc[4]),
        "p99": float(q.iloc[5]),
        "max": float(q.iloc[6]),
    }


def make_report(
    *,
    run_label: str,
    manifest_df: pd.DataFrame,
    branch_outputs: dict[str, pd.DataFrame],
    input_counts: dict[str, int],
    output_dirs: dict[str, Path],
    reason_col: str | None,
    elapsed_s: float,
    docs_dir,
    fallback_review_reason,
    manifest_dir,
    merge_version,
    repo_root,
) -> str:
    lines: list[str] = []
    lines.append("# NCEI Step 04B — Branch-specific 1-arcmin Cell Merge Report")
    lines.append("")
    lines.append(f"Generated: {datetime.now(timezone.utc).isoformat()}")
    lines.append(f"Run label: `{run_label}`")
    lines.append(f"Merge version: `{merge_version}`")
    lines.append("Cell size: 1 arc-minute (1/60°)")
    lines.append(f"Elapsed: {elapsed_s:.1f}s")
    lines.append("")
    lines.append("> Depth merge rule: `median_depth_m = median(per_file_cell.median_depth_m)`. ")
    lines.append("> This is a median of per-track/per-file cell medians, not a pooled-point median and not weighted by `n_points_pass`.")
    lines.append("")
    lines.append("> Duplicate convention: `n_unique_triples_total` is the sum of Step 04A per-file-cell `n_unique_triples`. ")
    lines.append("> This intentionally over-counts exact triples duplicated across different files/tracks; per-file-cell exact-float dedup remains the authoritative production dedup level for now.")
    lines.append("")

    lines.append("## 1. Per-branch input and output totals")
    lines.append("")
    totals = manifest_df.copy()
    totals.insert(1, "input_file_cells", totals["branch"].map(input_counts).astype("int64"))
    lines.extend(markdown_table(totals))

    lines.append("## 2. n_track_cells percentiles per merged cell")
    lines.append("")
    rows = []
    for branch, df in branch_outputs.items():
        rows.append(percentile_row(branch, df["n_track_cells"], "n_track_cells"))
    lines.extend(markdown_table(pd.DataFrame(rows)))

    lines.append("## 3. Depth distribution (`median_depth_m`) per branch")
    lines.append("")
    rows = []
    for branch, df in branch_outputs.items():
        rows.append(percentile_row(branch, df["median_depth_m"], "median_depth_m"))
    lines.extend(markdown_table(pd.DataFrame(rows)))

    lines.append("## 4. Top cells by n_track_cells (multi-source hotspots)")
    lines.append("")
    for branch, df in branch_outputs.items():
        lines.append(f"### {branch}")
        lines.append("")
        cols = ["cell_id", "lon_center", "lat_center", "n_track_cells", "n_tracks", "median_depth_m", "n_points_pass_total", "manual_review_any"]
        top = df.sort_values(["n_track_cells", "n_points_pass_total"], ascending=False)[cols].head(10)
        lines.extend(markdown_table(top))

    lines.append("## 5. Top cells by duplicate_ratio_cell")
    lines.append("")
    for branch, df in branch_outputs.items():
        lines.append(f"### {branch}")
        lines.append("")
        cols = ["cell_id", "lon_center", "lat_center", "duplicate_ratio_cell", "n_track_cells", "n_points_pass_total", "n_unique_triples_total"]
        top = df.sort_values("duplicate_ratio_cell", ascending=False)[cols].head(10)
        lines.extend(markdown_table(top))

    lines.append("## 6. Manual-review summary")
    lines.append("")
    lines.append(
        "Reason source: "
        + (f"per-file-cell column `{reason_col}`" if reason_col else f"fallback constant `{fallback_review_reason}`")
    )
    lines.append("")
    rows = []
    for branch, df in branch_outputs.items():
        rows.append(
            {
                "branch": branch,
                "cells": len(df),
                "manual_review_cells": int(df["manual_review_any"].sum()),
                "manual_review_cell_share": float(df["manual_review_any"].mean()) if len(df) else np.nan,
                "manual_review_unique_triples": int(df["manual_review_unique_triples"].sum()),
                "manual_review_unique_triples_share_of_branch": (
                    float(df["manual_review_unique_triples"].sum() / df["n_unique_triples_total"].sum())
                    if df["n_unique_triples_total"].sum() else np.nan
                ),
            }
        )
    lines.extend(markdown_table(pd.DataFrame(rows)))

    lines.append("## 7. Source / completeness / instrument row-count totals")
    lines.append("")
    count_cols = [
        "n_source_ncei_nc",
        "n_source_ncei_xyz",
        "n_source_mrar_zhoushuai",
        "n_completeness_nc_xyz_intersect",
        "n_completeness_xyz_only",
        "n_completeness_nc_only",
        "n_instrument_singlebeam",
        "n_instrument_multibeam",
    ]
    rows = []
    for branch, df in branch_outputs.items():
        row = {"branch": branch}
        for col in count_cols:
            row[col] = int(df[col].sum())
        rows.append(row)
    lines.extend(markdown_table(pd.DataFrame(rows)))

    lines.append("## 8. Output paths")
    lines.append("")
    path_rows = [
        {"kind": "top-level manifest", "path": str((manifest_dir / f"cells_1min_manifest{suffix_for_run(run_label)}.parquet").relative_to(repo_root))},
        {"kind": "report (this file)", "path": str((docs_dir / f"step04b_cells_1min_merge_report{suffix_for_run(run_label)}.md").relative_to(repo_root))},
    ]
    for branch, out_dir in output_dirs.items():
        path_rows.append({"kind": f"{branch} cells dataset", "path": str(out_dir.relative_to(repo_root))})
    lines.extend(markdown_table(pd.DataFrame(path_rows)))

    lines.append("## 9. Guardrails confirmed")
    lines.append("")
    lines.append("- No cross-branch merge: each branch was read, grouped, and written independently; `branch` remains a partition key.")
    lines.append("- No A/B/C quality tiers were defined.")
    lines.append("- `manual_review_any` is informational only; no cell was dropped because of it.")
    lines.append("- `median_depth_m` is the median of Step 04A per-file-cell medians.")
    lines.append("- `n_unique_triples_total` is present/non-null on all loaded Step 04A rows.")
    lines.append("")
    lines.append("## 10. References")
    lines.append("")
    lines.append("- Step 04A implementation: `ncei/trackline/file_cells.py` (`AGGREGATION_VERSION`).")
    lines.append("- Step 04A run report: `ncei/docs/step04a_file_cells_1min_report.md`.")
    lines.append("- Step 04A/04B design audit: `ncei/docs/step04_aggregation_design_audit.md`.")
    lines.append("- Spec §13 (NCEI Step 04A per-file 1-arcmin cell aggregation): `.trellis/spec/backend/pipeline-design-decisions.md`.")
    lines.append("")
    return "\n".join(lines)
