"""Independent central-beam references, sounding residuals and 1' cell effects."""
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
import argparse
import json
import os

os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[:8])
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

ROOT = Path("/mnt/data2/00-Data/ship")
OUT = Path("/mnt/data3/ship_work/swath_outer_beam_20261205")
QC = ROOT / "ncei/derived/swath_qc_20261120_file_r3"
CUTS = ("cut55", "cut65", "width70", "beam50", "cos2")


def weighted_median(g):
    order = np.argsort(g.depth_m.to_numpy(), kind="stable")
    d = g.depth_m.to_numpy()[order]
    angle = g.angle_deg.to_numpy()[order]
    # Twenty shallow, zero-range soundings have undefined G (0/0).
    # Retain their original contribution while leaving them unclassified.
    w = np.where(np.isfinite(angle), np.cos(np.deg2rad(angle)) ** 2, 1.0)
    c = np.cumsum(w) - w / 2
    return np.interp(w.sum() / 2, c, d)


def aggregate_file(row):
    p = pd.read_parquet(OUT / "points" / row["cruise"] / f"{row['filekey']}.parquet")
    p["abs_angle"] = p.angle_deg.abs()
    p["abs_width"] = p.cross_fraction.abs()
    p["is_central"] = p.abs_angle <= 15
    p["is_outer55"] = p.abs_angle > 55
    g = p.groupby("cell", sort=False)
    c = g.agg(depth_m=("depth_m", "median"), n_points=("depth_m", "size"),
              min_abs_angle=("abs_angle", "min"), max_abs_angle=("abs_angle", "max"),
              min_abs_width=("abs_width", "min"), n_central=("is_central", "sum"),
              n_outer55=("is_outer55", "sum"))
    masks = {"cut55": (p.abs_angle <= 55) | p.abs_angle.isna(),
             "cut65": (p.abs_angle <= 65) | p.abs_angle.isna(),
             "width70": p.cross_fraction.abs() <= .7, "beam50": p.beam_fraction.abs() <= .5}
    for label, mask in masks.items():
        groups = p[mask].groupby("cell").depth_m
        c[f"{label}_depth_m"] = groups.median()
        c[f"{label}_n_points"] = groups.size().reindex(c.index, fill_value=0)
    c["cos2_depth_m"] = g.apply(weighted_median, include_groups=False)
    c["cos2_n_points"] = c.n_points
    metadata = {k: row[k] for k in ("cruise", "filekey", "mb_format", "decade")}
    c = c.reset_index().assign(**metadata)
    central = []
    for angle in (10, 15, 20):
        cg = p[p.abs_angle <= angle].groupby("cell").depth_m
        q = cg.agg(["median", "size"]).reset_index()
        q["q25"] = cg.quantile(.25).to_numpy()
        q["q75"] = cg.quantile(.75).to_numpy()
        central.append(q.assign(cruise=row["cruise"], filekey=row["filekey"],
                                central_angle=angle))
    p = p[np.isfinite(p.angle_deg)].copy()
    p["angle_bin"] = (np.floor(p.angle_deg / 10) * 10 + 5).astype("int16")
    ag = p.groupby(["cell", "angle_bin"]).depth_m.agg(["median", "size"]).reset_index()
    return c, pd.concat(central, ignore_index=True), ag.assign(**metadata)


def aggregate():
    selected = pd.read_parquet(OUT / "selected_files.parquet")
    cells, central, angle_cells = [], [], []
    with ProcessPoolExecutor(max_workers=8) as pool:
        for i, (c, ref, ag) in enumerate(pool.map(aggregate_file, selected.to_dict("records")), 1):
            cells.append(c)
            central.append(ref)
            angle_cells.append(ag)
            if i % 100 == 0:
                print(f"aggregated {i}/{len(selected)}", flush=True)
    pd.concat(cells, ignore_index=True).to_parquet(OUT / "file_cells.parquet", index=False)
    pd.concat(central, ignore_index=True).to_parquet(OUT / "central_file_cells.parquet", index=False)
    pd.concat(angle_cells, ignore_index=True).to_parquet(OUT / "angle_file_cells.parquet", index=False)


