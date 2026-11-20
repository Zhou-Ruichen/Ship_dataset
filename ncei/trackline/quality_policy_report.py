"""Render the quality policy processing report."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from _common.script_utils import markdown_table

from .quality_inputs import BRANCHES


def make_report(
    *,
    run_label: str,
    elapsed_s: float,
    flags: pd.DataFrame,
    summaries: dict[str, pd.DataFrame],
    invariant_lines: list[str],
    paths: dict[str, Path],
    calibration_dir: Path,
    cross_overlap_cells: Path,
    policy_enforce_version,
    repo_root,
    rules_path,
) -> str:
    lines: list[str] = []
    lines.append("# NCEI Step 06B — Cell Quality Flags Report")
    lines.append("")
    lines.append(f"Generated: {datetime.now(timezone.utc).isoformat()}")
    lines.append(f"Run label: `{run_label}`")
    lines.append(f"Policy enforce version: `{policy_enforce_version}`")
    lines.append(f"Elapsed: {elapsed_s:.1f}s")
    lines.append("")
    lines.append("The `quality-policy` command writes a quality sidecar for the Step 04B branch cells.")
    if run_label != "full":
        lines.append("")
        lines.append("> Sample/test100 note: row counts and distributions reflect a stratified subset of each branch, not the full production population.")
    lines.append("")

    lines.append("## 1. Row counts")
    lines.append("")
    row_counts = flags.groupby("branch").size().reset_index(name="n_rows")
    lines.extend(markdown_table(row_counts, max_rows=40))

    lines.append("## 2. Rule match distribution")
    lines.append("")
    lines.extend(markdown_table(summaries["summary_rule"], max_rows=60))

    lines.append("## 3. Per-branch tier/use distribution")
    lines.append("")
    lines.extend(markdown_table(summaries["summary_branch"], max_rows=80))

    lines.append("## 4. Evidence-class distribution")
    lines.append("")
    lines.extend(markdown_table(summaries["summary_evidence"], max_rows=80))

    lines.append("## 5. Invariant checks")
    lines.append("")
    for item in invariant_lines:
        lines.append(f"- {item}")
    lines.append("")

    lines.append("## 6. Spot checks")
    lines.append("")
    spot_rows = []
    for branch in BRANCHES:
        sub = flags[flags["branch"] == branch]
        if not sub.empty:
            row = sub.iloc[0]
            spot_rows.append({"branch": branch, "cell_id": row["cell_id"], "rule_id": row["matched_rule_id"], "weight": row["validation_weight"]})
    lines.extend(markdown_table(pd.DataFrame(spot_rows), max_rows=40))

    lines.append("## 7. Output paths")
    lines.append("")
    out_rows = [
        {"kind": key, "path": str(path.relative_to(repo_root))}
        for key, path in paths.items()
        if key not in {"out_dir", "log"}
    ]
    lines.extend(markdown_table(pd.DataFrame(out_rows), max_rows=20))

    lines.append("## 8. Cross-links")
    lines.append("")
    lines.append("- Spec: `.trellis/spec/backend/pipeline-design-decisions.md` §13 (data layers) / §14 (branch labels) / §15 (Step 05B cross-branch overlap) / §16 (Step 06 prerequisites) / §17 (Step 06A quality policy calibration).")
    lines.append(f"- Enforced rules: `{rules_path}`.")
    lines.append("- Semantic lock report: `ncei/docs/step06b_semantic_lock_report.md` (Step 06B implementation contract — §1.2 filter grammar, §1.3 invariant rule, §1.4 AUV Sentry handling).")
    lines.append(f"- Frozen calibration tables: `{calibration_dir}`.")
    lines.append(f"- Cross-branch overlap evidence: `{cross_overlap_cells}`.")
    lines.append("")
    return "\n".join(lines)
