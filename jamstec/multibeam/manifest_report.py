"""Render the manifest processing report."""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

import pandas as pd


def write_audit_report(
    file_manifest: pd.DataFrame,
    subzip_manifest: pd.DataFrame,
    report_path: Path,
    logger: logging.Logger,
    is_sample: bool = False,
 *, non_ok_statuses):
    report_path.parent.mkdir(parents=True, exist_ok=True)

    dat = file_manifest[file_manifest["ext"] == ".dat"]
    lines = []
    lines.append("# Format Audit Report\n")
    lines.append(f"Generated: {datetime.now().isoformat()}")
    if is_sample:
        lines.append("\n**⚠️  SAMPLE MODE — not all files audited**")

    lines.append("\n## Summary\n")
    lines.append(f"- Total files scanned: {len(file_manifest)}")
    lines.append(f"- .dat files audited: {len(dat)}")
    lines.append(f"- Subzips: {len(subzip_manifest)}")

    n_ok_3col = int((dat["status"] == "ok_xyz_3col").sum())
    n_ok_6col = int((dat["status"] == "ok_xyz_6col_time_sonar_lonlatdepth").sum())
    n_ok_total = n_ok_3col + n_ok_6col
    n_used = int(dat["used_for_points"].sum())
    lines.append(f"- ok_xyz_3col: {n_ok_3col}")
    lines.append(f"- ok_xyz_6col_time_sonar_lonlatdepth: {n_ok_6col}")
    lines.append(f"- total ok: {n_ok_total}")
    lines.append(f"- used_for_points=True: {n_used}")
    lines.append("")

    lines.append("## dat Status Breakdown\n")
    status_counts = dat["status"].value_counts()
    lines.append("| status | count |")
    lines.append("|--------|-------|")
    for st, cnt in status_counts.items():
        lines.append(f"| {st} | {cnt} |")
    lines.append("")

    lines.append("## Data Layout Distribution\n")
    layout_counts = dat["data_layout"].value_counts()
    lines.append("| data_layout | count |")
    lines.append("|-------------|-------|")
    for dl, cnt in layout_counts.items():
        lines.append(f"| {dl} | {cnt} |")
    lines.append("")

    lines.append("## used_for_points\n")
    lines.append("| value | count |")
    lines.append("|-------|-------|")
    for val, cnt in dat["used_for_points"].value_counts().items():
        lines.append(f"| {val} | {cnt} |")
    lines.append("")

    lines.append("## Column Count Distribution (dat files)\n")
    col_counts = dat["col_count"].value_counts().sort_index()
    lines.append("| col_count | count |")
    lines.append("|-----------|-------|")
    for cc, cnt in col_counts.items():
        lines.append(f"| {cc} | {cnt} |")
    lines.append("")

    lines.append("## Depth Sign\n")
    ds_counts = dat["depth_sign"].value_counts()
    lines.append("| depth_sign | count |")
    lines.append("|------------|-------|")
    for ds, cnt in ds_counts.items():
        lines.append(f"| {ds} | {cnt} |")
    lines.append("")

    lines.append("## Track Kind\n")
    tk_counts = dat["track_kind"].value_counts()
    lines.append("| track_kind | count |")
    lines.append("|------------|-------|")
    for tk, cnt in tk_counts.items():
        lines.append(f"| {tk} | {cnt} |")
    lines.append("")

    # 6-col usable bathymetric files
    ok_6col = dat[dat["status"] == "ok_xyz_6col_time_sonar_lonlatdepth"]
    lines.append("## 6-column Usable Bathymetric Files\n")
    if len(ok_6col) == 0:
        lines.append("None found.\n")
    else:
        lines.append(f"Found {len(ok_6col)} files with 6-col date/time/sonar/lon/lat/depth format:\n")
        for _, row in ok_6col.head(40).iterrows():
            lines.append(
                f"- `{row['relative_path']}`: cols={row['col_count']} "
                f"lines={row['line_count']} "
                f"lon=[{row['lon_min']:.4f},{row['lon_max']:.4f}] "
                f"lat=[{row['lat_min']:.4f},{row['lat_max']:.4f}] "
                f"depth=[{row['depth_min']:.2f},{row['depth_max']:.2f}]"
            )
        if len(ok_6col) > 40:
            lines.append(f"\n... and {len(ok_6col) - 40} more.")
    lines.append("")

    lines.append("## Non-standard Files\n")
    ns = dat[dat["status"].isin(non_ok_statuses)]
    if len(ns) == 0:
        lines.append("No non-standard dat files detected.\n")
    else:
        lines.append(f"Found {len(ns)} non-standard dat files:\n")
        for _, row in ns.head(80).iterrows():
            lines.append(
                f"- `{row['relative_path']}`: status={row['status']} "
                f"layout={row['data_layout']} "
                f"cols={row['col_count']} lines={row['line_count']} "
                f"notes={row['notes']}"
            )
        if len(ns) > 80:
            lines.append(f"\n... and {len(ns) - 80} more.")
    lines.append("")

    lines.append("## Spatial Coverage (all usable dat files)\n")
    ok_dat = dat[dat["used_for_points"] == True]  # noqa: E712
    if len(ok_dat) > 0:
        lines.append(f"- Longitude: {ok_dat['lon_min'].min():.4f} ~ {ok_dat['lon_max'].max():.4f}")
        lines.append(f"- Latitude: {ok_dat['lat_min'].min():.4f} ~ {ok_dat['lat_max'].max():.4f}")
        lines.append(f"- Depth: {ok_dat['depth_min'].min():.2f} ~ {ok_dat['depth_max'].max():.2f}")
    else:
        lines.append("No usable dat files for spatial summary.")
    lines.append("")

    report_path.write_text("\n".join(lines), encoding="utf-8")
    logger.info(f"Audit report written to {report_path}")
