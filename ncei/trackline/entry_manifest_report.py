"""Render the entry manifest processing report."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from _common.script_utils import markdown_table

from .point_qc import CHECK_VERSION


def make_report(
    entry_df: pd.DataFrame,
    run_label: str,
    elapsed_s: float,
    n_processed: int,
    n_errors: int,
    paths: dict[str, Path],
    *,
    derived_mb_chk,
    derived_reg_chk,
    derived_sb_chk,
    expected_skip_count,
    expected_supplementary_count,
    repo_root,
) -> str:
    lines: list[str] = []
    lines.append("# NCEI Step 03A — Point Quality Check Report")
    lines.append("")
    lines.append(f"Generated: {datetime.now(timezone.utc).isoformat()}")
    lines.append(f"Run label: `{run_label}`")
    lines.append(f"Check version: `{CHECK_VERSION}`")
    lines.append(f"Elapsed: {elapsed_s:.1f}s")
    lines.append(f"Entries in manifest: {len(entry_df):,}")
    lines.append(f"Entries point-checked this run: {n_processed:,}")
    lines.append(f"Errors: {n_errors:,}")
    lines.append("")

    # ------- Section 2: entry manifest rollup -----------
    lines.append("## 2. Entry manifest rollup")
    lines.append("")
    lines.append("### By source_priority")
    lines.append("")
    prio = entry_df.groupby("source_priority", dropna=False).size().reset_index(
        name="entries"
    )
    lines.extend(markdown_table(prio, max_rows=20, decimals=3))

    lines.append("### By source_type")
    lines.append("")
    st = entry_df.groupby("source_type", dropna=False).size().reset_index(name="entries")
    lines.extend(markdown_table(st, max_rows=20, decimals=3))

    lines.append("### By source_completeness")
    lines.append("")
    sc = entry_df.groupby("source_completeness", dropna=False).size().reset_index(
        name="entries"
    )
    lines.extend(markdown_table(sc, max_rows=20, decimals=3))

    lines.append("### By instrument_class_pred")
    lines.append("")
    icp = entry_df.groupby("instrument_class_pred", dropna=False).size().reset_index(
        name="entries"
    )
    lines.extend(markdown_table(icp, max_rows=20, decimals=3))

    lines.append("### By skip_reason")
    lines.append("")
    sr = (
        entry_df[entry_df["source_priority"] == "skip"]
        .groupby("skip_reason", dropna=False)
        .size()
        .reset_index(name="entries")
    )
    lines.extend(markdown_table(sr, max_rows=20, decimals=3))

    # ------- Section 3: point check rollup --------
    lines.append("## 3. Point check rollup (primary + regional)")
    lines.append("")
    work = entry_df[entry_df["source_priority"].isin(["primary", "regional"])].copy()
    # Only roll up across entries that were actually point-checked this run
    # (n_points_pass populated). In sample / test100 mode this excludes
    # entries whose n_points_in is filled from upstream manifests but were
    # never processed — preventing a misleading "full corpus denominator +
    # partial-run numerator" pass-rate.
    if "n_points_pass" in work.columns:
        processed = work[work["n_points_pass"].notna()]
    else:
        processed = work.iloc[0:0]
    rollup_cols = [
        "n_points_in",
        "n_invalid_lon",
        "n_invalid_lat",
        "n_invalid_depth_pos",
        "n_invalid_depth_max",
        "n_missing_core",
        "n_points_pass",
    ]
    total = {}
    for c in rollup_cols:
        if c in processed.columns:
            total[c] = int(
                pd.to_numeric(processed[c], errors="coerce").fillna(0).sum()
            )
        else:
            total[c] = 0
    pass_pct = (
        100.0 * total["n_points_pass"] / total["n_points_in"]
        if total["n_points_in"]
        else 0.0
    )
    summary_row = pd.DataFrame(
        [
            {
                "total_points_read": total["n_points_in"],
                "total_invalid_lon": total["n_invalid_lon"],
                "total_invalid_lat": total["n_invalid_lat"],
                "total_invalid_depth_pos": total["n_invalid_depth_pos"],
                "total_invalid_depth_max": total["n_invalid_depth_max"],
                "total_missing_core": total["n_missing_core"],
                "total_pass": total["n_points_pass"],
                "pass_rate_pct": round(pass_pct, 4),
            }
        ]
    )
    lines.extend(markdown_table(summary_row, max_rows=20, decimals=3))

    # ------- Section 4: top tracks with most failed-check points -------
    lines.append("## 4. Top tracks with most failed-check points (per priority bucket)")
    lines.append("")
    # Same filter as Section 3: only rank entries actually processed this
    # run. Otherwise sample/test100 reports rank unprocessed entries first
    # (their `n_points_pass` is NA→0, so n_failed == n_points_in).
    if "n_points_in" in work.columns and len(processed):
        ranked = processed.copy()
        ranked["n_failed"] = (
            pd.to_numeric(ranked["n_points_in"], errors="coerce").fillna(0).astype(int)
            - pd.to_numeric(ranked["n_points_pass"], errors="coerce").fillna(0).astype(int)
        )
        for bucket in ("primary", "regional"):
            sub = ranked[ranked["source_priority"] == bucket].sort_values(
                "n_failed", ascending=False
            )
            if len(sub) == 0:
                continue
            lines.append(f"### {bucket}")
            lines.append("")
            preview = sub[
                ["track_id", "source_type", "n_points_in", "n_points_pass", "n_failed"]
            ].head(20)
            lines.extend(markdown_table(preview, max_rows=20, decimals=3))

    # ------- Section 5: depth anomaly flag tracks ---------
    lines.append("## 5. Depth anomaly tracks (depth_anomaly_flag = True)")
    lines.append("")
    anom = entry_df[entry_df["depth_anomaly_flag"]].copy()
    lines.append(f"Total flagged: {len(anom):,}")
    lines.append("")
    if len(anom):
        preview = anom[
            [
                "track_id",
                "source_type",
                "source_priority",
                "instrument_class_pred",
                "depth_anomaly_flag",
            ]
        ].head(30)
        lines.extend(markdown_table(preview, max_rows=20, decimals=3))

    # ------- Section 6: acceptance checks -----------
    lines.append("## 6. Acceptance checks")
    lines.append("")

    primary_intersect_count = int(
        (
            (entry_df["source_priority"] == "primary")
            & (entry_df["source_type"] == "ncei_xyz")
            & (entry_df["source_completeness"] == "nc_xyz_intersect")
        ).sum()
    )
    supplementary_count = int(
        (entry_df["source_priority"] == "supplementary").sum()
    )
    xyz_only_primary = int(
        (
            (entry_df["source_priority"] == "primary")
            & (entry_df["source_completeness"] == "xyz_only")
        ).sum()
    )
    nc_only_skip = int(
        (
            (entry_df["source_priority"] == "skip")
            & (entry_df["skip_reason"] == "no_usable_depth")
        ).sum()
    )

    ac_rows = [
        {
            "check": "primary xyz with completeness=nc_xyz_intersect (must be 0)",
            "observed": primary_intersect_count,
            "expected": 0,
            "ok": primary_intersect_count == 0,
        },
        {
            "check": "supplementary count (must be 1,850)",
            "observed": supplementary_count,
            "expected": expected_supplementary_count,
            "ok": supplementary_count == expected_supplementary_count,
        },
        {
            "check": "primary with completeness=xyz_only (must be 3,532)",
            "observed": xyz_only_primary,
            "expected": 3_532,
            "ok": xyz_only_primary == 3_532,
        },
        {
            "check": "skip with skip_reason='no_usable_depth' (must be 168)",
            "observed": nc_only_skip,
            "expected": expected_skip_count,
            "ok": nc_only_skip == expected_skip_count,
        },
    ]
    lines.extend(markdown_table(pd.DataFrame(ac_rows), max_rows=20, decimals=3))

    # ------- Section 7: path table -----------
    lines.append("## 7. Output paths")
    lines.append("")
    path_rows = [
        {
            "kind": "bathymetry entry manifest (parquet)",
            "path": str(paths["entry_pq"].relative_to(repo_root)),
        },
        {
            "kind": "bathymetry entry manifest (tsv)",
            "path": str(paths["entry_tsv"].relative_to(repo_root)),
        },
        {"kind": "report (this file)", "path": str(paths["report_md"].relative_to(repo_root))},
        {
            "kind": "primary sb points_checked dir",
            "path": str(derived_sb_chk.relative_to(repo_root)),
        },
        {
            "kind": "primary mb points_checked dir",
            "path": str(derived_mb_chk.relative_to(repo_root)),
        },
        {
            "kind": "regional M.rar points_checked dir",
            "path": str(derived_reg_chk.relative_to(repo_root)),
        },
    ]
    lines.extend(markdown_table(pd.DataFrame(path_rows), max_rows=20, decimals=3))

    return "\n".join(lines)
