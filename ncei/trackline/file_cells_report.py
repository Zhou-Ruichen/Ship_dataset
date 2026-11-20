"""Render the file cells processing report."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from _common.script_utils import markdown_table


def make_report(
    *,
    manifest_df: pd.DataFrame,
    run_label: str,
    elapsed_s: float,
    n_processed: int,
    n_errors: int,
    paths: dict[str, Path],
    workload_expected: dict[str, int],
    workload_observed: dict[str, int],
    aggregation_version,
    out_mb_dir,
    out_reg_dir,
    out_sb_dir,
    repo_root,
) -> str:
    lines: list[str] = []
    lines.append("# NCEI Step 04A — Per-file 1-arcmin Cell Aggregation Report")
    lines.append("")
    lines.append(f"Generated: {datetime.now(timezone.utc).isoformat()}")
    lines.append(f"Run label: `{run_label}`")
    lines.append(f"Aggregation version: `{aggregation_version}`")
    lines.append(f"Cell size: 1 arc-minute (1/60°)")
    lines.append(f"Elapsed: {elapsed_s:.1f}s")
    lines.append(f"Inputs processed: {n_processed:,}")
    lines.append(f"Errors: {n_errors:,}")
    lines.append("")

    # ---- branch totals ----
    lines.append("## 1. Per-branch totals")
    lines.append("")
    if len(manifest_df):
        roll = (
            manifest_df.groupby("branch")
            .agg(
                files=("track_id", "size"),
                cells=("n_cells", "sum"),
                pass_points=("n_points_pass_total", "sum"),
                unique_triples=("n_unique_triples_total", "sum"),
                avg_runtime_s=("runtime_seconds", "mean"),
                manual_review=("manual_review_flag", "sum"),
            )
            .reset_index()
        )
        roll["overall_dup_ratio"] = np.where(
            roll["pass_points"] > 0,
            1.0 - roll["unique_triples"] / roll["pass_points"],
            0.0,
        )
        lines.extend(markdown_table(roll))
    else:
        lines.append("_No inputs processed._")
        lines.append("")

    # ---- expected vs observed (sample-/test100-aware) ----
    lines.append("## 2. Expected vs observed workload per branch")
    lines.append("")
    rows = []
    for br in ("singlebeam", "multibeam_ncei", "regional_mrar"):
        rows.append(
            {
                "branch": br,
                "expected": workload_expected.get(br, 0),
                "observed": workload_observed.get(br, 0),
                "ok": workload_expected.get(br, 0) == workload_observed.get(br, 0),
            }
        )
    lines.extend(markdown_table(pd.DataFrame(rows)))

    # ---- dup_ratio distribution per branch ----
    lines.append("## 3. duplicate_ratio_overall distribution per branch")
    lines.append("")
    if len(manifest_df):
        rows = []
        for br, sub in manifest_df.groupby("branch"):
            q = sub["duplicate_ratio_overall"].quantile([0.0, 0.25, 0.5, 0.75, 0.9, 0.99, 1.0])
            rows.append(
                {
                    "branch": br,
                    "files": int(len(sub)),
                    "p0": float(q.iloc[0]),
                    "p25": float(q.iloc[1]),
                    "p50": float(q.iloc[2]),
                    "p75": float(q.iloc[3]),
                    "p90": float(q.iloc[4]),
                    "p99": float(q.iloc[5]),
                    "max": float(q.iloc[6]),
                }
            )
        lines.extend(markdown_table(pd.DataFrame(rows)))
    else:
        lines.append("_No inputs processed._")
        lines.append("")

    # ---- manual_review_flag summary ----
    lines.append("## 4. manual_review_flag tracks (informational; not excluded)")
    lines.append("")
    if len(manifest_df):
        flagged = manifest_df[manifest_df["manual_review_flag"]].sort_values(
            ["branch", "track_id"]
        )
        lines.append(f"Total flagged: {len(flagged):,}")
        lines.append("")
        if len(flagged):
            lines.extend(
                markdown_table(
                    flagged[
                        [
                            "track_id",
                            "branch",
                            "source_type",
                            "n_cells",
                            "n_points_pass_total",
                            "duplicate_ratio_overall",
                        ]
                    ]
                )
            )
    else:
        lines.append("_No inputs processed._")
        lines.append("")

    # ---- top dup_ratio cases per branch ----
    lines.append("## 5. Highest duplicate_ratio_overall files per branch (top 10)")
    lines.append("")
    if len(manifest_df):
        for br, sub in manifest_df.groupby("branch"):
            lines.append(f"### {br}")
            lines.append("")
            top = sub.sort_values("duplicate_ratio_overall", ascending=False).head(10)
            lines.extend(
                markdown_table(
                    top[
                        [
                            "track_id",
                            "n_cells",
                            "n_points_pass_total",
                            "n_unique_triples_total",
                            "duplicate_ratio_overall",
                        ]
                    ]
                )
            )

    # ---- output paths ----
    lines.append("## 6. Output paths")
    lines.append("")
    path_rows = [
        {"kind": "manifest (parquet)", "path": str(paths["manifest_pq"].relative_to(repo_root))},
        {"kind": "manifest (tsv)", "path": str(paths["manifest_tsv"].relative_to(repo_root))},
        {"kind": "report (this file)", "path": str(paths["report_md"].relative_to(repo_root))},
        {"kind": "singlebeam file_cells dir", "path": str(out_sb_dir.relative_to(repo_root))},
        {"kind": "multibeam_ncei file_cells dir", "path": str(out_mb_dir.relative_to(repo_root))},
        {"kind": "regional_mrar file_cells dir", "path": str(out_reg_dir.relative_to(repo_root))},
    ]
    lines.extend(markdown_table(pd.DataFrame(path_rows)))

    # ---- cross-link ----
    lines.append("## 7. References")
    lines.append("")
    lines.append("- Design audit: `ncei/docs/step04_aggregation_design_audit.md`")
    lines.append("- Step 03A output: `ncei/manifests/bathymetry_entry_manifest.parquet`")
    lines.append("- Step 03B supplement: `ncei/manifests/bathymetry_entry_manifest_supplementary.parquet`")
    lines.append(
        "- Duplicate-triple convention: `pd.DataFrame({'lon','lat','depth'}).duplicated(keep='first')` "
        "with exact float equality — same as `06_supplementary_quality_check.py` Check B."
    )
    lines.append("")
    return "\n".join(lines)
