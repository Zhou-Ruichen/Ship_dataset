#!/usr/bin/env python3
"""Build global singlebeam dispositions and final cell products.

Run from the repository root. Existing manifests and derived products are
read-only. This stage does not read GEBCO or downstream evaluation data.
"""

from __future__ import annotations

import argparse
import shlex
import sys
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.dataset as ds


REPO_ROOT = Path(__file__).resolve().parents[2]

from _common.file_disposition import DispositionRule, apply_rules
from _common.file_io import atomic_write_parquet, atomic_write_text
from _common.io_manifest import git_revision, primary_checkout, require_durable_paths, sha256_files, write_product_manifest
from _common.singlebeam_bias import nmad

TILE_SIZE_DEG = 10.0
MIN_TILE_EVENTS = 100
NMIN_CROSSOVERS = 10
MISFIT_FACTOR = 3.0
LARGE_UNAPPLIED_BIAS_M = 200.0
FALLBACK_NMAD_M = {"nc_x_nc": 28.62, "nc_x_xyz": 30.40, "xyz_x_xyz": 24.27}
VALIDATED_NAMED_DISPOSITIONS = {
    "odp130jr": "revert_to_raw",
    "elt18": "flag_large_unapplied_bias",
    "elt19": "flag_large_unapplied_bias",
}
TILES = (
    "lon068_lat018", "lon052_lat018", "lon058_lat012",
    "lon059_lat015", "lon004_lat033", "lon021_lat010",
)
CONTROL_COLUMNS = ["cell_id", "lon_center", "lat_center", "control_depth_m", "control_source"]


from . import disposition as SCRIPT28
from . import track_bias as SCRIPT23
from .scale_screening import SCALE_COLUMNS, TRACK_KEYS


@dataclass(frozen=True)
class DispositionPaths:
    manifest: Path
    bias: Path
    crossover: Path
    raw: Path
    adjusted: Path
    regional: Path
    controls: Path
    nested_config: Path
    quality: Path
    report: Path
    control_output: Path | None = None

    @classmethod
    def under(cls, root: Path, *, r3: bool) -> DispositionPaths:
        ncei = root / "ncei"
        derived = ncei / "derived"
        suffix = "_r3" if r3 else ""
        quality = derived / f"sb_track_quality_global{suffix}"
        controls = derived / f"sb_track_bias_1min{suffix}"
        return cls(
            ncei / "manifests/trackline_source_manifest.parquet",
            derived / f"sb_track_bias_global{suffix}/track_bias_summary.parquet",
            derived / "global_sb_crossover_audit",
            derived / f"singlebeam/file_cells_1min{suffix}",
            derived / f"singlebeam/file_cells_1min_adjusted{suffix}",
            derived / f"sb_track_quality_1min{suffix}",
            controls,
            controls / SCRIPT23.NESTED_CONFIG_PATH.name if r3 else SCRIPT23.NESTED_CONFIG_PATH,
            quality,
            (quality / "reports/step10_global_sb_final_product_report_r3.md" if r3
             else ncei / "docs/step10_global_sb_final_product_report.md"),
        )

    @classmethod
    def r4(cls, data_root: Path, output_root: Path) -> DispositionPaths:
        previous = cls.under(data_root, r3=True)
        quality = output_root / "sb_track_quality_global_r4"
        return replace(
            previous, bias=output_root / "sb_track_bias_global_r4/track_bias_summary.parquet",
            adjusted=output_root / "file_cells_1min_adjusted_r4", quality=quality,
            report=quality / "reports/step10_global_sb_final_product_report_r4.md",
            control_output=output_root / "sb_track_bias_1min_r4",
        )

    def additive_inputs(self) -> list[Path]:
        return [self.manifest, self.crossover / "crossovers.parquet", self.crossover / "nc_time_qc.parquet",
                *(self.regional / f"track_quality_{tile}.parquet" for tile in TILES)]

    def source_paths(self) -> list[Path]:
        return [self.manifest, self.bias, self.crossover, self.adjusted, self.regional,
                self.raw, self.controls, self.nested_config]

    def input_files(self) -> list[Path]:
        return [self.manifest, self.bias, self.crossover / "crossovers.parquet", self.crossover / "nc_time_qc.parquet",
                *self.adjusted.glob("*.parquet"), *self.raw.glob("*.parquet"), self.nested_config,
                *(self.regional / f"track_quality_{tile}.parquet" for tile in TILES),
                *(self.controls / f"controls_mb_only_{tile}.parquet" for tile in TILES)]

    def final_controls(self) -> list[Path]:
        return [(self.control_output or self.controls) / f"controls_mb_sb_final_{tile}.parquet" for tile in TILES]

    def output_paths(self, final_root: Path) -> list[Path]:
        return [self.quality / "track_quality.parquet", final_root, *self.final_controls(), self.report,
                self.quality / "six_region_validation.parquet"]