def references(central_angle=15):
    f = pd.read_parquet(OUT / "file_cells.parquet")
    c = pd.read_parquet(OUT / "central_file_cells.parquet")
    c = c[c.central_angle == central_angle].groupby(["cruise", "cell"])["median"].median().reset_index()
    result = []
    for cruise, target in f[["cruise", "cell"]].drop_duplicates().groupby("cruise"):
        other = c[c.cruise != cruise].groupby("cell")["median"]
        refs = other.agg(["median", "size"])
        ref = refs.reindex(target.cell)
        target = target.set_index("cell")
        target["reference_m"] = ref["median"]
        target["n_other_cruises"] = ref["size"].fillna(0).astype("int32")
        keys = target.index.to_numpy()
        center = target.reference_m.to_numpy()
        lat = (keys // 21601 + .5) / 60 - 90
        slopes, gaps, count = [], [], np.zeros(len(keys), dtype=np.int16)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dx == dy == 0:
                    continue
                neighbor = refs["median"].reindex(keys + dy * 21601 + dx).to_numpy()
                gap = np.abs(neighbor - center)
                distance = 1853.25 * np.hypot(dy, dx * np.cos(np.deg2rad(lat)))
                slopes.append(np.degrees(np.arctan(gap / distance)))
                gaps.append(gap)
                count += np.isfinite(neighbor)
        slopes = np.array(slopes)
        gaps = np.array(gaps)
        target["n_reference_neighbors"] = count
        # fmax avoids all-NaN reduction warnings while leaving absent support NaN.
        target["slope_deg"] = np.fmax.reduce(slopes)
        target["neighbor_relief_m"] = np.fmax.reduce(gaps)
        target["flat"] = ((count >= 3) & (target.slope_deg <= .5)
                          & (target.neighbor_relief_m / target.reference_m <= .005))
        target["slope_bin"] = pd.cut(target.slope_deg, [-np.inf, .5, 2, 5, np.inf],
                                      labels=["0-0.5", "0.5-2", "2-5", "5+"]).astype(str)
        result.append(target.reset_index())
    refs = pd.concat(result, ignore_index=True)
    refs["depth_bin"] = pd.cut(refs.reference_m, [0, 1000, 3000, 6000, np.inf],
                               labels=["0-1km", "1-3km", "3-6km", "6km+"]).astype(str)
    refs.to_parquet(OUT / f"references_{central_angle}.parquet", index=False)
    return refs


def describe(frame, groups, residual="residual_m"):
    """Cell-weighted or sounding-weighted summaries depend on the input rows."""
    g = frame.groupby(groups, observed=True, dropna=False)
    s = g.agg(n=(residual, "size"), cruises=("cruise", "nunique"),
              cells=("cell", "nunique"), median_m=(residual, "median"),
              median_pct=("residual_pct", "median"), reference_m=("reference_m", "median"))
    s["q10_m"] = g[residual].quantile(.10)
    s["q90_m"] = g[residual].quantile(.90)
    s["abs_p95_m"] = g[residual].apply(lambda x: x.abs().quantile(.95))
    return s.reset_index()


def compare():
    f = pd.read_parquet(OUT / "file_cells.parquet")
    model = pd.read_parquet(OUT / "sonar_models.parquet")
    f = f.merge(model[["cruise", "filekey", "sonar_model"]], on=["cruise", "filekey"])
    refs = references(15)
    # Form each target cruise's median with the existing equal-file rule.
    numeric = ["depth_m", *(f"{cut}_depth_m" for cut in CUTS)]
    g = f.groupby(["cruise", "cell"])
    cruise = g[numeric].median()
    cruise["decoded_files"] = g.size()
    cruise["min_abs_angle"] = g.min_abs_angle.min()
    cruise["n_points"] = g.n_points.sum()
    cruise["n_central"] = g.n_central.sum()
    cruise["n_outer55"] = g.n_outer55.sum()
    cruise["mb_format"] = g.mb_format.agg(lambda x: ",".join(map(str, sorted(set(x)))))
    cruise = cruise.reset_index()
    originals = []
    for cr, cg in cruise.groupby("cruise"):
        original = pd.read_parquet(QC / "cells_1min" / f"{cr}.parquet",
                                  columns=["lon_bin", "lat_bin", "median_depth_m", "n_file_cells"])
        original["cell"] = original.lat_bin * 21601 + original.lon_bin
        originals.append(original[original.cell.isin(cg.cell)].assign(cruise=cr))
    original = pd.concat(originals, ignore_index=True)
    cruise = cruise.merge(original[["cruise", "cell", "median_depth_m", "n_file_cells"]],
                           on=["cruise", "cell"], validate="one_to_one")
    cruise["complete"] = cruise.decoded_files == cruise.n_file_cells
    complete_error = (cruise[cruise.complete].depth_m
                      - cruise[cruise.complete].median_depth_m).abs().max()
    if complete_error > 1e-8:
        raise ValueError(f"equal-file cruise median differs from r3 by {complete_error} m")
    cruise = cruise.merge(refs, on=["cruise", "cell"], validate="one_to_one")
    cruise["outer_only55"] = cruise.min_abs_angle > 55
    cruise["no_central15"] = cruise.n_central == 0
    cruise["residual_m"] = cruise.median_depth_m - cruise.reference_m
    cruise["residual_pct"] = cruise.residual_m / cruise.reference_m * 100
    cruise.to_parquet(OUT / "cruise_cells.parquet", index=False)
    # Cell-angle medians prevent dense pings from defining the systematic curve.
    a = pd.read_parquet(OUT / "angle_file_cells.parquet")
    a = a.merge(model[["cruise", "filekey", "sonar_model"]], on=["cruise", "filekey"])
    a = a.groupby(["cruise", "cell", "angle_bin", "mb_format", "sonar_model", "decade"],
                  observed=True).agg(depth_m=("median", "median"), n_points=("size", "sum")).reset_index()
    a = a.merge(refs, on=["cruise", "cell"], validate="many_to_one")
    a = a[a.reference_m > 1000].copy()
    a["residual_m"] = a.depth_m - a.reference_m
    a["residual_pct"] = a.residual_m / a.reference_m * 100
    a.to_parquet(OUT / "angle_cruise_cells.parquet", index=False)
    for label, subset, groups in [
        ("flat_angle_format", a[a.flat], ["mb_format", "angle_bin"]),
        ("flat_angle_sonar_depth", a[a.flat], ["sonar_model", "depth_bin", "angle_bin"]),
        ("flat_angle_cruise", a[a.flat], ["cruise", "angle_bin"]),
        ("slope_angle", a[a.n_reference_neighbors >= 3], ["slope_bin", "angle_bin"]),
        ("flat_angle_decade", a[a.flat], ["decade", "angle_bin"]),
    ]:
        describe(subset, groups).to_csv(OUT / f"{label}.tsv", sep="\t", index=False)
    # Retain exact individual sounding residuals for requested beam quantiles.
    # Only independently comparable cells are read into this table.
    matched = []
    selected = pd.read_parquet(OUT / "selected_files.parquet")
    for i, row in enumerate(selected.itertuples(index=False), 1):
        ref = refs[(refs.cruise == row.cruise) & (refs.reference_m > 1000)]
        if ref.empty:
            continue
        p = pd.read_parquet(OUT / "points" / row.cruise / f"{row.filekey}.parquet",
                            columns=["cell", "depth_m", "angle_deg", "cross_fraction", "beam_fraction"])
        p = p.merge(ref.drop(columns="cruise"), on="cell", validate="many_to_one")
        p = p[np.isfinite(p.angle_deg)].copy()
        if p.empty:
            continue
        p["angle_bin"] = (np.floor(p.angle_deg / 10) * 10 + 5).astype("int16")
        p["cruise"] = row.cruise
        p["filekey"] = row.filekey
        p["mb_format"] = row.mb_format
        p["decade"] = row.decade
        p["residual_m"] = p.depth_m - p.reference_m
        p["residual_pct"] = p.residual_m / p.reference_m * 100
        matched.append(p)
        if i % 100 == 0:
            print(f"compared {i}/{len(selected)}", flush=True)
    p = pd.concat(matched, ignore_index=True)
    p = p.merge(model[["cruise", "filekey", "sonar_model"]], on=["cruise", "filekey"])
    p.to_parquet(OUT / "matched_soundings.parquet", index=False, compression="zstd")
    for label, subset, groups in [
        ("sounding_flat_angle_format", p[p.flat], ["mb_format", "angle_bin"]),
        ("sounding_flat_angle_sonar_depth", p[p.flat], ["sonar_model", "depth_bin", "angle_bin"]),
        ("sounding_slope_angle", p[p.n_reference_neighbors >= 3], ["slope_bin", "angle_bin"]),
    ]:
        describe(subset, groups).to_csv(OUT / f"{label}.tsv", sep="\t", index=False)
    # Reference-angle sensitivity reuses soundings and changes only the
    # independent central reference and its neighboring-cell relief.
    for angle in (10, 20):
        r = references(angle)
        s = cruise.drop(columns=[c for c in refs.columns if c not in {"cruise", "cell"}]
                        + ["residual_m", "residual_pct"]).merge(r, on=["cruise", "cell"])
        s["residual_m"] = s.median_depth_m - s.reference_m
        s["residual_pct"] = s.residual_m / s.reference_m * 100
        s.to_parquet(OUT / f"cruise_cells_reference{angle}.parquet", index=False)
    print(json.dumps({"cruise_cells": len(cruise), "complete_cruise_cells": int(cruise.complete.sum()),
                      "independent_deep_cruise_cells": int((cruise.reference_m > 1000).sum()),
                      "flat_deep_cruise_cells": int(((cruise.reference_m > 1000) & cruise.flat).sum()),
                      "matched_soundings": len(p), "flat_soundings": int(p.flat.sum()),
                      "complete_median_max_error_m": complete_error}, indent=2), flush=True)


def global_cells():
    """Reconstruct r3's equal-cruise median at all sampled geographical cells."""
    cruise = pd.read_parquet(OUT / "cruise_cells.parquet")
    keys = set(cruise.cell)
    all_cruises = []
    for path in sorted((QC / "cells_1min").glob("*.parquet")):
        p = pd.read_parquet(path, columns=["lon_bin", "lat_bin", "median_depth_m", "n_file_cells"])
        p["cell"] = p.lat_bin * 21601 + p.lon_bin
        p = p[p.cell.isin(keys)]
        if len(p):
            all_cruises.append(p[["cell", "median_depth_m", "n_file_cells"]].assign(cruise=path.stem))
    all_cruises = pd.concat(all_cruises, ignore_index=True)
    all_cruises.to_parquet(OUT / "r3_all_contributors_sample_cells.parquet", index=False)
    merged = all_cruises.merge(cruise, on=["cruise", "cell"], how="left",
                               suffixes=("_r3", ""), validate="one_to_one")
    # Only entire cruise-cell coverage admits a claim that the cell is outer-only.
    merged["known_all_outer55"] = merged.complete.fillna(False) & merged.outer_only55.fillna(False)
    merged["known_no_central15"] = merged.complete.fillna(False) & merged.no_central15.fillna(False)
    result = merged.groupby("cell").agg(
        r3_depth_m=("median_depth_m_r3", "median"), n_cruises=("cruise", "size"),
        known_all_outer55=("known_all_outer55", "all"),
        known_no_central15=("known_no_central15", "all"),
        fully_decoded=("complete", lambda x: x.fillna(False).all()))
    for cut in CUTS:
        value = merged.median_depth_m_r3.copy()
        complete = merged.complete.fillna(False)
        value.loc[complete] = merged.loc[complete, f"{cut}_depth_m"]
        merged[f"{cut}_global_depth_m"] = value
        result[f"{cut}_depth_m"] = merged.groupby("cell")[f"{cut}_global_depth_m"].median()
    # Verify aggregation against the frozen combined product, not another
    # independently reimplemented summary of the same selected points.
    actual = []
    for batch in pq.ParquetFile(QC / "combined_cells_1min.parquet").iter_batches(
            batch_size=500000, columns=["lon_bin", "lat_bin", "median_depth_m"]):
        a = batch.to_pandas()
        a["cell"] = a.lat_bin * 21601 + a.lon_bin
        a = a[a.cell.isin(keys)]
        if len(a):
            actual.append(a[["cell", "median_depth_m"]])
    actual = pd.concat(actual, ignore_index=True).set_index("cell")
    result["actual_r3_depth_m"] = actual.median_depth_m.reindex(result.index)
    error = (result.r3_depth_m - result.actual_r3_depth_m).abs().max()
    if error > 1e-8 or result.actual_r3_depth_m.isna().any():
        raise ValueError(f"global r3 aggregation mismatch: {error}")
    strict = []
    strict_path = ROOT / "ncei/derived/validation_cells_1min_r3/strict_primary_multibeam_cells.parquet"
    for batch in pq.ParquetFile(strict_path).iter_batches(
            batch_size=500000, columns=["lon_bin", "lat_bin", "final_primary_source",
                                        "representative_depth_m"]):
        s = batch.to_pandas()
        s["cell"] = s.lat_bin * 21601 + s.lon_bin
        s = s[s.cell.isin(keys)]
        if len(s):
            strict.append(s[["cell", "final_primary_source", "representative_depth_m"]])
    strict = pd.concat(strict, ignore_index=True).set_index("cell")
    result["strict_primary_source"] = strict.final_primary_source.reindex(result.index)
    result["strict_depth_m"] = strict.representative_depth_m.reindex(result.index)
    result.reset_index().to_parquet(OUT / "global_sample_cells.parquet", index=False)
    print(json.dumps({"sample_geographic_cells": len(result),
                      "fully_decoded_global_cells": int(result.fully_decoded.sum()),
                      "known_all_outer55": int(result.known_all_outer55.sum()),
                      "known_no_central15": int(result.known_no_central15.sum()),
                      "global_max_median_error_m": error}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=["aggregate", "compare", "global"])
    args = parser.parse_args()
    {"aggregate": aggregate, "compare": compare, "global": global_cells}[args.stage]()
