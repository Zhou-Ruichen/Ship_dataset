"""Render the supplementary qc processing report."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from _common.script_utils import markdown_table


def make_report(
    supp_df: pd.DataFrame,
    divergence_df: pd.DataFrame,
    run_label: str,
    elapsed_s: float,
    n_processed: int,
    n_errors: int,
    paths: dict[str, Path],
    *,
    divergent_bbox_jaccard_min,
    divergent_count_ratio_hi,
    divergent_count_ratio_lo,
    divergent_depth_med_ratio_hi,
    divergent_depth_med_ratio_lo,
    jump_threshold_m,
    repo_root,
    supp_check_version,
) -> str:
    lines: list[str] = []
    lines.append("# NCEI Step 03B — Supplementary Quality Check Report")
    lines.append("")
    lines.append(f"Generated: {datetime.now(timezone.utc).isoformat()}")
    lines.append(f"Run label: `{run_label}`")
    lines.append(f"Check version: `{supp_check_version}`")
    lines.append(f"Elapsed: {elapsed_s:.1f}s")
    lines.append(f"Entries in supplementary manifest: {len(supp_df):,}")
    lines.append(f"Entries supplementary-checked this run: {n_processed:,}")
    lines.append(f"Intersect pairs in divergence audit: {len(divergence_df):,}")
    lines.append(f"Errors: {n_errors:,}")
    lines.append("")
    lines.append(f"Check C jump threshold: `{jump_threshold_m:.0f} m` (module constant)")
    lines.append("")

    # Only consider rows that were actually checked this run (n_unique_triples
    # is the most reliable "processed" signal — it's null for unchecked rows).
    processed_mask = supp_df["n_unique_triples"].notna()
    proc = supp_df[processed_mask].copy()

    # ----- Check A — finite-but-<=0 depth attribution -----
    lines.append("## A. Finite-but-≤0 depth attribution")
    lines.append("")
    if len(proc):
        a_total = pd.DataFrame(
            [
                {
                    "total_n_depth_eq_zero": int(
                        pd.to_numeric(proc["n_depth_eq_zero"], errors="coerce").fillna(0).sum()
                    ),
                    "total_n_depth_negative_finite": int(
                        pd.to_numeric(proc["n_depth_negative_finite"], errors="coerce").fillna(0).sum()
                    ),
                }
            ]
        )
        lines.extend(markdown_table(a_total, max_rows=20, decimals=3))

        a_by_src = proc.groupby("source_type", dropna=False).agg(
            entries=("track_id", "size"),
            n_depth_eq_zero=("n_depth_eq_zero", lambda s: int(pd.to_numeric(s, errors="coerce").fillna(0).sum())),
            n_depth_negative_finite=("n_depth_negative_finite", lambda s: int(pd.to_numeric(s, errors="coerce").fillna(0).sum())),
        ).reset_index()
        lines.append("### A1. By source_type")
        lines.append("")
        lines.extend(markdown_table(a_by_src, max_rows=20, decimals=3))

        lines.append("### A2. Top-20 tracks by n_depth_eq_zero")
        lines.append("")
        top_zero = proc.sort_values("n_depth_eq_zero", ascending=False, na_position="last").head(20)
        lines.extend(
            markdown_table(
                top_zero[["track_id", "source_type", "n_points_in", "n_depth_eq_zero"]], max_rows=20, decimals=3
            )
        )

        lines.append("### A3. Top-20 tracks by n_depth_negative_finite")
        lines.append("")
        top_neg = proc.sort_values("n_depth_negative_finite", ascending=False, na_position="last").head(20)
        lines.extend(
            markdown_table(
                top_neg[["track_id", "source_type", "n_points_in", "n_depth_negative_finite"]], max_rows=20, decimals=3
            )
        )
    else:
        lines.append("_No processed entries this run._")
        lines.append("")

    # ----- Check B — within-track duplicates -----
    lines.append("## B. Within-track exact-triple duplicates")
    lines.append("")
    if len(proc):
        b_total = pd.DataFrame(
            [
                {
                    "total_n_duplicate_points": int(
                        pd.to_numeric(proc["n_duplicate_points"], errors="coerce").fillna(0).sum()
                    ),
                    "total_n_unique_triples": int(
                        pd.to_numeric(proc["n_unique_triples"], errors="coerce").fillna(0).sum()
                    ),
                    "tracks_with_any_dup": int(
                        (pd.to_numeric(proc["n_duplicate_points"], errors="coerce").fillna(0) > 0).sum()
                    ),
                    "tracks_processed": int(len(proc)),
                }
            ]
        )
        lines.extend(markdown_table(b_total, max_rows=20, decimals=3))

        b_by_src = proc.groupby("source_type", dropna=False).agg(
            entries=("track_id", "size"),
            n_duplicate_points=("n_duplicate_points", lambda s: int(pd.to_numeric(s, errors="coerce").fillna(0).sum())),
            n_unique_triples=("n_unique_triples", lambda s: int(pd.to_numeric(s, errors="coerce").fillna(0).sum())),
        ).reset_index()
        lines.append("### B1. By source_type")
        lines.append("")
        lines.extend(markdown_table(b_by_src, max_rows=20, decimals=3))

        lines.append("### B2. Top-20 tracks by n_duplicate_points")
        lines.append("")
        top_dup = proc.sort_values("n_duplicate_points", ascending=False, na_position="last").head(20)
        lines.extend(
            markdown_table(
                top_dup[["track_id", "source_type", "n_points_in", "n_duplicate_points", "n_unique_triples"]], max_rows=20, decimals=3
            )
        )
    else:
        lines.append("_No processed entries this run._")
        lines.append("")

    # ----- Check C — depth jumps -----
    lines.append("## C. Within-track depth jump candidates")
    lines.append(f"Threshold: |Δdepth| > {jump_threshold_m:.0f} m between consecutive points")
    lines.append("(mrar regional is skipped — rows not along-track ordered)")
    lines.append("")
    if len(proc):
        proc_with_c = proc[proc["n_depth_jump_candidates"].notna()]
        c_total = pd.DataFrame(
            [
                {
                    "total_n_depth_jump_candidates": int(
                        pd.to_numeric(proc_with_c["n_depth_jump_candidates"], errors="coerce").fillna(0).sum()
                    ),
                    "tracks_with_jumps": int(
                        (pd.to_numeric(proc_with_c["n_depth_jump_candidates"], errors="coerce").fillna(0) > 0).sum()
                    ),
                    "tracks_checked_for_jumps": int(len(proc_with_c)),
                }
            ]
        )
        lines.extend(markdown_table(c_total, max_rows=20, decimals=3))

        lines.append("### C1. Top-20 tracks by n_depth_jump_candidates")
        lines.append("")
        top_jump = proc_with_c.sort_values(
            "n_depth_jump_candidates", ascending=False, na_position="last"
        ).head(20)
        lines.extend(
            markdown_table(
                top_jump[["track_id", "source_type", "n_points_in", "n_depth_jump_candidates"]], max_rows=20, decimals=3
            )
        )
    else:
        lines.append("_No processed entries this run._")
        lines.append("")

    # ----- Check D — intersect divergence -----
    lines.append("## D. Intersect dual-submission divergence")
    lines.append("")
    if len(divergence_df):
        d_total = pd.DataFrame(
            [
                {
                    "pairs_scanned": int(len(divergence_df)),
                    "divergent_flag_true": int(divergence_df["divergent_flag"].sum()),
                    "divergent_pct": round(
                        100.0 * float(divergence_df["divergent_flag"].sum()) / len(divergence_df),
                        2,
                    ),
                }
            ]
        )
        lines.extend(markdown_table(d_total, max_rows=20, decimals=3))

        lines.append("### D1. Top-20 most-divergent pairs (smallest bbox_overlap_jaccard)")
        lines.append("")
        top_div = divergence_df.sort_values(
            ["divergent_flag", "bbox_overlap_jaccard"], ascending=[False, True]
        ).head(20)
        lines.extend(
            markdown_table(
                top_div[
                    [
                        "track_id",
                        "n_valid_nc",
                        "n_valid_xyz",
                        "valid_count_ratio",
                        "bbox_overlap_jaccard",
                        "depth_med_nc",
                        "depth_med_xyz",
                        "depth_med_ratio",
                        "divergent_flag",
                    ]
                ], max_rows=20, decimals=3
            )
        )

        lines.append("### D2. Divergence rule summary")
        lines.append("")
        lines.append(
            f"- count: valid_count_ratio outside [{divergent_count_ratio_lo:.1f}, "
            f"{divergent_count_ratio_hi:.1f}]"
        )
        lines.append(
            f"- bbox:  bbox_overlap_jaccard < {divergent_bbox_jaccard_min:.2f}"
        )
        lines.append(
            f"- depth: depth_med_ratio outside [{divergent_depth_med_ratio_lo:.1f}, "
            f"{divergent_depth_med_ratio_hi:.1f}]"
        )
        lines.append("")
    else:
        lines.append("_No intersect pairs in this run._")
        lines.append("")

    # ----- Section: comparison vs Step 03A -----
    lines.append("## Comparison vs Step 03A")
    lines.append("")
    lines.append(
        "Step 03B does not modify or invalidate any Step 03A flag (point_check_pass_basic "
        "and the 5 underlying boolean columns are preserved unchanged on every points_checked "
        "parquet)."
    )
    lines.append("")
    lines.append(
        "Refinements layered on top of Step 03A's results:"
    )
    lines.append("")
    lines.append(
        "- Check A attributes Step 03A's `n_invalid_depth_pos` aggregate: the finite-but-≤0 "
        "share is split into exact-zero (likely upstream sentinel) vs. negative-finite "
        "(likely sign-flip / unit error). NaN-depth rows (the bulk of `n_invalid_depth_pos` "
        "on the nc-sb leg per Step 03A §3b) are excluded from both A counts by construction."
    )
    lines.append("")
    lines.append(
        "- Check B is orthogonal to Step 03A — exact-triple duplicates pass every basic flag "
        "but represent a per-cell aggregation concern (double-counting at Step 04)."
    )
    lines.append("")
    lines.append(
        "- Check C is orthogonal to Step 03A — jump candidates may all pass `point_check_pass_basic` "
        "individually but flag tracks that warrant per-track review before being treated as "
        "primary cell-aggregation input."
    )
    lines.append("")
    lines.append(
        "- Check D quantifies the nc-vs-xyz intersect agreement that PRD Finding 19c "
        "(2026-05-20 correction) established as the basis for the 'prefer nc on intersect' rule."
    )
    lines.append("")

    # ----- Section: recommendation for Step 04 -----
    lines.append("## Recommendation for Step 04 cell aggregation")
    lines.append("")
    lines.append(
        "Step 03B emits flags only. Step 04's cell aggregation should consume the "
        "supplementary manifest as a per-track filtering hint, NOT as a hard drop rule: "
        "(i) tracks with `n_depth_jump_candidates > 0` warrant per-cell IQR review (the "
        "1-arcmin file-balanced median is already robust to a few jump candidates, but "
        "deep-volcanic / trench-wall tracks may legitimately flag many); (ii) tracks with "
        "high `n_duplicate_points` density should NOT be treated as having more independent "
        "soundings than `n_unique_triples` for cell-weighted statistics; (iii) intersect-pair "
        "divergent_flag=True cases should default to nc-side per the existing PRD Finding 19c "
        "policy, but the audit row should be cross-checked when nc and xyz disagree on "
        "instrument-class implications (e.g., one suggests mb-density, the other sb-sparsity)."
    )
    lines.append("")

    # ----- Section: paths -----
    lines.append("## Output paths")
    lines.append("")
    path_rows = [
        {"kind": "supplementary manifest (parquet)", "path": str(paths["supp_pq"].relative_to(repo_root))},
        {"kind": "supplementary manifest (tsv)",     "path": str(paths["supp_tsv"].relative_to(repo_root))},
        {"kind": "intersect divergence audit (parquet)", "path": str(paths["divergence_pq"].relative_to(repo_root))},
        {"kind": "intersect divergence audit (tsv)",     "path": str(paths["divergence_tsv"].relative_to(repo_root))},
        {"kind": "this report",                       "path": str(paths["report_md"].relative_to(repo_root))},
    ]
    lines.extend(markdown_table(pd.DataFrame(path_rows), max_rows=20, decimals=3))
    return "\n".join(lines)
