#!/usr/bin/env python3
"""Build an immutable merged global 1-arcminute ship grid.

Run from the repository root with the analysis environment. Strict multibeam
wins wherever present; non-rejected final singlebeam fills other cells.
"""

from __future__ import annotations

import argparse
import json
import shlex
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.dataset as ds


REPO_ROOT = Path(__file__).resolve().parents[2]

from _common.file_io import atomic_write_parquet, atomic_write_text
from _common.io_manifest import git_revision, require_durable_paths, sha256_files, write_product_manifest
from ncei.swath.source_layers import SOURCE_VIEWS
from .validation_swath import R4_SOURCE_COLUMNS
NCEI_ROOT = REPO_ROOT / "ncei"
MB_PATH = NCEI_ROOT / "derived/validation_cells_1min/strict_primary_multibeam_cells.parquet"
SB_ROOT = NCEI_ROOT / "derived/singlebeam/file_cells_1min_final_r2"
OUTPUT_ROOT = NCEI_ROOT / "derived/global_grid_1min_r2"
REPORT_PATH = NCEI_ROOT / "docs/step10_global_sb_products_report.md"
ROUND = "_r2"
SPOT_SEED = 20260903
OUTPUT_COLUMNS = [
    "cell_id", "lon_bin", "lat_bin", "lon_center", "lat_center", "depth_m",
    "source_layer", "sb_median_depth_m", "n_tracks_sb", "round",
]
R3_MB_COLUMNS = [
    "source_provider", "ncei_swath_median_depth_m", "n_cruises_ncei_swath", "vertical_datum_unharmonized",
]


def read_strict_mb(mb_path: Path, *, r3: bool, r4: bool = False) -> pd.DataFrame:
    mb = pd.read_parquet(mb_path, columns=[
        "cell_id", "lon_bin", "lat_bin", "lon_center", "lat_center", "representative_depth_m",
        *(R3_MB_COLUMNS if r3 else []), *(R4_SOURCE_COLUMNS if r4 else []),
    ])
    if mb["cell_id"].duplicated().any():
        raise AssertionError("strict MB cell_id is not unique")
    return mb


def load_inputs(mb_path: Path, sb_root: Path, *, r3: bool, r4: bool = False) -> tuple[pd.DataFrame, pd.DataFrame, list[Path]]:
    mb = read_strict_mb(mb_path, r3=r3, r4=r4)
    sb_files = sorted(sb_root.glob("*.parquet"))
    if not sb_files:
        raise FileNotFoundError(f"no final SB parquet files under {sb_root}")
    sb = ds.dataset([str(path) for path in sb_files], format="parquet").to_table(
        columns=[
            "track_id", "cell_id", "lon_bin", "lat_bin", "lon_center",
            "lat_center", "median_depth_m", "track_disposition",
        ]
    ).to_pandas()
    if sb.duplicated(["track_id", "cell_id"]).any():
        raise AssertionError("final SB track/cell identity is not unique")
    if not np.isfinite(mb["representative_depth_m"]).all():
        raise AssertionError("strict MB contains non-finite representative depth")
    accepted = sb.loc[sb["track_disposition"].ne("reject")].copy()
    if not r3 and not np.isfinite(accepted["median_depth_m"]).all():
        raise AssertionError("accepted final SB contains non-finite median depth")
    return mb, accepted, sb_files


def valid_bins(frame: pd.DataFrame) -> pd.Series:
    return frame.lon_bin.between(0, 21599) & frame.lat_bin.between(0, 10799)


