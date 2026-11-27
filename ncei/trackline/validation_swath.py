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
from _common.io_manifest import sha256_file, write_product_manifest

from .validation_cells import JAMSTEC_PRIMARY_PATH, JAMSTEC_TIER_MAP, REPO_ROOT, load_jamstec_primary
from .validation_products import CORE_COLUMNS, core_frame

SWATH_COLUMNS = [
    "cell_id", "lon_bin", "lat_bin", "lon_center", "lat_center", "median_depth_m",
    "quality_tier", "validation_weight", "n_cruises", "n_file_cells", "n_points_total",
    "vertical_datum_unharmonized",
]
EXTRA_COLUMNS = ["ncei_swath_median_depth_m", "n_cruises_ncei_swath", "vertical_datum_unharmonized"]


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


def build_and_write(args) -> int:
    output = args.strict_output_root.resolve()
    if output.exists():
        raise FileExistsError(output)
    data = args.data_root.resolve()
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
