"""Combine JAMSTEC primary, quality-controlled swath and legacy XYZ multibeam."""

from __future__ import annotations

import json
import logging
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from _common.cells import compute_lat_band, encode_cell_key
from _common.file_io import atomic_write_parquet
from _common.io_manifest import git_revision, require_durable_paths, sha256_file, sha256_files, write_product_manifest
from ncei.swath.source_layers import SOURCE_COLUMNS, SOURCE_VIEWS

from .validation_cells import JAMSTEC_PRIMARY_PATH, JAMSTEC_TIER_MAP, REPO_ROOT, load_jamstec_primary
from .validation_products import CORE_COLUMNS, core_frame

SWATH_COLUMNS = [
    "cell_id", "lon_bin", "lat_bin", "lon_center", "lat_center", "median_depth_m",
    "quality_tier", "validation_weight", "n_cruises", "n_file_cells", "n_points_total",
    "vertical_datum_unharmonized",
]
EXTRA_COLUMNS = ["ncei_swath_median_depth_m", "n_cruises_ncei_swath", "vertical_datum_unharmonized"]


R4_SOURCE_COLUMNS = [*SOURCE_COLUMNS, "swath_source_archives", "swath_source_licenses"]
STRICT_NAME = "strict_primary_multibeam_cells.parquet"
SWATH_NAME = "combined_cells_1min.parquet"


def grid_keys(frame: pd.DataFrame) -> np.ndarray:
    if not (frame.lon_bin.between(0, 21599) & frame.lat_bin.between(0, 10799)).all():
        raise ValueError("Strict MB input contains out-of-range 1-arcminute bins")
    return encode_cell_key(frame.lon_bin.to_numpy(), frame.lat_bin.to_numpy())


def normalized_cruise(cruise: str) -> str:
    return re.sub("[^A-Z0-9]", "", cruise.upper())


def combine_multibeam(jamstec: pd.DataFrame, swath: pd.DataFrame, legacy: pd.DataFrame) -> pd.DataFrame:
    swath_keys, jamstec_keys, legacy_keys = (pd.Index(grid_keys(frame)) for frame in (swath, jamstec, legacy))
    if not all(keys.is_unique for keys in (swath_keys, jamstec_keys, legacy_keys)):
        raise ValueError("Strict MB input has duplicate grid cells")
    if set(swath.quality_tier.unique()) - set(JAMSTEC_TIER_MAP):
        raise ValueError("Unexpected swath quality tier")

    matching_swath = swath_keys.get_indexer(jamstec_keys)
    swath_at_jamstec = swath[["median_depth_m", "n_cruises"]].reset_index(drop=True).reindex(matching_swath)
    jamstec = jamstec[CORE_COLUMNS].assign(
        source_dataset="JAMSTEC", final_primary_source="jamstec",
        precedence_resolution=np.where(matching_swath >= 0, "jamstec_over_ncei_swath", ""),
        ncei_swath_median_depth_m=swath_at_jamstec.median_depth_m.to_numpy(),
        n_cruises_ncei_swath=pd.array(swath_at_jamstec.n_cruises, dtype="Int64"),
        vertical_datum_unharmonized=jamstec.representative_depth_m.le(200),
    )
    legacy_fill = legacy.loc[~(legacy_keys.isin(swath_keys) | legacy_keys.isin(jamstec_keys)), CORE_COLUMNS].assign(
        ncei_swath_median_depth_m=np.nan,
        n_cruises_ncei_swath=lambda frame: pd.array(np.full(len(frame), np.nan), dtype="Int64"),
        vertical_datum_unharmonized=lambda frame: frame.representative_depth_m.le(200),
    )
    swath_fill = swath.loc[~swath_keys.isin(jamstec_keys)].rename(columns={
        "median_depth_m": "representative_depth_m", "n_cruises": "n_tracks",
        "n_file_cells": "n_track_cells", "n_points_total": "n_points_pass_total",
    })
    swath_fill = core_frame(swath_fill.assign(
        lat_band_10deg=lambda frame: compute_lat_band(frame.lat_center, nullable=True),
        source_provider="ncei_swath", branch="multibeam_ncei", branch_role="multibeam_primary",
        source_dataset="NCEI_swath", final_primary_source="ncei_swath",
        quality_tier=lambda frame: frame.quality_tier.map(JAMSTEC_TIER_MAP),
        evidence_class="file_qc", low_evidence_flag=lambda frame: frame.quality_tier.eq("low_confidence"),
        enforced_rules_version="swath_cross_cruise_tvu",
        merge_version="swath_file_then_cruise_median",
    ))
    swath_fill["ncei_swath_median_depth_m"] = swath_fill.representative_depth_m
    swath_fill["n_cruises_ncei_swath"] = swath_fill.n_tracks
    swath_fill["vertical_datum_unharmonized"] = swath.loc[swath_fill.index, "vertical_datum_unharmonized"]
    result = pd.concat([jamstec, swath_fill, legacy_fill], ignore_index=True)
    result["validation_product_version"] = "ncei_validation_cells_r3"
    if not (np.isfinite(result.representative_depth_m) & result.representative_depth_m.gt(0)).all():
        raise ValueError("Strict MB input contains nonpositive or nonfinite depths")
    return result[CORE_COLUMNS + EXTRA_COLUMNS]


