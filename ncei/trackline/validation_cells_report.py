"""Render the validation cells processing report."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from _common.script_utils import markdown_table


def value_counts_table(df: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(columns=cols + ["n_rows"])
    return df.groupby(cols, dropna=False).size().reset_index(name="n_rows").sort_values(cols)


def product_summary(label: str, df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame([{"product": label, "n_rows": 0}])
    return pd.DataFrame([
        {
            "product": label,
            "n_rows": len(df),
            "n_cell_ids": df["cell_id"].nunique(),
            "min_weight": pd.to_numeric(df["validation_weight"], errors="coerce").min(),
            "max_weight": pd.to_numeric(df["validation_weight"], errors="coerce").max(),
            "n_auv_sentry": int(df["auv_sentry_flag"].sum()) if "auv_sentry_flag" in df else 0,
        }
    ])


def make_report(
    *,
    run_label: str,
    elapsed_s: float,
    strict_primary: pd.DataFrame,
    expanded: pd.DataFrame,
    supplementary: pd.DataFrame,
    regional: pd.DataFrame,
    catalog: pd.DataFrame,
    assertion_lines: list[str],
    paths: dict[str, Path],
    repo_root,
    validation_product_version,
) -> str:
    products = {
        "strict_primary_multibeam_cells": strict_primary,
        "expanded_primary_ship_cells": expanded,
        "supplementary_singlebeam_cells": supplementary,
        "regional_mrar_experiment_cells": regional,
        "validation_cell_catalog": catalog,
    }
    lines: list[str] = []
    lines.append("# NCEI Step 07B — Validation Cells Report")
    lines.append("")
    lines.append(f"Generated: {datetime.now(timezone.utc).isoformat()}")
    lines.append(f"Run label: `{run_label}`")
    lines.append(f"Validation product version: `{validation_product_version}`")
    lines.append(f"Elapsed: {elapsed_s:.1f}s")
    lines.append("")
    lines.append("This report is generated at runtime by `ncei/trackline/validation_cells.py`. The stage builds validation products only; it does not mutate Step 04B cells, Step 06B quality flags, or JAMSTEC inputs.")
    if run_label != "full":
        lines.append("")
        lines.append("> Sample/test100 note: row counts reflect stratified input subsets. Full-run expected-count assertions are reported as skipped in non-full modes.")
    lines.append("")

    lines.append("## 1. Per-product row count summary")
    lines.append("")
    summary = pd.concat([product_summary(label, df) for label, df in products.items()], ignore_index=True)
    lines.extend(markdown_table(summary, max_rows=60))

    lines.append("## 2. Tier distribution + source provider mix")
    lines.append("")
    for label, df in products.items():
        lines.append(f"### {label}")
        lines.append("")
        lines.extend(markdown_table(value_counts_table(df, ["source_provider", "quality_tier"]), max_rows=80))

    lines.append("## 3. Conflict resolution outcome")
    lines.append("")
    lines.extend(markdown_table(value_counts_table(expanded, ["source_provider", "precedence_resolution", "expanded_fill"]), max_rows=80))

    lines.append("## 4. Runtime assertions")
    lines.append("")
    for item in assertion_lines:
        lines.append(f"- {item}")
    lines.append("")

    lines.append("## 5. AUV Sentry retention summary")
    lines.append("")
    sentry_rows = []
    for label, df in products.items():
        sentry_rows.append({"product": label, "n_auv_sentry": int(df["auv_sentry_flag"].sum()) if "auv_sentry_flag" in df else 0})
    lines.extend(markdown_table(pd.DataFrame(sentry_rows), max_rows=60))

    lines.append("## 6. Weight-scale comparison")
    lines.append("")
    weight_rows = []
    for label, df in products.items():
        for provider, sub in df.groupby("source_provider", dropna=False):
            w = pd.to_numeric(sub["validation_weight"], errors="coerce")
            weight_rows.append(
                {
                    "product": label,
                    "source_provider": provider,
                    "n_rows": len(sub),
                    "min_weight": w.min(),
                    "median_weight": w.median(),
                    "max_weight": w.max(),
                    "unique_weights_sample": ",".join(map(str, sorted(w.dropna().unique())[:12])),
                }
            )
    lines.extend(markdown_table(pd.DataFrame(weight_rows), max_rows=100))
    lines.append("Weights are preserved verbatim: NCEI Step 06B weights remain on the [0.1, 0.95] policy scale and JAMSTEC legacy A/B/C weights remain {0.4, 0.7, 1.0}. They are intentionally NOT rescaled.")
    lines.append("")

    lines.append("## 7. Cross-links")
    lines.append("")
    lines.append("- Spec: `.trellis/spec/backend/pipeline-design-decisions.md` §13–§18.")
    lines.append("- Step 07A preflight: `ncei/docs/step07a_validation_cell_preflight_report.md`.")
    lines.append("- Step 06B report: `ncei/docs/step06b_cell_quality_flags_report.md`.")
    lines.append("- Step 05B audit: `ncei/docs/step05b_cross_branch_overlap_audit_report.md`.")
    lines.append("")

    lines.append("## 8. Step 11 GEBCO/ETOPO/SRTM15/SWOT recommendation")
    lines.append("")
    lines.append("Use `expanded_primary_ship_cells` as the default one-row-per-cell ship-truth input for Step 11. It applies the locked source precedence (JAMSTEC mb > NCEI mb > NCEI singlebeam fill) while keeping source provenance and original weights. Use `strict_primary_multibeam_cells` for a multibeam-only baseline, `supplementary_singlebeam_cells` for coverage sensitivity, `regional_mrar_experiment_cells` only for regional experiments, and `validation_cell_catalog` for audit / sensitivity analyses of precedence-loser rows and product memberships.")
    lines.append("")

    lines.append("## 9. Output paths")
    lines.append("")
    out_rows = [{"kind": k, "path": str(p.relative_to(repo_root))} for k, p in paths.items() if k not in {"root", "log"}]
    lines.extend(markdown_table(pd.DataFrame(out_rows), max_rows=20))
    return "\n".join(lines)
