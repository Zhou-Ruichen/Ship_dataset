"""Render the overlap processing report."""

from __future__ import annotations

import logging
import os
from datetime import datetime
from pathlib import Path

import pandas as pd


def write_report(
    report_path: Path,
    residuals: pd.DataFrame,
    file_bias: pd.DataFrame,
    cruise_bias: pd.DataFrame,
    subzip_bias: pd.DataFrame,
    suspicious_files: pd.DataFrame,
    suspicious_cruises: pd.DataFrame,
    suspicious_cells: pd.DataFrame,
    n_fc_files: int,
    n_total_fc_rows: int,
    n_overlap_fc_rows: int,
    n_overlap_cells: int,
    n_multi_cruise_cells: int,
    n_read_errors: int,
    run_label: str,
    cell_size: str,
    elapsed_s: float,
    logger: logging.Logger,
 *, cell_sizes, suspicious_abs_median_thresh, suspicious_abs_p95_thresh, suspicious_cell_iqr_thresh, suspicious_cell_max_abs_thresh, suspicious_cell_range_thresh, suspicious_file_min_overlap, suspicious_mad_thresh, suspicious_rmse_thresh):
    lines = [
        f"# Overlap Bias Analysis Report — {run_label} ({cell_size})",
        f"",
        f"Generated: {datetime.now().isoformat()}",
        f"",
        f"## Summary",
        f"",
        f"| Metric | Value |",
        f"|--------|-------|",
        f"| Cell size | {cell_size} ({cell_sizes[cell_size]:.6f} deg) |",
        f"| Input file-cell files | {n_fc_files} |",
        f"| Input file-cell rows | {n_total_fc_rows:,} |",
        f"| Read errors | {n_read_errors} |",
        f"| Overlap file-cell rows | {n_overlap_fc_rows:,} |",
        f"| Overlap cells | {n_overlap_cells:,} |",
        f"| Multi-cruise overlap cells | {n_multi_cruise_cells:,} |",
        f"| Elapsed | {elapsed_s:.1f}s |",
        f"| Backend | pandas |",
        f"",
    ]

    if len(residuals) > 0:
        rd = residuals["residual_depth_m"]
        lines.append(f"## Residual depth statistics (all overlap file-cells)")
        lines.append(f"")
        lines.append(f"| Stat | Value |")
        lines.append(f"|------|-------|")
        lines.append(f"| count | {len(rd):,} |")
        lines.append(f"| min | {float(rd.min()):.4f} m |")
        lines.append(f"| p05 | {float(rd.quantile(0.05)):.4f} m |")
        lines.append(f"| p25 | {float(rd.quantile(0.25)):.4f} m |")
        lines.append(f"| median | {float(rd.median()):.4f} m |")
        lines.append(f"| p75 | {float(rd.quantile(0.75)):.4f} m |")
        lines.append(f"| p95 | {float(rd.quantile(0.95)):.4f} m |")
        lines.append(f"| max | {float(rd.max()):.4f} m |")
        lines.append(f"| mean | {float(rd.mean()):.4f} m |")
        lines.append(f"| std | {float(rd.std()):.4f} m |")
        mad = (rd - rd.median()).abs().median()
        lines.append(f"| MAD | {mad:.4f} m |")
        lines.append(f"")

        # Check residual_elev ≈ -residual_depth
        re = residuals["residual_elev_m"]
        diff = (re + rd).abs()
        max_diff = float(diff.max())
        mean_diff = float(diff.mean())
        lines.append(f"## Residual consistency check")
        lines.append(f"")
        lines.append(f"| Check | Result |")
        lines.append(f"|-------|--------|")
        lines.append(f"| residual_elev_m + residual_depth_m | should ≈ 0 |")
        lines.append(f"| max |diff| | {max_diff:.6e} |")
        lines.append(f"| mean |diff| | {mean_diff:.6e} |")
        lines.append(f"| Consistent? | {'YES' if max_diff < 1e-6 else 'NO — INVESTIGATE'} |")
        lines.append(f"")

    if len(file_bias) > 0:
        lines.append(f"## File bias summary")
        lines.append(f"")
        lines.append(f"| Stat | Value |")
        lines.append(f"|------|-------|")
        lines.append(f"| Total files with overlap | {len(file_bias):,} |")
        lines.append(f"| Suspicious files | {len(suspicious_files):,} |")
        lines.append(f"")
        if len(file_bias) >= 5:
            lines.append(f"### Top 10 files by |median residual|")
            lines.append(f"")
            top = file_bias.nlargest(10, "abs_residual_depth_m_median")
            lines.append(f"| file_id | n_overlap | median_res | mad | rmse | p95_abs |")
            lines.append(f"|---------|-----------|------------|-----|------|---------|")
            for _, r in top.iterrows():
                fid = r["file_id"][:50] + "..." if len(str(r["file_id"])) > 50 else r["file_id"]
                lines.append(
                    f"| {fid} | {int(r['n_overlap_file_cells'])} | "
                    f"{r['residual_depth_m_median']:.2f} | "
                    f"{r['residual_depth_m_mad']:.2f} | "
                    f"{r['residual_depth_m_rmse']:.2f} | "
                    f"{r['abs_residual_depth_m_p95']:.2f} |"
                )
            lines.append(f"")

    if len(cruise_bias) > 0:
        lines.append(f"## Cruise bias summary")
        lines.append(f"")
        lines.append(f"| Stat | Value |")
        lines.append(f"|------|-------|")
        lines.append(f"| Total cruises with overlap | {len(cruise_bias):,} |")
        lines.append(f"| Suspicious cruises | {len(suspicious_cruises):,} |")
        lines.append(f"")
        if len(cruise_bias) >= 5:
            lines.append(f"### Top 10 cruises by |median residual|")
            lines.append(f"")
            top = cruise_bias.nlargest(10, "abs_residual_depth_m_median")
            lines.append(f"| cruise_id_guess | n_overlap | median_res | mad | rmse | p95_abs |")
            lines.append(f"|------------------|-----------|------------|-----|------|---------|")
            for _, r in top.iterrows():
                cid = str(r["cruise_id_guess"])[:40]
                lines.append(
                    f"| {cid} | {int(r['n_overlap_file_cells'])} | "
                    f"{r['residual_depth_m_median']:.2f} | "
                    f"{r['residual_depth_m_mad']:.2f} | "
                    f"{r['residual_depth_m_rmse']:.2f} | "
                    f"{r['abs_residual_depth_m_p95']:.2f} |"
                )
            lines.append(f"")

    if len(subzip_bias) > 0:
        lines.append(f"## Subzip bias summary")
        lines.append(f"")
        lines.append(f"| Stat | Value |")
        lines.append(f"|------|-------|")
        lines.append(f"| Total subzips with overlap | {len(subzip_bias):,} |")
        lines.append(f"")

    lines.append(f"## Suspicious counts")
    lines.append(f"")
    lines.append(f"| Category | Count |")
    lines.append(f"|----------|-------|")
    lines.append(f"| Suspicious files | {len(suspicious_files):,} |")
    lines.append(f"| Suspicious cruises | {len(suspicious_cruises):,} |")
    lines.append(f"| Suspicious cells | {len(suspicious_cells):,} |")
    lines.append(f"")

    lines.append(f"## Thresholds used (diagnostic only — no data removed)")
    lines.append(f"")
    lines.append(f"| Threshold | Value |")
    lines.append(f"|-----------|-------|")
    lines.append(f"| min overlap file-cells (file/cruise) | {suspicious_file_min_overlap} |")
    lines.append(f"| |median residual| (file/cruise) | {suspicious_abs_median_thresh} m |")
    lines.append(f"| MAD (file/cruise) | {suspicious_mad_thresh} m |")
    lines.append(f"| RMSE (file/cruise) | {suspicious_rmse_thresh} m |")
    lines.append(f"| |residual| p95 (file/cruise) | {suspicious_abs_p95_thresh} m |")
    lines.append(f"| cell residual range | {suspicious_cell_range_thresh} m |")
    lines.append(f"| cell residual IQR | {suspicious_cell_iqr_thresh} m |")
    lines.append(f"| cell max |residual| | {suspicious_cell_max_abs_thresh} m |")
    lines.append(f"")

    content = "\n".join(lines)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = report_path.with_suffix(".md.tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, report_path)
    logger.info(f"Report written to {report_path}")