def combine_r4_multibeam(jamstec: pd.DataFrame, swath: pd.DataFrame, legacy: pd.DataFrame,
                         jamstec_iqr: pd.Series) -> pd.DataFrame:
    """Apply precedence independently for each set of eligible swath observations."""
    result = combine_multibeam(jamstec, swath, legacy)
    swath_lookup = swath.set_index("cell_id")
    is_swath = result.source_provider.eq("ncei_swath")
    for name in ("source_archives", "source_licenses"):
        result[f"swath_{name}"] = result.cell_id.map(swath_lookup[name])
    result["source_archives"] = np.where(result.source_provider.eq("jamstec"), "jamstec", "ncei")
    result["source_licenses"] = np.where(result.source_provider.eq("jamstec"), "unknown", "public_domain")
    for name in ("source_archives", "source_licenses"):
        result.loc[is_swath, name] = result.loc[is_swath, f"swath_{name}"]
    for flag in ("has_mgds", "has_cc_by_nc_sa"):
        result[flag] = is_swath & result.cell_id.map(swath_lookup[flag]).eq(True)
    for name in ("source_provider", "final_primary_source"):
        archives = result.loc[is_swath, "source_archives"]
        providers = archives.where(~archives.str.contains("|", regex=False), "multi_archive") + "_swath"
        result.loc[is_swath, name] = providers
    result.loc[is_swath, "source_dataset"] = result.loc[is_swath, "source_provider"]
    result.loc[result.precedence_resolution.eq("jamstec_over_ncei_swath"), "precedence_resolution"] = "jamstec_over_swath"
    swath_iqr = result.cell_id.map(swath_lookup.iqr_depth_between_file_cells_m).fillna(0.0)
    jam_iqr = result.cell_id.map(jamstec_iqr).fillna(0.0)
    result["mb_file_sigma_m"] = np.maximum(swath_iqr, jam_iqr) / 1.349
    result["validation_product_version"] = "ncei_validation_cells_r4"
    return result


def build_r4(args, output: Path, data: Path) -> int:
    qc_root = args.swath_qc_root.resolve()
    qc_manifest = qc_root / "run_parameters.json"
    metadata = json.loads(qc_manifest.read_text())
    if metadata.get("round") != "_r4" or metadata["policy"] != "tvu":
        raise ValueError(f"Expected r4 TVU swath grids: {qc_manifest}")
    jamstec_path = data / JAMSTEC_PRIMARY_PATH.relative_to(REPO_ROOT)
    legacy_path = data / f"ncei/derived/validation_cells_1min/{STRICT_NAME}"
    sources = [view.path(qc_root / SWATH_NAME) for view in SOURCE_VIEWS]
    inputs = [jamstec_path, legacy_path, qc_manifest, *sources]
    require_durable_paths(REPO_ROOT, [*inputs, output])
    input_digests = sha256_files(inputs)
    jamstec = load_jamstec_primary("full", logging.getLogger(__name__), path=jamstec_path)
    jamstec_iqr = pd.read_parquet(jamstec_path, columns=["cell_id", "iqr_depth_between_file_cells"])
    jamstec_iqr = jamstec_iqr.set_index("cell_id", verify_integrity=True).iqr_depth_between_file_cells
    legacy = pd.read_parquet(legacy_path, filters=[("source_provider", "==", "ncei_multibeam")])
    output.mkdir(parents=True)
    counts = {}
    for view, path in zip(SOURCE_VIEWS, sources):
        swath = pd.read_parquet(path, columns=[*SWATH_COLUMNS, *SOURCE_COLUMNS, "iqr_depth_between_file_cells_m"])
        strict = combine_r4_multibeam(jamstec, swath, legacy, jamstec_iqr)
        target = view.path(output / STRICT_NAME)
        atomic_write_parquet(strict, target)
        counts[target.name] = strict.source_provider.value_counts().to_dict()
    targets = [view.path(output / STRICT_NAME) for view in SOURCE_VIEWS]
    write_product_manifest(output / "product_manifest.json", {
        "round": "_r4", "created_at": datetime.now(timezone.utc).isoformat(), "code_commit": git_revision(REPO_ROOT),
        "input_sha256": input_digests, "output_sha256": sha256_files(targets),
        "precedence": ["jamstec", "swath", "ncei_multibeam"], "source_views": counts,
        "swath_rep_depth": "median of retained file-cell medians per survey, then median of survey medians",
        "legacy_xyz_policy": "validated legacy depths fill cells unoccupied by JAMSTEC and eligible swath",
    })
    print(counts[STRICT_NAME])
    return 0