def positive_sb_cells(sb: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    reason = np.select(
        [~valid_bins(sb), ~np.isfinite(sb.median_depth_m), sb.median_depth_m.le(0)],
        ["out_of_range_bin", "nonfinite_final_depth", "nonpositive_final_depth"],
        default="",
    )
    kept = reason == ""
    removed = sb.loc[~kept].assign(removal_reason=reason[~kept])
    return sb.loc[kept], removed


def aggregate_sb(sb: pd.DataFrame) -> pd.DataFrame:
    grouped = sb.groupby("cell_id", sort=True, observed=True)
    summary = grouped.agg(
        lon_bin=("lon_bin", "first"), lat_bin=("lat_bin", "first"),
        lon_center=("lon_center", "first"), lat_center=("lat_center", "first"),
        sb_median_depth_m=("median_depth_m", "median"),
        n_tracks_sb=("track_id", "nunique"),
        n_lon_bin=("lon_bin", "nunique"), n_lat_bin=("lat_bin", "nunique"),
        n_lon_center=("lon_center", "nunique"), n_lat_center=("lat_center", "nunique"),
    ).reset_index()
    if summary[["n_lon_bin", "n_lat_bin", "n_lon_center", "n_lat_center"]].ne(1).any().any():
        raise AssertionError("one SB cell_id maps to inconsistent grid coordinates")
    return summary.drop(columns=["n_lon_bin", "n_lat_bin", "n_lon_center", "n_lat_center"])


def merge_layers(mb: pd.DataFrame, sb: pd.DataFrame, *, round_label: str = ROUND) -> pd.DataFrame:
    mb = mb.rename(columns={
        "lon_bin": "mb_lon_bin", "lat_bin": "mb_lat_bin",
        "lon_center": "mb_lon_center", "lat_center": "mb_lat_center",
        "representative_depth_m": "mb_depth_m",
    })
    sb = sb.rename(columns={
        "lon_bin": "sb_lon_bin", "lat_bin": "sb_lat_bin",
        "lon_center": "sb_lon_center", "lat_center": "sb_lat_center",
    })
    merged = mb.merge(sb, on="cell_id", how="outer", validate="one_to_one", indicator=True)
    overlap = merged["_merge"].eq("both")
    if not (
        merged.loc[overlap, "mb_lon_bin"].eq(merged.loc[overlap, "sb_lon_bin"]).all()
        and merged.loc[overlap, "mb_lat_bin"].eq(merged.loc[overlap, "sb_lat_bin"]).all()
        and np.allclose(merged.loc[overlap, "mb_lon_center"], merged.loc[overlap, "sb_lon_center"], rtol=0, atol=1e-12)
        and np.allclose(merged.loc[overlap, "mb_lat_center"], merged.loc[overlap, "sb_lat_center"], rtol=0, atol=1e-12)
    ):
        raise AssertionError("MB/SB overlap cell coordinates disagree")
    has_mb = merged["mb_depth_m"].notna()
    out = pd.DataFrame({
        "cell_id": merged["cell_id"].astype(str),
        "lon_bin": merged["mb_lon_bin"].where(has_mb, merged["sb_lon_bin"]).astype(np.int64),
        "lat_bin": merged["mb_lat_bin"].where(has_mb, merged["sb_lat_bin"]).astype(np.int64),
        "lon_center": merged["mb_lon_center"].where(has_mb, merged["sb_lon_center"]).astype(float),
        "lat_center": merged["mb_lat_center"].where(has_mb, merged["sb_lat_center"]).astype(float),
        "depth_m": merged["mb_depth_m"].where(has_mb, merged["sb_median_depth_m"]).astype(float),
        "source_layer": np.where(has_mb, "multibeam_strict", "singlebeam_final"),
        "sb_median_depth_m": merged["sb_median_depth_m"].astype(float),
        "n_tracks_sb": merged["n_tracks_sb"].astype("Int64"),
        "round": round_label,
    })
    if out["cell_id"].duplicated().any() or not np.isfinite(out["depth_m"]).all():
        raise AssertionError("merged grid has duplicate cells or non-finite primary depths")
    if round_label in {"_r3", "_r4"}:
        out["source_provider"] = merged.source_provider.fillna("ncei_singlebeam")
        out["ncei_swath_median_depth_m"] = merged.ncei_swath_median_depth_m
        out["n_cruises_ncei_swath"] = merged.n_cruises_ncei_swath.astype("Int64")
        out["is_shallow"] = out.depth_m.le(200)
        out["vertical_datum_unharmonized"] = out.is_shallow | merged.vertical_datum_unharmonized.eq(True)
    if round_label == "_r4":
        out["source_archives"] = merged.source_archives.fillna("ncei")
        out["source_licenses"] = merged.source_licenses.fillna("public_domain")
        for name in ("has_mgds", "has_cc_by_nc_sa"):
            out[name] = merged[name].eq(True)
        for name in ("swath_source_archives", "swath_source_licenses"):
            out[name] = merged[name]
    return out


def spot_checks(grid: pd.DataFrame, mb: pd.DataFrame) -> dict[str, list[dict]]:
    mb_depth = mb.set_index("cell_id")["representative_depth_m"]
    strict = grid.loc[grid["source_layer"].eq("multibeam_strict")]
    overlap = strict.loc[strict["sb_median_depth_m"].notna()]
    sb_only = grid.loc[grid["source_layer"].eq("singlebeam_final")]
    if min(len(strict), len(overlap), len(sb_only)) < 5:
        raise AssertionError("not enough cells for required spot checks")

    records: dict[str, list[dict]] = {}
    for name, frame in (("strict_mb", strict), ("overlap", overlap), ("sb_only", sb_only)):
        sample = frame.sample(n=5, random_state=SPOT_SEED).sort_values("cell_id")
        rows = []
        for row in sample.itertuples(index=False):
            if name in {"strict_mb", "overlap"}:
                expected = float(mb_depth.loc[row.cell_id])
                if not np.isclose(row.depth_m, expected, rtol=0, atol=1e-12):
                    raise AssertionError(f"MB spot check failed: {row.cell_id}")
            else:
                expected = float(row.sb_median_depth_m)
                if row.source_layer != "singlebeam_final" or not np.isclose(row.depth_m, expected, rtol=0, atol=1e-12):
                    raise AssertionError(f"SB-only spot check failed: {row.cell_id}")
            if name == "overlap" and (pd.isna(row.sb_median_depth_m) or pd.isna(row.n_tracks_sb)):
                raise AssertionError(f"overlap diagnostic missing: {row.cell_id}")
            rows.append({
                "cell_id": row.cell_id, "depth_m": float(row.depth_m),
                "expected_depth_m": expected,
                "sb_median_depth_m": None if pd.isna(row.sb_median_depth_m) else float(row.sb_median_depth_m),
                "passed": True,
            })
        records[name] = rows
    return records


def write_partitions(grid: pd.DataFrame, output: Path) -> dict[int, int]:
    bands = np.floor(grid["lat_center"].to_numpy(dtype=float) / 10.0).astype(int) * 10
    bands = np.clip(bands, -90, 80)
    grid = grid.assign(lat_band_10deg=bands)
    counts = {}
    for band, part in grid.groupby("lat_band_10deg", sort=True):
        path = output / f"lat_band_10deg={int(band)}" / "part-00000.parquet"
        path.parent.mkdir(parents=True, exist_ok=False)
        part[grid.columns.drop("lat_band_10deg")].to_parquet(path, index=False, engine="pyarrow")
        counts[int(band)] = len(part)
    return counts


def grid_output_files(output: Path, bands, *, r3: bool) -> list[Path]:
    partitions = [output / f"lat_band_10deg={band}" / "part-00000.parquet" for band in bands]
    if r3:
        partitions.append(output / "_diagnostics/rejected_sb_cells.parquet")
    return partitions


def append_report(manifest: dict) -> None:
    heading = "## Global merged 1-arcminute grid r2"
    current = REPORT_PATH.read_text(encoding="utf-8")
    if heading in current:
        current = current.split(heading, 1)[0].rstrip()
    counts = manifest["counts"]
    lines = [
        "", heading, "",
        f"Generated: {manifest['created_at']}",
        f"Command: `{manifest['created_by']}`", "",
        f"The merged product contains {counts['total_rows']:,} unique 1-arcminute ship cells: "
        f"{counts['multibeam_strict']:,} use strict multibeam and "
        f"{counts['singlebeam_final']:,} are filled by non-rejected final singlebeam. "
        f"There are {counts['overlap_cells']:,} overlap cells; their primary depth is strict multibeam "
        "and their singlebeam median remains in `sb_median_depth_m`.", "",
        "| latitude band | rows |", "| ---: | ---: |",
    ]
    for band, count in sorted(manifest["latitude_band_rows"].items(), key=lambda item: int(item[0])):
        lines.append(f"| {band} | {count:,} |")
    lines.extend(["", "All 15 fixed-seed spot checks passed: five strict-MB cells, five overlap cells, and five SB-only cells.", ""])
    atomic_write_text(current.rstrip() + "\n" + "\n".join(lines), REPORT_PATH)


def write_source_views(mb_path: Path, sb: pd.DataFrame, output: Path) -> tuple[dict, list[Path]]:
    """Merge each filtered strict MB view with the same accepted SB track cells."""
    views, files = {}, []
    for view in SOURCE_VIEWS[1:]:
        root = output / "_source_views" / view.suffix.removeprefix("_")
        mb = read_strict_mb(view.path(mb_path), r3=True, r4=True)
        if not (valid_bins(mb) & np.isfinite(mb.representative_depth_m) & mb.representative_depth_m.gt(0)).all():
            raise ValueError(f"Invalid strict MB in {view.path(mb_path)}")
        grid = merge_layers(mb, sb, round_label="_r4")
        bands = write_partitions(grid, root)
        files.extend(grid_output_files(root, bands, r3=False))
        views[root.name] = {
            "root": str(root), "rows": len(grid), "by_layer": grid.source_layer.value_counts().to_dict(),
            "strict_mb": str(view.path(mb_path)), "latitude_band_rows": bands,
        }
    return views, files


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ncei.trackline global-grid", description=__doc__)
    parser.add_argument("--round", choices=("_r2", "_r3", "_r4"), default=ROUND)
    parser.add_argument("--strict-mb", type=Path)
    parser.add_argument("--final-sb", type=Path)
    parser.add_argument("--output-root", type=Path)
    args = parser.parse_args(argv)
    versioned = args.round != "_r2"
    r4 = args.round == "_r4"
    paths = (args.strict_mb, args.final_sb, args.output_root)
    if (versioned and not all(paths)) or (not versioned and any(paths)):
        parser.error("provide --strict-mb, --final-sb and --output-root together with --round _r3 or _r4")
    mb_path, sb_root, output = tuple(path.resolve() for path in paths) if versioned else (MB_PATH, SB_ROOT, OUTPUT_ROOT)
    if versioned and not output.name.endswith(args.round):
        parser.error(f"the new output directory name must end with {args.round}")
    if output.exists():
        raise SystemExit(f"round output already exists; preserve it and use a new round: {output}")
    strict_inputs = [view.path(mb_path) for view in SOURCE_VIEWS] if r4 else [mb_path]
    require_durable_paths(REPO_ROOT, [*strict_inputs, sb_root, output])
    mb, sb_rows, sb_files = load_inputs(mb_path, sb_root, r3=versioned, r4=r4)
    require_durable_paths(REPO_ROOT, sb_files)
    input_sha256 = sha256_files([*strict_inputs, *sb_files])
    code_commit = git_revision(REPO_ROOT)
    if versioned:
        if not (valid_bins(mb) & mb.representative_depth_m.gt(0)).all():
            raise ValueError("Strict MB must have legal bins and positive depths")
        sb_rows, rejected = positive_sb_cells(sb_rows)
    sb = aggregate_sb(sb_rows)
    grid = merge_layers(mb, sb, round_label=args.round)
    checks = spot_checks(grid, mb)
    expected_union = len(set(mb["cell_id"]) | set(sb["cell_id"]))
    if len(grid) != expected_union or int(grid["source_layer"].eq("multibeam_strict").sum()) != len(mb):
        raise AssertionError("merged row counts do not reconcile with the input union")

    output.mkdir(parents=True, exist_ok=False)
    band_counts = write_partitions(grid, output)
    if versioned:
        atomic_write_parquet(rejected, output / "_diagnostics/rejected_sb_cells.parquet")
    output_files = grid_output_files(output, band_counts, r3=versioned)
    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    command_args = (["--round", args.round, "--strict-mb", str(mb_path), "--final-sb", str(sb_root),
                     "--output-root", str(output)] if versioned else ["--round", args.round])
    manifest = {
        "name": f"global_grid_1min{args.round}", "round": args.round, "created_at": created_at,
        "created_by": shlex.join([sys.executable, "-m", "ncei.trackline", "global-grid", *command_args]),
        "code_commit": code_commit,
        "source_paths": [str(mb_path), str(sb_root)],
        "output_paths": [str(output)],
        "input_file_counts": {"strict_multibeam": len(strict_inputs), "singlebeam_final": len(sb_files)},
        "input_sha256": input_sha256,
        "output_sha256": sha256_files(output_files) if not r4 else {},
        "merge_rule": "strict multibeam wins; otherwise median non-reject final SB track cells; overlap SB median retained diagnostically; regional_mrar excluded",
        "columns": list(grid.columns), "partitioning": "hive lat_band_10deg", "depth_unit": "m, positive down",
        "counts": {
            "total_rows": len(grid),
            "multibeam_strict": int(grid["source_layer"].eq("multibeam_strict").sum()),
            "singlebeam_final": int(grid["source_layer"].eq("singlebeam_final").sum()),
            "overlap_cells": int(grid["source_layer"].eq("multibeam_strict").mul(grid["sb_median_depth_m"].notna()).sum()),
            "accepted_sb_cells": len(sb),
        },
        "latitude_band_rows": {str(key): value for key, value in band_counts.items()},
        "spot_check_seed": SPOT_SEED, "spot_checks": checks,
        "randomness": "fixed seed used only to select verification rows; product assembly is deterministic",
        "gebco": "not used", "regional_mrar": "excluded",
    }
    if versioned:
        manifest.update({
            "source_provider_counts": grid.source_provider.value_counts().to_dict(),
            "rejected_sb_file_cells": rejected.removal_reason.value_counts().to_dict(),
        })
        manifest["merge_rule"] = (
            "strict multibeam wins; otherwise median of positive finite non-rejected final SB track cells "
            "with legal bins; overlap SB median retained diagnostically; regional_mrar excluded"
        )
    else:
        append_report(manifest)
    if r4:
        del grid, mb
        view_counts, view_files = write_source_views(mb_path, sb, output)
        manifest["source_views"] = view_counts
        manifest["source_paths"] = [str(path) for path in [*strict_inputs, sb_root]]
        manifest["output_sha256"] = sha256_files([*output_files, *view_files])
    write_product_manifest(output / "product_manifest.json", manifest, ensure_ascii=False)
    print(json.dumps(manifest["counts"], sort_keys=True))
    return 0
