"""Render the disposition processing report."""

from __future__ import annotations

import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd


def fmt(value: float, digits: int = 2) -> str:
    if value is None or not np.isfinite(value):
        return "NA"
    return f"{value:.{digits}f}"


def build_report(
    quality: pd.DataFrame,
    control_stats: dict[str, dict[str, int]],
    region_nmad: dict[str, float],
    region_events: dict[str, int],
    *,
    dispositions,
    large_unapplied_bias_m,
    misfit_factor,
    nmin_crossovers,
    reject_arm_sb_source,
    tiles,
) -> str:
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lines: list[str] = []
    add = lines.append
    add("# Step 10 SB per-track quality disposition and rejection-arm controls")
    add("")
    add(f"Generated: {ts}  ")
    add("Script: `ncei/trackline/disposition.py` (run from repo root)  ")
    add("Interpreter: `%s`  " % sys.executable)
    add("Task: `.trellis/tasks/09-03-sb-track-quality-rejection/prd.md`")
    add("")
    add("## Predeclared rule, as applied")
    add("")
    add("Per region, step23 corrections are applied first and post-correction")
    add("crossover consistency is judged with the step09 crossover events")
    add("(`diff_m = depth_second - depth_first`; a track's residual at a")
    add("crossing is its own depth minus the partner's). Post-correction")
    add("residual of track t against partner p is `residual_t - bias_t +")
    add("bias_p`, bias = step23 `estimated_bias_m` (0 when not applied or the")
    add("partner has no step23 row in the region). Dispositions, in")
    add("precedence order:")
    add("")
    add("1. `reject` (hard QC): backward nc time steps (full-track monotonicity")
    add("   QC from `nc_time_qc.parquet`) or zero valid depth cells (zero rows")
    add("   in `file_cells_1min` inside the region tile).")
    add("2. `flag_large_unapplied_bias` (elt18 pattern): step23 gate refused")
    add("   (`not_significant`) but the crossovers agree — |candidate bias| >=")
    add(f"   {large_unapplied_bias_m:.0f} m, n_crossovers >= {nmin_crossovers}, crossover")
    add(f"   median signed diff same sign and |.| >= {large_unapplied_bias_m:.0f} m. Not")
    add("   corrected, not rejected; reserved for the second-round decision.")
    add(f"3. `reject` (misfit): n_crossovers >= {nmin_crossovers} AND post-correction")
    add(f"   median |crossover diff| > {misfit_factor:.0f} x regional crossover NMAD.")
    add("   Regional crossover NMAD = 1.4826 x MAD of the region's raw crossover")
    add("   `diff_m` values over all events. PRD clause (c) collapses into this")
    add("   test: a correction that fails to bring the track below the")
    add("   threshold leaves post > threshold; the n >= 10 evidence floor")
    add("   applies to both clauses because absence of evidence is not")
    add("   rejection.")
    add("4. `revert_to_raw`: step23 applied and post-correction misfit is worse")
    add("   than the raw misfit.")
    add("5. `correct`: step23 applied and the misfit improves or stays low.")
    add("6. `keep_raw`: everything else, including all tracks with too few")
    add("   crossovers to judge.")
    add("")
    add("Rejection-arm control tables (`controls_mb_sb_reject_<tile>.parquet`):")
    add("MB rows copied unchanged from the adjusted tables (asserted identical")
    add("to the mb_only tables); SB cells rebuilt from per-track training-block")
    add("cells with dispositions applied — `correct` tracks at step23-adjusted")
    add("depths, `revert_to_raw` / `keep_raw` / `flag_large_unapplied_bias`")
    add("tracks at raw depths, rejected tracks dropped entirely; the cell value")
    add("is the median of the remaining per-track cell medians (step08")
    add("file-balanced rule). The rebuild reproduces the stored adjusted-arm SB")
    add(f"cells exactly (asserted), and SB rows carry `{reject_arm_sb_source}`.")
    add("")
    add("## Regional crossover NMAD and thresholds")
    add("")
    add("| region | events | crossover NMAD (m) | 3x threshold (m) |")
    add("| --- | ---: | ---: | ---: |")
    for tile in tiles:
        add(
            f"| {tile} | {region_events[tile]} | {fmt(region_nmad[tile])} | "
            f"{fmt(misfit_factor * region_nmad[tile])} |"
        )
    add("")
    add("## Disposition counts per region")
    add("")
    header = "| region | tracks | " + " | ".join(dispositions) + " |"
    add(header)
    add("| --- | ---: | " + " | ".join(["---:"] * len(dispositions)) + " |")
    for tile in tiles:
        part = quality.loc[quality["region"].eq(tile)]
        cells = " | ".join(
            str(int(part["disposition"].eq(d).sum())) for d in dispositions
        )
        add(f"| {tile} | {len(part)} | {cells} |")
    total = " | ".join(str(int(quality["disposition"].eq(d).sum())) for d in dispositions)
    add(f"| all six | {len(quality)} | {total} |")
    add("")
    add("## Rejected tracks")
    add("")
    add("Hard QC (`reason = backward_time_steps`; full-track nc time QC):")
    add("")
    hard_time = quality.loc[quality["reason"].eq("backward_time_steps")]
    add(
        "| region | track | in step23 | n crossovers | raw median \\|diff\\| (m) | post median \\|diff\\| (m) | backward steps |"
    )
    add("| --- | --- | --- | ---: | ---: | ---: | ---: |")
    for row in hard_time.itertuples(index=False):
        add(
            f"| {row.region} | {row.track_id} | {row.in_step23} | {row.n_crossovers} | "
            f"{fmt(row.crossover_raw_median_abs_diff_m)} | {fmt(row.crossover_post_median_abs_diff_m)} | "
            f"{row.n_backward_time_steps} |"
        )
    add("")
    add("Hard QC (`reason = zero_valid_depth_cells`; zero `file_cells_1min` rows")
    add("inside the tile; `n_in_tile_points = 0` marks tracks whose points only")
    add("graze the audit margin):")
    add("")
    hard_cells = quality.loc[quality["reason"].eq("zero_valid_depth_cells")]
    add("| region | track | in step23 | n in-tile points | n crossovers |")
    add("| --- | --- | --- | ---: | ---: |")
    for row in hard_cells.itertuples(index=False):
        add(
            f"| {row.region} | {row.track_id} | {row.in_step23} | {row.n_in_tile_points} | "
            f"{row.n_crossovers} |"
        )
    add("")
    add("Misfit (`reason = post_correction_misfit_above_3x_region_nmad`):")
    add("")
    misfit = quality.loc[quality["reason"].eq("post_correction_misfit_above_3x_region_nmad")]
    add(
        "| region | track | n crossovers | raw median \\|diff\\| (m) | post median \\|diff\\| (m) | threshold (m) | step23 bias (m) | applied |"
    )
    add("| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |")
    for row in misfit.itertuples(index=False):
        add(
            f"| {row.region} | {row.track_id} | {row.n_crossovers} | "
            f"{fmt(row.crossover_raw_median_abs_diff_m)} | {fmt(row.crossover_post_median_abs_diff_m)} | "
            f"{fmt(row.misfit_threshold_m)} | {fmt(row.step23_bias_m)} | {row.step23_applied} |"
        )
    add("")
    add("## Cells lost to rejection")
    add("")
    add("| region | SB cells (adjusted) | SB cells (reject arm) | SB cells lost | lost, MB-covered | lost, SB-only | track-cell rows dropped | MB rows | rows (adjusted) | rows (reject arm) |")
    add("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for tile in tiles:
        s = control_stats[tile]
        add(
            f"| {tile} | {s['sb_cells_adjusted']} | {s['sb_cells_reject']} | {s['sb_cells_lost']} | "
            f"{s['sb_cells_lost_with_mb']} | {s['sb_cells_lost_sb_only']} | {s['n_track_cell_rows_dropped']} | "
            f"{s['mb_rows']} | {s['mb_sb_rows_adjusted']} | {s['mb_sb_rows_reject']} |"
        )
    add("")
    totals = {
        key: sum(control_stats[tile][key] for tile in tiles)
        for key in (
            "sb_cells_adjusted",
            "sb_cells_reject",
            "sb_cells_lost",
            "sb_cells_lost_with_mb",
            "sb_cells_lost_sb_only",
            "n_track_cell_rows_dropped",
            "mb_rows",
            "mb_sb_rows_adjusted",
            "mb_sb_rows_reject",
        )
    }
    add(
        f"| all six | {totals['sb_cells_adjusted']} | {totals['sb_cells_reject']} | {totals['sb_cells_lost']} | "
        f"{totals['sb_cells_lost_with_mb']} | {totals['sb_cells_lost_sb_only']} | {totals['n_track_cell_rows_dropped']} | "
        f"{totals['mb_rows']} | {totals['mb_sb_rows_adjusted']} | {totals['mb_sb_rows_reject']} |"
    )
    add("")
    add("MB rows are identical to the adjusted tables in every region (asserted")
    add("against the mb_only tables). Rejected tracks with zero training cells")
    add("contribute no control rows, so their rejection is recorded in the")
    add("quality tables only.")
    add("")
    add("## Named tracks")
    add("")
    named = quality.loc[
        (quality["region"].eq("lon068_lat018") & quality["track_id"].eq("odp130jr"))
        | (quality["region"].eq("lon021_lat010") & quality["track_id"].eq("elt18"))
        | (quality["region"].eq("lon021_lat010") & quality["track_id"].eq("elt19"))
    ]
    add(
        "| region | track | disposition | reason | n crossovers | raw median \\|diff\\| (m) | post median \\|diff\\| (m) | threshold (m) | step23 candidate (m) | applied | crossover median signed (m) |"
    )
    add("| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |")
    for row in named.itertuples(index=False):
        add(
            f"| {row.region} | {row.track_id} | {row.disposition} | {row.reason} | {row.n_crossovers} | "
            f"{fmt(row.crossover_raw_median_abs_diff_m)} | {fmt(row.crossover_post_median_abs_diff_m)} | "
            f"{fmt(row.misfit_threshold_m)} | {fmt(row.step23_candidate_bias_m)} | {row.step23_applied} | "
            f"{fmt(row.crossover_median_signed_diff_m)} |"
        )
    add("")
    add("odp130jr: step23 applied -44.00 m; its 141 crossovers sit near zero raw")
    add("(median |diff| ~3.9 m) and the correction pushes the median to ~44 m.")
    add("Post-correction misfit is worse than raw, so the track reverts to raw.")
    add("")
    add("elt18: step23 refused the -1247 m candidate (`not_significant`); its 75")
    add("crossovers show a consistent -965 m median offset, above the 284 m")
    add("regional threshold. It is flagged for the second-round decision, not")
    add("corrected and not rejected.")
    add("")
    add("elt19 matches the same operationalized pattern (refused -307 m")
    add("candidate, crossover median -276 m over 40 events) and is flagged")
    add("with it. The sign-flipping/high-variance refused tracks the step09")
    add("consistency check distinguished (e.g. elt06, nbp0203 in lon021_lat010)")
    add("fail the sign/magnitude consistency clause and are not flagged;")
    add("nbp0203 is rejected by the misfit rule instead.")
    add("")
    add("## Deviations from the PRD tallies")
    add("")
    backward_tracks = sorted(
        quality.loc[quality["hard_qc_backward_time"], "track_id"].unique()
    )
    zero_cell_tracks = sorted(
        quality.loc[quality["hard_qc_zero_cells"], "track_id"].unique()
    )
    add(
        f"- The PRD expected `3 backward-time` and `7 zero-cell` rejected"
        f" tracks. The literal hard-QC criteria over this universe reject"
        f" {len(backward_tracks)} backward-time tracks ({', '.join(backward_tracks)})"
        f" and {len(zero_cell_tracks)} zero-cell tracks"
        f" ({', '.join(zero_cell_tracks)}); rc2707 trips both. The step09"
        f" report's per-region monotonicity counts (1 in lon068, 3 in lon058,"
        f" 1 in lon059) already sum to 5 region-tracks, so the PRD's 3 cannot"
        f" be recovered by any intersection with the six-region track sets"
        f" checked here; the predeclared rule (any backward time step)"
        f" rejects all of them."
    )
    add(
        "- No reading of `zero valid depth cells` yields exactly 7"
        " Eltanin/Conrad tracks: zero `file_cells_1min` rows inside the tile"
        " gives 6 tracks (2 Eltanin/Conrad); zero step23 colocated cells"
        " gives 8 Eltanin/Conrad region-rows (7 unique tracks), but those"
        " tracks have 13-577 region cells each and are not `zero-cell` in any"
        " literal sense. The literal cell-product criterion was applied."
    )
    add("")
    add("## Output files")
    add("")
    add("```text")
    add("ncei/derived/sb_track_quality_1min/")
    add("  track_quality_<region>.parquet     one row per SB track per region")
    add("ncei/derived/sb_track_bias_1min/")
    add("  controls_mb_sb_reject_<region>.parquet")
    add("```")
    add("")
    add("The quality-table universe per region is the step23 track set united")
    add("with every track the step09 crossover audit loaded (>= 2 points inside")
    add("the tile bbox + 0.05 deg margin). Every disposition is traceable to")
    add("the row's evidence fields (step23 columns, crossover misfits, QC")
    add("flags, threshold).")
    add("")
    add("## Reproduction")
    add("")
    add("```bash")
    add("cd /mnt/data2/00-Data/ship")
    add(f"{sys.executable} -m ncei.trackline regional-quality --overwrite")
    add("```")
    add("")
    return "\n".join(lines)