def disposition_provenance(paths: DispositionPaths, final_root: Path, code_commit: str,
                           input_sha256: dict[str, str]) -> dict:
    output_paths = paths.output_paths(final_root)
    output_sha256 = sha256_files([path for path in output_paths if path != final_root] + list(final_root.glob("*.parquet")))
    input_manifest, quality = str(paths.manifest.resolve()), str(output_paths[0].resolve())
    return {
        "code_commit": code_commit,
        "input_manifest": input_manifest,
        "input_manifest_sha256": input_sha256[input_manifest],
        "source_paths": [str(path.resolve()) for path in paths.source_paths()],
        "output_paths": [str(path.resolve()) for path in output_paths],
        "input_sha256": input_sha256,
        "output_sha256": output_sha256,
        "quality_sha256": output_sha256[quality],
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m ncei.trackline global-disposition", description=__doc__)
    parser.add_argument("--overwrite", action="store_true", help="replace only round-2 outputs")
    parser.add_argument("--round", choices=("_r2", "_r3", "_r4"))
    parser.add_argument("--output-root", type=Path, help="r4 processing root used by global-bias.")
    parser.add_argument("--final-output-root", type=Path, help="New final SB directory ending in the round suffix.")
    parser.add_argument("--data-root", type=Path, help="Data checkout for the frozen inputs; defaults to the primary Git checkout.")
    args = parser.parse_args(argv)
    args.round = args.round or ("_r3" if args.final_output_root else "_r2")
    if args.round == "_r4":
        if args.output_root is None or not args.output_root.resolve().name.endswith("_r4") or args.overwrite:
            parser.error("--round _r4 requires --output-root ending in _r4 and disallows --overwrite")
        args.final_output_root = args.final_output_root or args.output_root / "file_cells_1min_final_r4"
    elif args.output_root is not None or (args.round == "_r3") != (args.final_output_root is not None):
        parser.error("--round _r3 requires --final-output-root; --output-root is for _r4")
    if args.final_output_root is not None and (args.overwrite or not args.final_output_root.name.endswith(args.round)):
        parser.error(f"--final-output-root requires a new {args.round} directory and disallows --overwrite")
    if args.data_root is not None and args.final_output_root is None:
        parser.error("--data-root requires --final-output-root")
    return args


def load_track_universe(paths: DispositionPaths, raw: pd.DataFrame | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    identities = (ds.dataset(paths.adjusted, format="parquet").to_table(columns=TRACK_KEYS).to_pandas()
                  if raw is None else raw[TRACK_KEYS])
    cells = identities.drop_duplicates().copy()
    if cells["track_id"].duplicated().any():
        raise AssertionError("adjusted product must have one source identity per track")
    cells["track_id"] = cells["track_id"].astype(str)

    manifest = pd.read_parquet(paths.manifest)
    manifest = manifest.loc[manifest["instrument_class_pred"].eq("singlebeam")].copy()
    manifest["track_id"] = manifest["track_id"].astype(str)
    selected = manifest.merge(cells, on=["track_id", "source_type"], how="inner", validate="one_to_one")
    missing_ids = sorted(set(manifest["track_id"]) - set(cells["track_id"]))
    missing = manifest.loc[manifest["track_id"].isin(missing_ids)].copy()
    if missing["track_id"].duplicated().any():
        raise AssertionError("zero-cell track has more than one manifest source identity")
    universe = pd.concat([selected, missing], ignore_index=True)
    if universe["track_id"].duplicated().any() or len(universe) != manifest["track_id"].nunique():
        raise AssertionError("global quality universe does not reconcile with manifest tracks")
    cell_counts = identities["track_id"].astype(str).value_counts()
    universe["n_cells"] = universe["track_id"].map(cell_counts).fillna(0).astype(np.int64)
    return universe, cells


def event_evidence(
    events: pd.DataFrame, applied_bias: dict[str, float], selected_branch: dict[str, str],
    *, scale_by_track: dict[str, float] | None = None,
) -> pd.DataFrame:
    first_branch = events["source_type_pair"].map({
        "nc_x_nc": "nc", "nc_x_xyz": "nc", "xyz_x_xyz": "xyz",
    })
    second_branch = events["source_type_pair"].map({
        "nc_x_nc": "nc", "nc_x_xyz": "xyz", "xyz_x_xyz": "xyz",
    })
    selected = (
        events["track_id_first"].map(selected_branch).eq(first_branch)
        & events["track_id_second"].map(selected_branch).eq(second_branch)
    )
    events = events.loc[selected].copy()
    west = np.floor((events["crossing_lon"].to_numpy(dtype=float) + 180.0) / TILE_SIZE_DEG)
    south = np.floor((events["crossing_lat"].to_numpy(dtype=float) + 90.0) / TILE_SIZE_DEG)
    west = np.clip(west, 0, 35).astype(int) * 10 - 180
    south = np.clip(south, 0, 17).astype(int) * 10 - 90
    events = events.copy()
    events["threshold_tile"] = [f"lon{w:+04d}_lat{s:+03d}" for w, s in zip(west, south)]
    tile_stats = events.groupby("threshold_tile")["diff_m"].agg(n_events="size", nmad_m=nmad)
    events = events.join(tile_stats, on="threshold_tile")
    fallback = events["source_type_pair"].map(FALLBACK_NMAD_M).to_numpy(dtype=float)
    events["threshold_basis"] = np.where(events["n_events"].ge(MIN_TILE_EVENTS), "tile_nmad", "branch_pair_fallback")
    events["event_nmad_m"] = np.where(events["n_events"].ge(MIN_TILE_EVENTS), events["nmad_m"], fallback)
    events["event_threshold_m"] = MISFIT_FACTOR * events["event_nmad_m"]

    first_bias = events["track_id_first"].map(applied_bias).fillna(0.0).to_numpy(dtype=float)
    second_bias = events["track_id_second"].map(applied_bias).fillna(0.0).to_numpy(dtype=float)
    diff = events["diff_m"].to_numpy(dtype=float)
    correction = diff
    if scale_by_track is not None:
        first_scale = events.track_id_first.map(scale_by_track).fillna(1.0).to_numpy()
        second_scale = events.track_id_second.map(scale_by_track).fillna(1.0).to_numpy()
        correction = events.depth_second_m.to_numpy() / second_scale - events.depth_first_m.to_numpy() / first_scale
    first = pd.DataFrame({
        "track_id": events["track_id_first"].astype(str), "raw": -diff,
        "post": -correction - first_bias + second_bias,
        "threshold": events["event_threshold_m"], "basis": events["threshold_basis"],
        "post_threshold_ratio": np.abs(-correction - first_bias + second_bias) / events["event_threshold_m"],
    })
    second = pd.DataFrame({
        "track_id": events["track_id_second"].astype(str), "raw": diff,
        "post": correction - second_bias + first_bias,
        "threshold": events["event_threshold_m"], "basis": events["threshold_basis"],
        "post_threshold_ratio": np.abs(correction - second_bias + first_bias) / events["event_threshold_m"],
    })
    tall = pd.concat([first, second], ignore_index=True)
    return tall.groupby("track_id", sort=True).agg(
        n_crossovers=("raw", "size"),
        crossover_raw_median_abs_diff_m=("raw", lambda x: float(np.median(np.abs(x)))),
        crossover_post_median_abs_diff_m=("post", lambda x: float(np.median(np.abs(x)))),
        crossover_median_signed_diff_m=("raw", "median"),
        crossover_track_nmad_m=("raw", nmad),
        misfit_threshold_m=("threshold", "median"),
        crossover_post_threshold_ratio_median=("post_threshold_ratio", "median"),
        n_tile_threshold_events=("basis", lambda x: int(x.eq("tile_nmad").sum())),
        n_fallback_threshold_events=("basis", lambda x: int(x.eq("branch_pair_fallback").sum())),
    ).reset_index()


def regional_hard_qc(root: Path) -> tuple[set[str], pd.DataFrame]:
    frames = [pd.read_parquet(root / f"track_quality_{tile}.parquet") for tile in TILES]
    reference = pd.concat(frames, ignore_index=True)
    hard = reference.loc[reference["reason"].isin(["backward_time_steps", "zero_valid_depth_cells"]), "track_id"]
    return set(hard.astype(str)), reference


def build_quality(paths: DispositionPaths) -> tuple[pd.DataFrame, pd.DataFrame]:
    quality, reference, events, selected_branch = additive_quality(paths)
    if paths.control_output is not None:
        scales = pd.read_parquet(paths.bias, columns=[*TRACK_KEYS, *SCALE_COLUMNS])
        quality = apply_scale_actions(quality, scales)
        # Report crossover residuals for the final corrections. Arm A used additive residuals.
        offsets = quality.loc[quality.disposition.eq("correct") & quality.applied].set_index("track_id").bias_m
        factors = quality.loc[quality.scale_action.eq("correct_scale")].set_index("track_id").scale_factor
        final_evidence = event_evidence(events, offsets.to_dict(), selected_branch, scale_by_track=factors.to_dict())
        final_columns = ["crossover_post_median_abs_diff_m", "crossover_post_threshold_ratio_median"]
        quality[final_columns] = final_evidence.set_index("track_id").reindex(quality.track_id)[final_columns].to_numpy()
    return quality, reference


def apply_scale_actions(quality: pd.DataFrame, scales: pd.DataFrame) -> pd.DataFrame:
    quality = quality.merge(scales, on=TRACK_KEYS, validate="one_to_one", how="left")
    if quality.scale_action.isna().any():
        raise ValueError("Missing r4 scale decision for a singlebeam track")
    overrides = {"correct_scale": "correct", "reject_unmatched_scale": "reject"}
    disposition = quality.scale_action.map(overrides)
    quality["reason"] = quality.scale_reason.where(disposition.notna(), quality.reason)
    quality["disposition"] = disposition.fillna(quality.disposition)
    quality.loc[quality.scale_action.eq("correct_scale"), "applied"] = False
    return quality


def additive_quality(paths: DispositionPaths, *, raw: pd.DataFrame | None = None,
                     bias: pd.DataFrame | None = None) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict[str, str]]:
    universe, selected_cells = load_track_universe(paths, raw)
    bias = pd.read_parquet(paths.bias) if bias is None else bias.copy()
    bias["track_id"] = bias["track_id"].astype(str)
    applied_bias = dict(zip(bias.loc[bias["applied"], "track_id"], bias.loc[bias["applied"], "bias_m"].astype(float)))
    events = pd.read_parquet(paths.crossover / "crossovers.parquet")
    selected_branch = dict(zip(
        selected_cells["track_id"],
        np.where(selected_cells["source_type"].eq("ncei_nc"), "nc", "xyz"),
    ))
    evidence = event_evidence(events, applied_bias, selected_branch)
    qc = pd.read_parquet(paths.crossover / "nc_time_qc.parquet")
    qc["track_id"] = qc["track_id"].astype(str)
    backward = dict(zip(qc["track_id"], qc["n_backward_steps"].astype(int)))
    carried_hard_qc, reference = regional_hard_qc(paths.regional)

    quality = universe[[
        "track_id", "source_type", "source_completeness", "source_path", "source_archive", "survey_id", "n_cells"
    ]].merge(bias[[
        "track_id", "n_colocated_cells", "mb_median", "sb_median", "bias_m", "nmad_m", "applied", "gate_reason"
    ]], on="track_id", how="left", validate="one_to_one").merge(
        evidence, on="track_id", how="left", validate="one_to_one"
    )
    quality["branch"] = np.where(quality["source_type"].eq("ncei_nc"), "nc", "xyz")
    quality["n_colocated_cells"] = quality["n_colocated_cells"].fillna(0).astype(np.int64)
    quality["applied"] = quality["applied"].eq(True)
    quality["gate_reason"] = quality["gate_reason"].fillna("no_strict_mb_colocation")
    quality["n_crossovers"] = quality["n_crossovers"].fillna(0).astype(np.int64)
    quality["n_tile_threshold_events"] = quality["n_tile_threshold_events"].fillna(0).astype(np.int64)
    quality["n_fallback_threshold_events"] = quality["n_fallback_threshold_events"].fillna(0).astype(np.int64)
    quality["n_backward_time_steps"] = quality["track_id"].map(backward).fillna(0).astype(np.int64)
    quality["hard_qc_backward_time"] = quality["n_backward_time_steps"].gt(0)
    quality["hard_qc_zero_cells"] = quality["n_cells"].eq(0)
    quality["hard_qc_carried_from_six_region"] = quality["track_id"].isin(carried_hard_qc)

    rules = (
        *SCRIPT28.HARD_QC_RULES,
        DispositionRule("reject", lambda row: row.hard_qc_carried_from_six_region, "six_region_hard_qc_reject_retained"),
        *SCRIPT28.crossover_disposition_rules(
            "applied", "gate_reason", "bias_m",
            lambda row: row.n_crossovers >= NMIN_CROSSOVERS
            and np.isfinite(row.crossover_post_threshold_ratio_median)
            and row.crossover_post_threshold_ratio_median > 1.0,
            "post_correction_misfit_above_3x_global_tile_nmad",
        ),
    )
    actions = apply_rules(quality, rules, SCRIPT28.DEFAULT_DISPOSITION)
    quality[["disposition", "reason"]] = actions
    for track_id, disposition in VALIDATED_NAMED_DISPOSITIONS.items():
        selected = quality["track_id"].eq(track_id)
        if int(selected.sum()) != 1:
            raise AssertionError(f"validated named track missing or duplicated: {track_id}")
        if bool(quality.loc[selected, ["hard_qc_backward_time", "hard_qc_zero_cells"]].any(axis=None)):
            raise AssertionError(f"validated named disposition conflicts with hard QC: {track_id}")
        accepted = selected & quality.disposition.ne("reject")
        quality.loc[accepted, "disposition"] = disposition
        quality.loc[accepted, "reason"] = "six_region_named_disposition_retained"
    return quality.sort_values(["branch", "track_id"]).reset_index(drop=True), reference, events, selected_branch


def write_final_files(quality: pd.DataFrame, adjusted_root: Path, final_root: Path) -> tuple[int, int, int]:
    lookup = quality.set_index("track_id")
    n_files = n_rows = n_reverted = 0
    for path in sorted(adjusted_root.glob("*.parquet")):
        frame = pd.read_parquet(path)
        track_id = str(frame["track_id"].iloc[0])
        row = lookup.loc[track_id]
        disposition = str(row["disposition"])
        restore_raw = disposition in {"revert_to_raw", "flag_large_unapplied_bias"} and bool(
            frame["bias_applied"].iloc[0]
        )
        if restore_raw:
            frame["median_depth_m"] = frame["median_depth_m"] + float(frame["track_bias_m"].iloc[0])
            n_reverted += len(frame)
        frame["track_disposition"] = disposition
        atomic_write_parquet(frame, final_root / path.name)
        n_files += 1
        n_rows += len(frame)
    return n_files, n_rows, n_reverted


def build_controls(paths: DispositionPaths, final_root: Path, *, positive_only: bool) -> dict[str, dict[str, int]]:
    tile_size, block_size, blocks_per_axis, training_blocks = SCRIPT23.read_nested_role_config(paths.nested_config)
    geometry = SCRIPT23.sb_geometry_in_tiles(tile_size, sb_root=paths.raw)
    stats = {}
    for tile in TILES:
        allowed = SCRIPT23.select_sb_training_cells(
            geometry, tile, tile_size, block_size, blocks_per_axis, training_blocks
        )
        final = SCRIPT23.filtered_depth_read(
            final_root,
            ["track_id", "cell_id", "lon_center", "lat_center", "median_depth_m", "track_disposition"],
            allowed,
        )
        final = final.loc[final["track_disposition"].ne("reject")]
        if positive_only:
            final = final.loc[np.isfinite(final.median_depth_m) & final.median_depth_m.gt(0)]
        sb = final.groupby("cell_id", as_index=False).agg(
            lon_center=("lon_center", "first"), lat_center=("lat_center", "first"),
            control_depth_m=("median_depth_m", "median"),
        )
        sb["control_source"] = "singlebeam_final"
        mb = pd.read_parquet(paths.controls / f"controls_mb_only_{tile}.parquet")[CONTROL_COLUMNS]
        controls = SCRIPT23.combine_controls(mb, sb[CONTROL_COLUMNS])
        atomic_write_parquet(controls, (paths.control_output or paths.controls) / f"controls_mb_sb_final_{tile}.parquet")
        stats[tile] = {"mb_rows": len(mb), "sb_rows": len(sb), "total_rows": len(controls)}
    return stats


def validate_regions(quality: pd.DataFrame, reference: pd.DataFrame, *, check_named: bool = True) -> pd.DataFrame:
    comparison = reference[[
        "region", "track_id", "disposition", "reason", "step23_bias_m",
        "step23_applied", "crossover_raw_median_abs_diff_m",
        "crossover_post_median_abs_diff_m", "misfit_threshold_m",
    ]].rename(
        columns={
            "disposition": "regional_disposition", "reason": "regional_reason",
            "step23_bias_m": "regional_bias_m", "step23_applied": "regional_bias_applied",
            "crossover_raw_median_abs_diff_m": "regional_raw_misfit_m",
            "crossover_post_median_abs_diff_m": "regional_post_misfit_m",
            "misfit_threshold_m": "regional_threshold_m",
        }
    ).merge(
        quality[[
            "track_id", "disposition", "reason", "bias_m", "applied",
            "crossover_raw_median_abs_diff_m", "crossover_post_median_abs_diff_m",
            "misfit_threshold_m", "n_tile_threshold_events", "n_fallback_threshold_events",
        ]].rename(
            columns={
                "disposition": "global_disposition", "reason": "global_reason",
                "bias_m": "global_bias_m", "applied": "global_bias_applied",
                "crossover_raw_median_abs_diff_m": "global_raw_misfit_m",
                "crossover_post_median_abs_diff_m": "global_post_misfit_m",
                "misfit_threshold_m": "global_threshold_m",
            }
        ), on="track_id", how="left", validate="many_to_one"
    )
    comparison["matched"] = comparison["regional_disposition"].eq(comparison["global_disposition"])
    for track_id, expected in (VALIDATED_NAMED_DISPOSITIONS.items() if check_named else ()):
        actual = quality.loc[quality["track_id"].eq(track_id), ["disposition", "reason"]]
        if len(actual) != 1 or not (
            actual.disposition.iloc[0] == expected
            or (actual.disposition.iloc[0] == "reject"
                and actual.reason.iloc[0] == "post_correction_misfit_above_3x_global_tile_nmad")
        ):
            raise AssertionError(f"named-track disposition mismatch: {track_id}")
    hard = reference.loc[reference["reason"].isin(["backward_time_steps", "zero_valid_depth_cells"]), "track_id"].unique()
    if not quality.set_index("track_id").loc[hard, "disposition"].eq("reject").all():
        raise AssertionError("a six-region hard-QC rejection was not retained")
    return comparison


def fmt(value: float) -> str:
    return "NA" if pd.isna(value) else f"{value:.2f}"


def write_report(quality: pd.DataFrame, comparison: pd.DataFrame, controls: dict[str, dict[str, int]],
                 product_meta: dict, report_path: Path, final_root: Path) -> None:
    counts = quality["disposition"].value_counts()
    lines = [
        f"# 全球单波束最终产品（{product_meta['round']}）", "",
        f"生成时间：{product_meta['created_at']}  ",
        f"输入航迹清单 SHA-256：`{product_meta['input_manifest_sha256']}`", "",
        "## 全球处置结果", "",
        "| 处置 | 航迹数 |", "| --- | ---: |",
    ]
    for name in ("correct", "keep_raw", "revert_to_raw", "reject", "flag_large_unapplied_bias"):
        lines.append(f"| `{name}` | {int(counts.get(name, 0)):,} |")
    r4 = product_meta["round"] == "_r4"
    lines.extend([
        "", f"质量表共 {len(quality):,} 条航迹，与航迹清单中的单波束航迹 ID 数一致。",
        ("常数偏差处置的" if r4 else "") + "阈值按交叉点所在 10° 格计算：格内至少 100 个事件时使用该格全部交叉点的 NMAD；否则按 nc×nc、nc×xyz、xyz×xyz 分别使用 28.62、30.40、24.27 m。跨格航迹逐事件计算改正后绝对差与事件阈值之比；至少 10 个交叉点且该比值的中位数大于 1 时拒绝。表中的 `misfit_threshold_m` 是事件阈值中位数，供解释而不直接参与判定。",
        "交叉点超限优先于未施加的大偏差标记；只有交叉点未超限的航迹可获 `flag_large_unapplied_bias`。",
        "", "## 六区验证", "",
        "odp130jr、elt18 和 elt19 未被拒绝时保留六区验证结论；六区既有 hard-QC 拒绝均保持 `reject`。",
        "", "| 六区表行数 | disposition 相同 | disposition 不同 |", "| ---: | ---: | ---: |",
        f"| {len(comparison)} | {int(comparison['matched'].sum())} | {int((~comparison['matched']).sum())} |", "",
    ])
    differences = comparison.loc[~comparison["matched"]]
    if len(differences):
        lines.extend(["其余差异来自 10° 格阈值、全局交叉点汇总、全局偏差估计或跨区域保留的 hard-QC 拒绝；完整的新旧证据列保存在六区核对表：", "", "| 区域 | 航迹 | 六区处置 | 全球处置 | 全球理由 | 全球阈值 (m) |", "| --- | --- | --- | --- | --- | ---: |"])
        for row in differences.itertuples(index=False):
            lines.append(f"| {row.region} | {row.track_id} | {row.regional_disposition} | {row.global_disposition} | {row.global_reason} | {fmt(row.global_threshold_m)} |")
        lines.append("")
    lines.extend(["六区最终控制表：", "", "| 区域 | MB 行 | SB 行 | 总行数 |", "| --- | ---: | ---: | ---: |"])
    for tile in TILES:
        item = controls[tile]
        lines.append(f"| {tile} | {item['mb_rows']} | {item['sb_rows']} | {item['total_rows']} |")
    lines.extend([
        "", "## 下游使用", "",
        f"有严格多波束格子的地方使用严格多波束；其余位置读取 `{final_root}`，并过滤 `track_disposition != 'reject'`。"
        + ("只使用有限正水深与合法分箱的格。" if product_meta["round"] in {"_r3", "_r4"} else ""),
        "最终格子产品没有删除任何输入行。`correct` 保留偏差改正，`revert_to_raw` 恢复原始深度，其他处置保留进入本阶段时的适用值；被拒航迹仍在产品内，供审计和重新判断。",
    ])
    if r4:
        lines.extend(["", "比例筛选以常数偏差处置为参考。匹配换算比例的航迹施加比例改正；"
                      "无法匹配且达到粗差率门槛的航迹标为拒收。航迹计数见 `product_manifest.json` 的 `scale_actions`。"])
    atomic_write_text("\n".join(lines) + "\n", report_path)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    versioned = args.round != "_r2"
    r4 = args.round == "_r4"
    data_root = (args.data_root or primary_checkout(REPO_ROOT)).resolve() if versioned else REPO_ROOT
    paths = (DispositionPaths.r4(data_root, args.output_root.resolve()) if r4
             else DispositionPaths.under(data_root, r3=versioned))
    final_root = (args.final_output_root if versioned else data_root / "ncei/derived/singlebeam/file_cells_1min_final_r2").resolve()
    round_name = args.round.removeprefix("_")
    quality_path = paths.quality / "track_quality.parquet"
    comparison_path = paths.quality / "six_region_validation.parquet"
    product_manifest_path = paths.quality / "product_manifest.json"
    expected_controls = paths.final_controls()
    complete = (
        quality_path.exists() and comparison_path.exists()
        and product_manifest_path.exists() and paths.report.exists()
        and len(list(final_root.glob("*.parquet"))) == len(list(paths.adjusted.glob("*.parquet")))
        and all(path.exists() for path in expected_controls)
    )
    if complete and not args.overwrite and not versioned:
        print("Global SB final r2 outputs already exist; no files changed.")
        return 0
    if not args.overwrite and any(path.exists() for path in
                                  [*paths.output_paths(final_root), product_manifest_path]):
        raise SystemExit(f"Global SB {round_name} outputs already exist; preserve them and inspect the run paths.")
    input_files = paths.input_files()
    require_durable_paths(REPO_ROOT, [*paths.source_paths(), *input_files, *paths.output_paths(final_root)])
    code_commit = git_revision(REPO_ROOT)
    input_sha256 = sha256_files(input_files)
    quality, reference = build_quality(paths)
    atomic_write_parquet(quality, quality_path)
    n_files, n_rows, n_reverted = write_final_files(quality, paths.adjusted, final_root)
    controls = build_controls(paths, final_root, positive_only=versioned)
    comparison = validate_regions(quality, reference, check_named=False) if r4 else validate_regions(quality, reference)
    atomic_write_parquet(comparison, comparison_path)
    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    command_args = (["--data-root", str(data_root), "--final-output-root", str(final_root)]
                    if versioned else ["--overwrite"] if args.overwrite else [])
    if r4:
        command_args += ["--round", args.round, "--output-root", str(args.output_root.resolve())]
    manifest = {
        "name": f"global_singlebeam_final_{round_name}", "round": args.round if versioned else "r2", "created_at": created_at,
        "created_by": shlex.join([sys.executable, "-m", "ncei.trackline", "global-disposition", *command_args]),
        "input_manifest_sha256": input_sha256[str(paths.manifest.resolve())],
        "counts": {"quality_tracks": len(quality), "final_files": n_files, "final_rows": n_rows, "reverted_rows": n_reverted, "dispositions": quality["disposition"].value_counts().to_dict()},
        "threshold_rule": "event-wise 3 x per-10-degree-tile crossover NMAD for tiles with >=100 selected-source events; otherwise PRD branch-pair fallback; reject when median(abs(post residual)/event threshold)>1",
        "depth_unit": "m, positive down", "randomness": "none", "gebco": "not used", "regional_mrar": "excluded",
    }
    write_report(quality, comparison, controls, manifest, paths.report, final_root)
    manifest.update(disposition_provenance(paths, final_root, code_commit, input_sha256))
    if r4:
        manifest["scale_actions"] = quality.scale_action.value_counts().to_dict()
    write_product_manifest(product_manifest_path, manifest)
    if versioned:
        write_product_manifest(final_root / "product_manifest.json", manifest)
    validation = "six-region validation completed" if r4 else "named validation passed"
    print(f"Wrote {len(quality)} quality rows, {n_files} final files / {n_rows} cells; {validation}.")
    return 0
