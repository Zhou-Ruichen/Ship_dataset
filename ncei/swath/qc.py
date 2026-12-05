"""Screen NCEI multibeam file or cruise cells against ship observations."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import subprocess
from pathlib import Path

import pandas as pd

from _common.file_io import atomic_write_parquet
from _common.io_manifest import sha256_file, sha256_files, write_product_manifest
from _common.overlap_residuals import nmad, safe_rmse

from . import cross_track, qc_evidence, qc_products
from .sources import ROOT
from .source_layers import SOURCE_VIEWS

DEFAULT_CONFIG = Path(__file__).with_name("config") / "cross_cruise_qc.json"


def add_arguments(command: argparse.ArgumentParser) -> None:
    command.add_argument("--input-root", type=Path, required=True, help="Swath run root with 1-arcmin cells.")
    command.add_argument("--qc-output-root", type=Path, required=True, help="New directory outside the input root.")
    command.add_argument("--round", choices=("_r3", "_r4"), default="_r3")
    command.add_argument("--unit", choices=("file", "cruise"), default="file")
    command.add_argument("--rule", choices=("tvu", "jamstec"), required=True, help="Policy applied to the output cells.")
    command.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    command.add_argument("--data-root", type=Path, default=ROOT,
                         help="Data checkout containing the JAMSTEC primary ship validation grid.")
    command.add_argument("--min-other-groups", type=int, help="Number of other survey groups required per cell.")
    command.add_argument("--max-rounds", type=int, help="Maximum decision rounds.")
    command.add_argument("--exclude-files", type=Path, help="File mode: TSV keyed by cruise and filekey.")
    command.add_argument("--exclude-file-cells", type=Path, help="File mode: Parquet keyed by cruise, filekey and cell_id.")
    command.add_argument("--exclude-cruise-files", type=Path,
                         help="File mode: TSV listing every file of each excluded cruise, with a reason code.")
    command.add_argument("--survey-groups", type=Path, help="Use the adopted surveys and group IDs from survey-groups.")
    command.add_argument("--external-cruise-cells", type=Path, action="append",
                         help="Repeat for normalized NCEI/JAMSTEC/MGDS/PANGAEA cruise cells "
                              "(cell, cruise_id, depth_m, sigma_m), used only as references.")


def evaluate_round(cells: pd.DataFrame, jamstec: pd.DataFrame, config: dict, *, file_cells: bool,
                   external_cruises: pd.DataFrame | None = None):
    overlap = qc_evidence.depth_evidence(cells, jamstec, config["tvu"], config["min_other_groups"],
                                         file_cells=file_cells, external_cruises=external_cruises)
    overlap, segments = qc_evidence.identify_segments(cells, overlap, config["tvu"], file_cells=file_cells)
    evidence = qc_evidence.summarize_units(cells, overlap, segments, config["tvu"])
    return qc_evidence.evaluate_rules(evidence, config), overlap, segments


def decision_rounds(cells: pd.DataFrame, jamstec: pd.DataFrame, config: dict, policy: str, *, file_cells: bool,
                    external_cruises: pd.DataFrame | None = None):
    """Retain exclusions across rounds and recompute evidence only after exclusions change."""
    active = cells
    for number in range(1, config["max_rounds"] + 1):
        decisions, evidence, segments = evaluate_round(
            active, jamstec, config, file_cells=file_cells, external_cruises=external_cruises
        )
        excluded = decisions.index[decisions[f"{policy}_action"].eq("exclude")]
        status = ("stable" if not len(excluded) else "all_units_excluded" if len(excluded) == len(decisions) else
                  "round_limit" if number == config["max_rounds"] else "continue")
        yield number, status, active, decisions, evidence, segments
        if status != "continue":
            break
        active = active.loc[~active.unit.isin(excluded)]


def residual_summary(overlap: pd.DataFrame, sample: str) -> list[dict]:
    rows = []
    for reference in ("loo", "jamstec"):
        values = overlap[f"{reference}_residual_m"].dropna()
        rows.append({
            "sample": sample, "reference": reference, "n_overlap": len(values),
            "median_m": values.median(), "mean_m": values.mean(), "std_m": values.std(),
            "nmad_m": nmad(values), "abs_p95_m": values.abs().quantile(0.95), "rmse_m": safe_rmse(values),
            "n_inconsistent": int(overlap[f"{reference}_inconsistent"].sum()),
        })
    return rows


def final_cells(cells: pd.DataFrame, actions: pd.DataFrame, evidence: pd.DataFrame, policy: str):
    excluded = actions.index[actions[f"{policy}_action"].eq("exclude")]
    bad_cells = evidence.index[evidence.loo_inconsistent] if policy == "tvu" else evidence.index[:0]
    excluded_mask = cells.unit.isin(excluded)
    inconsistent_mask = cells.index.isin(bad_cells) & ~excluded_mask
    removed = cells.loc[excluded_mask | inconsistent_mask, ["unit", "cruise", "cell", "depth_m", "n_points"]].copy()
    removed["removal_reason"] = excluded_mask.loc[removed.index].map(
        {True: "excluded_unit", False: "inconsistent_cell"}
    )
    return cells.loc[~(excluded_mask | inconsistent_mask)], removed


def run(args: argparse.Namespace) -> int:
    code_commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    root, output = args.input_root.resolve(), args.qc_output_root.resolve()
    jamstec_root = (args.data_root / "jamstec").resolve()
    for source in (root, jamstec_root):
        if output.is_relative_to(source) or source.is_relative_to(output):
            raise ValueError(f"QC output must be outside the input tree: {source}")
    if output.exists() and any(output.iterdir()):
        raise FileExistsError(f"QC output directory is not empty: {output}")
    reference_path = (args.data_root / qc_products.JAMSTEC_REFERENCE).resolve()
    config_path = args.config.resolve()
    config_bytes = config_path.read_bytes()
    source_config = json.loads(config_bytes)
    config = source_config.copy()
    for name in ("min_other_groups", "max_rounds"):
        override = getattr(args, name)
        if override is not None:
            config[name] = override
        if type(config[name]) is not int or config[name] < 1:
            raise ValueError(f"{name} must be a positive integer")
    use_cell_iqr = config["tvu"].get("use_cell_iqr", False)
    if not isinstance(use_cell_iqr, bool):
        raise ValueError("tvu.use_cell_iqr must be a boolean")
    cap_own_sigma = config["tvu"].get("cap_own_sigma_at_reference", False)
    if not isinstance(cap_own_sigma, bool) or (cap_own_sigma and not use_cell_iqr):
        raise ValueError("tvu.cap_own_sigma_at_reference must be a boolean and requires tvu.use_cell_iqr when true")
    if use_cell_iqr:
        multiplier = config["tvu"]["spread_difference_multiplier"]
        if not math.isfinite(multiplier) or multiplier <= 0:
            raise ValueError("tvu.spread_difference_multiplier must be positive and finite")

    file_cells = args.unit == "file"
    source_views = getattr(args, "round", "_r3") == "_r4"
    if source_views and not file_cells:
        raise ValueError("r4 archive and license views require --unit file")
    exclusion_paths = [path for path in (args.exclude_files, args.exclude_file_cells) if path is not None]
    if (exclusion_paths or args.exclude_cruise_files) and not file_cells:
        raise ValueError("File exclusions require --unit file")
    cruise_exclusion = args.exclude_cruise_files
    cruise_reason = qc_products.cruise_file_exclusion_reason(root, cruise_exclusion) if cruise_exclusion else None
    group_path = args.survey_groups
    survey_groups = None
    if group_path is not None:
        survey_groups = pd.read_parquet(group_path, columns=["cruise", "group_id", "adopted"])
        if (survey_groups.isna().any().any() or survey_groups.adopted.dtype != bool
                or survey_groups.loc[survey_groups.adopted, "group_id"].duplicated().any()):
            raise ValueError(f"Expected at most one adopted cruise in each survey group: {group_path}")
        survey_groups = survey_groups.set_index("cruise", verify_integrity=True)
        survey_groups["group_code"] = pd.factorize(survey_groups.group_id)[0]
    cells, units, cruise_names = qc_products.read_swath(
        root, file_cells=file_cells, include_cell_iqr=use_cell_iqr, survey_groups=survey_groups,
        include_alternates=source_views,
    )
    input_cruise_names = cruise_names
    if survey_groups is not None:
        input_dir = root / ("file_cells_1min" if file_cells else "cells_1min")
        input_cruise_names = pd.Index([path.name for path in input_dir.iterdir() if path.is_dir()] if file_cells else
                                     [path.stem for path in input_dir.glob("*.parquet")])
        units["group_id"] = units.cruise_id.map(survey_groups.group_id)
        if source_views:
            units["adopted"] = units.cruise_id.map(survey_groups.adopted)
    n_input_before_navigation = len(cells)
    if exclusion_paths:
        cells, navigation = qc_products.apply_file_exclusions(
            cells, units, args.exclude_files, args.exclude_file_cells
        )
        atomic_write_parquet(navigation, output / "navigation_removed_cells.parquet")
        print(f"Navigation: excluded {len(navigation):,} file-cell rows before comparisons", flush=True)
    n_navigation_removed = n_input_before_navigation - len(cells)
    n_cruise_removed = 0
    if cruise_exclusion:
        cells, removed_cruise = qc_products.apply_file_exclusions(
            cells, units, cruise_exclusion, None, reason=cruise_reason, allow_empty=True
        )
        n_cruise_removed = len(removed_cruise)
        atomic_write_parquet(removed_cruise, output / "cruise_removed_cells.parquet")
        print(f"Cruise exclusions: excluded {n_cruise_removed:,} file-cell rows before comparisons", flush=True)
    units = qc_products.add_source_metadata(root, units, file_cells=file_cells)
    if source_views:
        units = qc_products.add_archive_metadata(root, units)
        if survey_groups is None and units.archive.nunique() > 1:
            raise ValueError("Multi-archive r4 QC requires --survey-groups")
    jamstec = qc_products.read_jamstec(reference_path)
    external_paths = args.external_cruise_cells or []
    external_cruises = (qc_products.read_external_cruises(external_paths, input_cruise_names, survey_groups)
                        if external_paths else None)
    if file_cells and set(cross_track.DEPTH_COLUMNS) <= set(cells):
        cross_track_evidence = qc_evidence.file_cross_track_diagnostics(cells, external_cruises)
        identity = [name for name in ("cruise_id", "unit_id", "group_id") if name in units]
        atomic_write_parquet(cross_track_evidence.join(units[identity]), output / "file_cross_track_diagnostics.parquet")
        cells = cells.drop(columns=cross_track.DEPTH_COLUMNS)
    print(f"{args.unit}: {cells.unit.nunique():,} units; {len(cells):,} {args.unit}-cell rows", flush=True)

    action_history, round_history, summaries = [], [], []
    initial_overlap = None
    for number, status, active, decisions, evidence, segments in decision_rounds(
        cells, jamstec, config, args.rule, file_cells=file_cells, external_cruises=external_cruises,
    ):
        if number == 1:
            evidence_cols = ["loo_residual_m", "jamstec_residual_m", "loo_inconsistent", "jamstec_inconsistent"]
            initial_overlap = evidence[evidence_cols].copy()
            summaries.extend(residual_summary(initial_overlap, "initial"))
        action_history.append(decisions.assign(round=number))
        record = {
            "round": number, "status": status, "n_cells": len(active),
            "n_units": len(decisions), "n_loo_overlap": int(decisions.loo_n_overlap.sum()),
            "n_jamstec_overlap": int(decisions.jamstec_n_overlap.sum()),
        }
        for rule in ("tvu", "jamstec"):
            counts = decisions[f"{rule}_action"].value_counts()
            record.update({f"{rule}_n_{action}": int(counts.get(action, 0))
                           for action in ("keep", "review", "high_variance_review", "exclude")})
        round_history.append(record)
        evidence_path = output / "evidence" / f"round_{number:02d}.parquet"
        atomic_write_parquet(qc_products.name_units(evidence, units, cell_id=True), evidence_path)
        segment_table = segments.join(units, on="unit").drop(columns="unit")
        atomic_write_parquet(segment_table, output / "segments" / evidence_path.name)
        print(f"Round {number}: {record[f'{args.rule}_n_exclude']:,} new exclusions; {status}", flush=True)

    by_round = pd.concat(action_history)
    actions = by_round.loc[~by_round.index.duplicated(keep="last")].copy()
    retained, removed = final_cells(cells, actions, evidence, args.rule)
    for reason in ("excluded_unit", "inconsistent_cell"):
        removed_counts = removed.loc[removed.removal_reason.eq(reason)].groupby("unit").size()
        actions[f"n_{reason}_cells"] = removed_counts.reindex(actions.index, fill_value=0)
    actions["n_retained_cells"] = actions.n_cells - actions.n_excluded_unit_cells - actions.n_inconsistent_cell_cells
    actions["applied_action"] = actions[f"{args.rule}_action"]
    actions["applied_reason"] = actions[f"{args.rule}_reason"]
    atomic_write_parquet(by_round.join(units), output / "actions_by_round.parquet")
    atomic_write_parquet(actions.join(units), output / "unit_actions.parquet")
    atomic_write_parquet(pd.DataFrame(round_history), output / "rounds.parquet")
    atomic_write_parquet(qc_products.name_units(removed, units, cell_id=True), output / "removed_cells.parquet")

    del active, evidence, segments
    after = qc_evidence.depth_evidence(retained, jamstec, config["tvu"], config["min_other_groups"],
                                       file_cells=file_cells, external_cruises=external_cruises)
    summaries.extend(residual_summary(after, "retained_recomputed"))
    for prefix in ("loo", "jamstec"):
        column = f"{prefix}_residual_m"
        common = initial_overlap.index[initial_overlap[column].notna()].intersection(after.index[after[column].notna()])
        summaries.extend(row for sample, phase in (
            ("matched_initial", initial_overlap), ("matched_retained", after),
        ) for row in residual_summary(phase.loc[common], sample) if row["reference"] == prefix)
    atomic_write_parquet(pd.DataFrame(summaries), output / "residual_summary.parquet")
    del after, initial_overlap, removed

    n_cruise_cells, n_combined_cells = qc_products.write_grids(
        retained, units, cruise_names, output, config, file_cells=file_cells, source_views=source_views,
    )
    direct_inputs = [config_path, reference_path, *exclusion_paths]
    direct_inputs.extend(external_paths)
    if (root / "files.parquet").is_file():
        direct_inputs.append(root / "files.parquet")
    if cruise_exclusion:
        direct_inputs.append(cruise_exclusion)
    if group_path is not None:
        direct_inputs.append(group_path)
    full_grid = output / "combined_cells_1min.parquet"
    grids = [view.path(full_grid) for view in SOURCE_VIEWS] if source_views else [full_grid]
    write_product_manifest(output / "run_parameters.json", {
        **({"round": "_r4", "source_views": [path.name for path in grids],
            "survey_versions": "one per cell and survey after source filtering; prefer the adopted cruise"}
           if source_views else {}),
        "input_root": str(root), "jamstec_reference": str(reference_path), "unit": args.unit,
        **({"external_cruise_cells": (str(external_paths[0].resolve()) if len(external_paths) == 1
                                     else [str(path.resolve()) for path in external_paths])} if external_paths else {}),
        **({"survey_groups": str(group_path.resolve())} if group_path is not None else {}),
        "policy": args.rule, "config_path": str(config_path),
        "config_sha256": hashlib.sha256(config_bytes).hexdigest(), "config": source_config,
        "effective_config": config,
        "code_commit": code_commit,
        "navigation_exclusion_inputs_sha256": {str(path.resolve()): sha256_file(path) for path in exclusion_paths},
        "input_sha256": sha256_files(direct_inputs),
        "output_sha256": sha256_files(grids),
        "n_input_cells_before_navigation": n_input_before_navigation,
        "n_navigation_removed_cells": n_navigation_removed,
        "n_cruise_excluded_cells": n_cruise_removed,
        "stop_reason": status, "n_rounds": number, "n_input_cells": len(cells),
        "n_retained_input_cells": len(retained), "n_retained_cruise_cells": n_cruise_cells,
        "n_combined_cells": n_combined_cells,
    })
    print(f"Retained {len(retained):,} input rows in {n_combined_cells:,} distinct cells", flush=True)
    return 0
