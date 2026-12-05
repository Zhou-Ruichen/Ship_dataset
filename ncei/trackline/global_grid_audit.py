"""Compare consecutive ship-grid rounds, track dispositions and MB overlaps."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import netCDF4
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from _common.io_manifest import write_product_manifest
from _common.overlap_residuals import nmad
from ncei.swath.qc_evidence import tvu
from ncei.swath.source_layers import SOURCE_VIEWS

OCEAN_SHAPE = (10800, 21600)


def distribution(residual: pd.Series | np.ndarray) -> dict:
    values = np.asarray(residual, dtype=float)
    if not len(values):
        return {"n": 0}
    return {
        "n": len(values), "median_m": float(np.median(values)), "nmad_m": nmad(values),
        "p05_m": float(np.quantile(values, 0.05)), "p95_m": float(np.quantile(values, 0.95)),
        "abs_p95_m": float(np.quantile(np.abs(values), 0.95)),
    }


def ocean_occupancy(reference: Path, layers: dict[str, np.ndarray]) -> dict:
    counts = dict.fromkeys(layers, 0)
    areas = dict.fromkeys(layers, 0.0)
    ocean_count, ocean_area = 0, 0.0
    radius = 6371.0088
    with netCDF4.Dataset(reference) as data:
        data.set_auto_mask(False)
        for start in range(0, OCEAN_SHAPE[0], 240):
            stop = min(start + 240, OCEAN_SHAPE[0])
            marine = data["elevation"][4 * start:4 * stop, :] < 0
            ocean = marine.reshape(stop - start, 4, OCEAN_SHAPE[1], 4).sum(axis=(1, 3)) >= 8
            edges = np.deg2rad(np.arange(start, stop + 1) / 60 - 90)
            weights = radius ** 2 * np.deg2rad(1 / 60) * np.diff(np.sin(edges))
            ocean_count += int(ocean.sum())
            ocean_area += float(ocean.sum(axis=1) @ weights)
            for name, occupied in layers.items():
                selected = ocean & occupied[start:stop]
                counts[name] += int(selected.sum())
                areas[name] += float(selected.sum(axis=1) @ weights)
    return {
        "ocean_cells": ocean_count, "ocean_area_km2": ocean_area,
        "layers": {name: {
            "cells": counts[name], "cell_pct": 100 * counts[name] / ocean_count,
            "area_km2": areas[name], "area_pct": 100 * areas[name] / ocean_area,
        } for name in layers},
    }


def partition_paths(root: Path) -> dict[str, Path]:
    return {path.parent.name: path for path in root.glob("lat_band_10deg=*/part-00000.parquet")}


def compare_grids(r2: Path, r3: Path, reference: Path, *, round_label: str = "_r3") -> dict:
    old_name, new_name = ("r3", "r4") if round_label == "_r4" else ("r2", "r3")
    mb_name = f"{new_name}_multibeam"
    old_paths, new_paths = partition_paths(r2), partition_paths(r3)
    masks = {label: np.zeros(OCEAN_SHAPE, bool) for label in (old_name, new_name, mb_name)}
    counts, providers, transitions, old_nonpositive = {}, {}, {}, {}
    changes = {name: 0 for name in ("shared", "new", "missing", "changed", "illegal_bins", "nonpositive_or_nonfinite")}
    residuals = []
    fields = ["cell_id", "lat_bin", "lon_bin", "depth_m", "source_layer"]
    for band in sorted(old_paths.keys() | new_paths.keys()):
        old = pd.read_parquet(old_paths[band], columns=fields) if band in old_paths else pd.DataFrame(columns=fields)
        before = old.loc[old.lat_bin.between(0, 10799) & old.lon_bin.between(0, 21599)]
        if len(before):
            masks[old_name][before.lat_bin.to_numpy(), before.lon_bin.to_numpy()] = True
        new = pd.read_parquet(new_paths[band], columns=[*fields, "source_provider", "vertical_datum_unharmonized"]) \
            if band in new_paths else pd.DataFrame(columns=[*fields, "source_provider", "vertical_datum_unharmonized"])
        valid = new.lat_bin.between(0, 10799) & new.lon_bin.between(0, 21599)
        changes["illegal_bins"] += int((~valid).sum())
        changes["nonpositive_or_nonfinite"] += int((~(np.isfinite(new.depth_m.astype(float)) & new.depth_m.gt(0))).sum())
        if len(new):
            latitudes, longitudes = (new.loc[valid, name].to_numpy() for name in ("lat_bin", "lon_bin"))
            if new.duplicated(["lat_bin", "lon_bin"]).any() or masks[new_name][latitudes, longitudes].any():
                raise ValueError(f"Duplicate {new_name} cell in {band}")
            masks[new_name][latitudes, longitudes] = True
            mb = new.loc[valid & new.source_layer.eq("multibeam_strict")]
            masks[mb_name][mb.lat_bin.to_numpy(), mb.lon_bin.to_numpy()] = True
            if not new.loc[new.depth_m.le(200), "vertical_datum_unharmonized"].all():
                raise ValueError(f"Missing shallow-water datum flag in {band}")
        for (layer, provider), count in new.groupby(["source_layer", "source_provider"]).size().items():
            counts[layer] = counts.get(layer, 0) + int(count)
            providers[provider] = providers.get(provider, 0) + int(count)
        joined = old[["cell_id", "depth_m", "source_layer"]].merge(
            new[["cell_id", "depth_m", "source_layer"]], on="cell_id", how="outer",
            suffixes=("_old", "_new"), indicator=True, validate="one_to_one",
        )
        shared = joined.loc[joined["_merge"].eq("both")]
        difference = shared.depth_m_new.to_numpy() - shared.depth_m_old.to_numpy()
        changes["shared"] += len(shared)
        changes["changed"] += int(np.count_nonzero(difference))
        changes["new"] += int(joined["_merge"].eq("right_only").sum())
        changes["missing"] += int(joined["_merge"].eq("left_only").sum())
        residuals.append(difference)
        for (old_layer, new_layer), count in shared.groupby(["source_layer_old", "source_layer_new"]).size().items():
            key = f"{old_layer} -> {new_layer}"
            transitions[key] = transitions.get(key, 0) + int(count)
        for layer, count in joined.loc[joined.depth_m_old.le(0), "source_layer_new"].fillna("absent").value_counts().items():
            old_nonpositive[layer] = old_nonpositive.get(layer, 0) + int(count)
    if changes["illegal_bins"] or changes["nonpositive_or_nonfinite"]:
        raise ValueError(f"Invalid {new_name} grid cells: {changes}")
    masks[f"new_{new_name}"] = masks[new_name] & ~masks[old_name]
    masks[f"missing_{new_name}"] = masks[old_name] & ~masks[new_name]
    differences = np.concatenate(residuals)
    return {"rows": sum(counts.values()), "by_layer": counts, "by_provider": providers,
            "cell_changes": changes, "layer_transitions": transitions, f"{old_name}_nonpositive_destination": old_nonpositive,
            "depth_change_all_shared": distribution(differences),
            "depth_change_nonzero_shared": distribution(differences[differences != 0]),
            "ocean_occupancy": ocean_occupancy(reference, masks)}


def audit_multibeam(strict: Path, swath_qc: Path) -> dict:
    cells = pd.read_parquet(strict, columns=["cell_id", "representative_depth_m", "ncei_swath_median_depth_m"],
                            filters=[("source_provider", "==", "jamstec")]).dropna(subset=["ncei_swath_median_depth_m"])
    depth = cells.representative_depth_m
    residual = cells.ncei_swath_median_depth_m - depth
    config = json.loads((swath_qc / "run_parameters.json").read_text())["effective_config"]["tvu"]
    limit = config["difference_multiplier"] * tvu(depth, config)
    exceeded = residual.abs().gt(limit)
    by_depth = {}
    sections = pd.cut(depth, [0, 200, 1000, 3000, np.inf], labels=["0–200", "200–1000", "1000–3000", ">3000"])
    for section in sections.cat.categories:
        mask = sections.eq(section)
        by_depth[section] = distribution(residual[mask]) | {"exceeds_limit": int(exceeded[mask].sum())}
    outliers = cells.loc[exceeded, ["cell_id", "representative_depth_m"]].assign(limit_m=limit[exceeded]).set_index("cell_id")
    contributing = []
    for path in sorted((swath_qc / "cells_1min").glob("*.parquet")):
        data = pq.read_table(path, columns=["cell_id", "median_depth_m"]).to_pandas()
        observations = data.join(outliers, on="cell_id", how="inner")
        if len(observations):
            own_exceeds = (observations.median_depth_m - observations.representative_depth_m).abs().gt(observations.limit_m)
            contributing.append({"cruise": path.stem, "n_combined_outlier_cells": len(observations),
                                 "n_cruise_also_exceeds": int(own_exceeds.sum())})
    top = sorted(contributing, key=lambda row: (-row["n_combined_outlier_cells"], row["cruise"]))[:10]
    return {"all_overlap": distribution(residual) | {"exceeds_limit": int(exceeded.sum())},
            "by_jamstec_depth_m": by_depth, "top10_contributing_cruises": top}


def track_transitions(old: Path, new: Path, *, round_label: str = "_r3") -> dict:
    old_name, new_name = ("r3", "r4") if round_label == "_r4" else ("r2", "r3")

    def read(path, columns):
        return pd.read_parquet(path, columns=["track_id", "disposition", *columns]).set_index(
            "track_id", verify_integrity=True)

    left = read(old, [])
    right = read(new, ["scale_action"] if new_name == "r4" else [])
    if not left.index.symmetric_difference(right.index).empty:
        raise ValueError(f"Track universe changed between {old_name} and {new_name}")
    exact = pd.crosstab(left.disposition.rename(old_name), right.disposition.rename(new_name))
    simple = pd.crosstab(*(frame.disposition.where(frame.disposition.isin(["correct", "reject"]), "keep")
                           for frame in (left, right)))
    transition = f"{old_name}_to_{new_name}"
    result = {"tracks": len(left), f"exact_{transition}": exact.to_dict(orient="index"),
              f"keep_correct_reject_{transition}": simple.to_dict(orient="index")}
    if new_name == "r4":
        result["scale_actions"] = right.scale_action.value_counts().to_dict()
    return result


def audit_source_views(root: Path) -> dict:
    """Count filtering effects and verify that the SB backfill survives each view."""
    full = partition_paths(root)
    result = {}
    for view in SOURCE_VIEWS[1:]:
        name = view.suffix.removeprefix("_")
        filtered = partition_paths(root / "_source_views" / name)
        counts = dict(rows=0, missing=0, new=0, depth_changed=0, multibeam_to_singlebeam=0)
        for band in sorted(full.keys() | filtered.keys()):
            fields = ["cell_id", "depth_m", "source_layer", "sb_median_depth_m"]
            old = pd.read_parquet(full[band], columns=fields) if band in full else pd.DataFrame(columns=fields)
            flags = ["has_mgds", "has_cc_by_nc_sa"]
            new = (pd.read_parquet(filtered[band], columns=[*fields, *flags]) if band in filtered
                   else pd.DataFrame(columns=[*fields, *flags]))
            if (view.without_mgds and new.has_mgds.any()
                    or (view.without_nc_sa or view.open_swath) and new.has_cc_by_nc_sa.any()):
                raise ValueError(f"Excluded multibeam source in {name}, {band}")
            joined = old.merge(new, on="cell_id", how="outer", suffixes=("_full", "_view"),
                               indicator=True, validate="one_to_one")
            shared = joined._merge.eq("both")
            if (joined.sb_median_depth_m_full.notna() & ~shared).any() or not np.allclose(
                joined.loc[shared, "sb_median_depth_m_full"].astype(float),
                joined.loc[shared, "sb_median_depth_m_view"].astype(float), rtol=0, atol=0, equal_nan=True,
            ):
                raise ValueError(f"Singlebeam backfill changed in {name}, {band}")
            counts["rows"] += len(new)
            counts["missing"] += int(joined._merge.eq("left_only").sum())
            counts["new"] += int(joined._merge.eq("right_only").sum())
            counts["depth_changed"] += int((shared & joined.depth_m_full.ne(joined.depth_m_view)).sum())
            counts["multibeam_to_singlebeam"] += int((joined.source_layer_full.eq("multibeam_strict")
                                                      & joined.source_layer_view.eq("singlebeam_final")).sum())
        result[name] = counts
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--round", choices=("_r3", "_r4"), default="_r3")
    for arg in ("r2", "r3", "r4", "r2-tracks", "r3-tracks", "r4-tracks"):
        parser.add_argument(f"--{arg}", type=Path)
    for arg in ("ocean-reference", "strict", "swath-qc", "output"):
        parser.add_argument(f"--{arg}", type=Path, required=True)
    args = parser.parse_args(argv)
    r4 = args.round == "_r4"
    paths = (args.r3, args.r4, args.r3_tracks, args.r4_tracks) if r4 else (args.r2, args.r3, args.r2_tracks, args.r3_tracks)
    if not all(paths) or (r4 and (args.r2 or args.r2_tracks)) or (not r4 and (args.r4 or args.r4_tracks)):
        parser.error("provide the two consecutive grid roots and track tables ending in the selected round")
    old, new, old_tracks, new_tracks = paths
    if args.output.exists():
        raise FileExistsError(args.output)
    results = {
        "jamstec_swath": audit_multibeam(args.strict, args.swath_qc),
        "tracks": track_transitions(old_tracks, new_tracks, round_label=args.round),
        "grid": compare_grids(old, new, args.ocean_reference, round_label=args.round),
    }
    if r4:
        results["source_views"] = audit_source_views(new)
    write_product_manifest(args.output, results, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
