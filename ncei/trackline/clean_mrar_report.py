"""Render the clean mrar processing report."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from _common.script_utils import markdown_table


def make_report(
    audit_df: pd.DataFrame,
    run_label: str,
    elapsed_s: float,
    bathy_out_path: Path,
    land_out_path: Path,
    audit_out_path: Path,
    *,
    cleaning_version,
    depth_clip_lower_m,
    land_depth_cutoff_m,
    script_dir,
) -> str:
    suffix = "" if run_label == "full" else f"_{run_label}"
    lines: list[str] = []
    lines.append("# M.rar Cleaning Report (PR-F)")
    lines.append("")
    lines.append(f"Generated: {datetime.now(timezone.utc).isoformat()}")
    lines.append(f"Run label: `{run_label}`")
    lines.append(f"Cleaning version: `{cleaning_version}`")
    lines.append(f"Elapsed: {elapsed_s:.1f}s")
    lines.append("")
    lines.append("## Rules")
    lines.append("")
    lines.append(f"- `depth_raw > {land_depth_cutoff_m:.0f}` → land mask (sidecar).")
    lines.append(
        f"- `depth_raw < {depth_clip_lower_m:.0f}` → nodata sentinel, dropped."
    )
    lines.append(
        f"- `{depth_clip_lower_m:.0f} ≤ depth_raw ≤ {land_depth_cutoff_m:.0f}` → "
        "bathymetry, kept; sign-flipped to positive-down."
    )
    lines.append("")
    lines.append("## Per-quadrant cleaning split")
    lines.append("")
    cols = [
        "quadrant",
        "rows_in",
        "rows_land",
        "rows_nodata",
        "rows_bathymetry",
        "rows_nan_depth",
    ]
    lines.extend(markdown_table(audit_df[cols], max_rows=20, decimals=3))
    lines.append("## Per-quadrant ranges")
    lines.append("")
    cols = [
        "quadrant",
        "lon_min",
        "lon_max",
        "lat_min",
        "lat_max",
        "depth_min_bathy_raw",
        "depth_max_bathy_raw",
    ]
    lines.extend(markdown_table(audit_df[cols], max_rows=20, decimals=3))
    lines.append("## Output paths")
    lines.append("")
    lines.append(f"- Bathymetry parquet: `{bathy_out_path.relative_to(script_dir.parent.parent)}`")
    lines.append(f"- Land mask parquet: `{land_out_path.relative_to(script_dir.parent.parent)}`")
    lines.append(f"- Audit parquet: `{audit_out_path.relative_to(script_dir.parent.parent)}`")
    lines.append("")
    return "\n".join(lines)
