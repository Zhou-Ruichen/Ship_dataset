"""Render the file cells processing report."""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

import pandas as pd


def write_report(
    report_path: Path,
    manifest_df: pd.DataFrame,
    run_label: str,
    cell_size: str,
    elapsed_s: float,
    logger: logging.Logger,
 *, cell_sizes):
    n_ok = int((manifest_df["status"] == "ok").sum())
    n_skip = int((manifest_df["status"] == "skipped_exists").sum())
    n_err = int((manifest_df["status"] == "error").sum())

    ok = manifest_df[manifest_df["status"] == "ok"]
    total_rows_read = int(ok["rows_read"].sum()) if len(ok) > 0 else 0
    total_rows_used = int(ok["rows_used"].sum()) if len(ok) > 0 else 0
    total_cells = int(ok["n_cells"].sum()) if len(ok) > 0 else 0
    total_points = int(ok["n_points_total"].sum()) if len(ok) > 0 else 0

    cell_deg = cell_sizes[cell_size]

    lines = [
        f"# File Cells Report — {run_label} ({cell_size})",
        f"",
        f"Generated: {datetime.now().isoformat()}",
        f"",
        f"## Summary",
        f"",
        f"| Metric | Value |",
        f"|--------|-------|",
        f"| Cell size | {cell_size} ({cell_deg:.6f} deg) |",
        f"| Files processed | {n_ok} ok, {n_skip} skipped, {n_err} errors |",
        f"| Total rows read | {total_rows_read:,} |",
        f"| Total qc_pass rows used | {total_rows_used:,} |",
        f"| Total file-cell rows | {total_cells:,} |",
        f"| Total points in cells | {total_points:,} |",
        f"| Elapsed | {elapsed_s:.1f}s |",
        f"",
    ]

    if len(ok) > 0:
        lines.append(f"## Per-file cell count distribution")
        lines.append(f"")
        lines.append(f"| Stat | Value |")
        lines.append(f"|------|-------|")
        lines.append(f"| Min cells per file | {int(ok['n_cells'].min()):,} |")
        lines.append(f"| Max cells per file | {int(ok['n_cells'].max()):,} |")
        lines.append(f"| Mean cells per file | {ok['n_cells'].mean():.1f} |")
        lines.append(f"| Median cells per file | {ok['n_cells'].median():.1f} |")
        lines.append(f"")

        lines.append(f"## n_points per cell distribution (across all files)")
        lines.append(f"")
        all_npts_min = int(ok["n_points_min"].min())
        all_npts_max = int(ok["n_points_max"].max())
        all_npts_mean = float(ok["n_points_mean"].mean())
        lines.append(f"| Stat | Value |")
        lines.append(f"|------|-------|")
        lines.append(f"| Min n_points (per cell) | {all_npts_min:,} |")
        lines.append(f"| Max n_points (per cell) | {all_npts_max:,} |")
        lines.append(f"| Mean n_points (per cell, avg of file means) | {all_npts_mean:.1f} |")
        lines.append(f"")

        lines.append(f"## Depth statistics range")
        lines.append(f"")
        lines.append(f"| Stat | Value |")
        lines.append(f"|------|-------|")
        lines.append(f"| median_depth min | {float(ok['median_depth_min'].min()):.1f} m |")
        lines.append(f"| median_depth max | {float(ok['median_depth_max'].max()):.1f} m |")
        lines.append(f"")

    content = "\n".join(lines)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(content, encoding="utf-8")
    logger.info(f"Report written to {report_path}")