def build_and_write(args) -> int:
    output = args.strict_output_root.resolve()
    if output.exists():
        raise FileExistsError(output)
    data = args.data_root.resolve()
    if getattr(args, "round", "_r3") == "_r4":
        return build_r4(args, output, data)
    derived = data / "ncei/derived"
    swath_path = args.swath_qc_root / "combined_cells_1min.parquet"
    qc_manifest = args.swath_qc_root / "run_parameters.json"
    if json.loads(qc_manifest.read_text())["policy"] != "tvu":
        raise ValueError(f"Expected TVU quality-controlled swath grid: {qc_manifest}")
    jamstec_path = data / JAMSTEC_PRIMARY_PATH.relative_to(REPO_ROOT)
    legacy_path = derived / "validation_cells_1min/strict_primary_multibeam_cells.parquet"
    legacy_files = sorted((derived / "multibeam/file_cells_1min").glob("*__xyz.parquet"))
    if not legacy_files:
        raise FileNotFoundError("Legacy XYZ file-cell branches not found")
    cruises = pd.read_parquet(args.swath_cruises, columns=["cruise", "status", "n_cells"])
    decoded = cruises.loc[cruises.status.eq("completed") & cruises.n_cells.gt(0), "cruise"]
    decoded_by_normalized_name = {normalized_cruise(cruise): cruise for cruise in decoded}
    duplicate_files = {
        path: decoded_by_normalized_name[normalized_cruise(path.stem.removesuffix("__xyz"))]
        for path in legacy_files if normalized_cruise(path.stem.removesuffix("__xyz")) in decoded_by_normalized_name
    }
    old_cells = pd.read_parquet(legacy_path, filters=[("source_provider", "==", "ncei_multibeam")])
    same_cruise_cells = {
        cell for path in duplicate_files for cell in pd.read_parquet(path, columns=["cell_id"]).cell_id
    }
    legacy = old_cells.loc[~old_cells.cell_id.isin(same_cruise_cells)]
    swath = pd.read_parquet(swath_path, columns=SWATH_COLUMNS)
    jamstec = load_jamstec_primary("full", logging.getLogger(__name__), path=jamstec_path)
    strict = combine_multibeam(jamstec, swath, legacy)
    output.mkdir(parents=True)
    target = output / "strict_primary_multibeam_cells.parquet"
    atomic_write_parquet(strict, target)
    inputs = [jamstec_path, swath_path, qc_manifest, legacy_path, args.swath_cruises, *duplicate_files]
    counts = strict.groupby(["source_provider", "quality_tier"], sort=True).size().unstack(fill_value=0)
    write_product_manifest(output / "product_manifest.json", {
        "round": "_r3", "created_at": datetime.now(timezone.utc).isoformat(),
        "code_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, text=True).strip(),
        "input_sha256": {str(path.resolve()): sha256_file(path) for path in inputs},
        "output_sha256": sha256_file(target),
        "precedence": ["jamstec", "ncei_swath", "ncei_multibeam"],
        "swath_rep_depth": "median of cruise medians; each cruise median is over retained file-cell medians",
        "legacy_xyz_archived_cruise_duplicates": {path.name: cruise for path, cruise in duplicate_files.items()},
        "legacy_xyz_removed_same_cruise_cells": len(old_cells) - len(legacy),
        "legacy_xyz_superseded_by_cell_precedence": len(legacy) - int(strict.source_provider.eq("ncei_multibeam").sum()),
        "jamstec_swath_overlap_cells": int(strict.precedence_resolution.eq("jamstec_over_ncei_swath").sum()),
        "rows": len(strict), "tier_counts": counts.to_dict(orient="index"),
    })
    print(counts.to_string())
    return 0
