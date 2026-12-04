"""Complete the affected cells and compare other MB183 cruises."""
from pathlib import Path
import argparse
import json
import os
import runpy

os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[:8])
import numpy as np
import pandas as pd

ROOT = Path("/mnt/data2/00-Data/ship")
OUT = Path("/mnt/data3/ship_work/swath_outer_beam_20261205")
SWATH = ROOT / "ncei/derived/swath_rebuild_20261120"
QC = ROOT / "ncei/derived/swath_qc_20261120_file_r3"
SCRIPT = ROOT / ".trellis/tasks/12-05-swath-outer-beam-bias/research"
WEIGHTED_MEDIAN = runpy.run_path(str(SCRIPT / "analyze.py"))["weighted_median"]
METRICS = runpy.run_path(str(SCRIPT / "summarize.py"))["metrics"]
CUTS = ("cut55", "cut65", "width70", "beam50", "cos2")


def select_completion():
    c = pd.read_parquet(OUT / "cruise_cells.parquet")
    t = c[c.flat & (c.reference_m > 1000) & (c.mb_format == "183")].copy()
    t["cell_id"] = "1min_" + (t.cell // 21601).astype(str) + "_" + (t.cell % 21601).astype(str)
    e = pd.read_parquet(QC / "evidence/round_03.parquet",
                        filters=[("cruise_id", "in", t.cruise.unique().tolist()),
                                 ("cell_id", "in", t.cell_id.tolist())],
                        columns=["cruise_id", "unit_id", "cell_id"])
    removed = pd.read_parquet(QC / "removed_cells.parquet",
                              columns=["cruise_id", "unit_id", "cell_id"])
    e = e.merge(removed.assign(removed=True), on=["cruise_id", "unit_id", "cell_id"], how="left")
    e = e[e.removed.isna()]
    primary = pd.read_parquet(OUT / "selected_files.parquet")
    new_keys = e.loc[~e.unit_id.isin(primary.filekey), "unit_id"].unique()
    full = pd.read_parquet(SWATH / "files.parquet")
    full = full[full.filekey.isin(new_keys)]
    result = full[primary.columns.intersection(full.columns)].copy()
    result["selection_role"] = "hydrosweep_cell_completion"
    result["decade"] = pd.to_datetime(result.ping_time_start_us, unit="us").dt.year // 10 * 10
    result.to_parquet(OUT / "hydrosweep_additional_files.parquet", index=False)
    t.to_parquet(OUT / "hydrosweep_target_cells.parquet", index=False)
    e.to_parquet(OUT / "hydrosweep_target_file_cells.parquet", index=False)
    print(json.dumps({"cells": len(t), "files": len(result),
                      "points": int(result.n_selected.sum()), "bytes": int(result.raw_bytes.sum())}, indent=2))


def file_statistics(p):
    p = p.copy()
    p["abs_angle"] = p.angle_deg.abs()
    g = p.groupby("cell")
    result = g.depth_m.agg(["median", "size"]).rename(columns={"median": "depth_m", "size": "n_points"})
    masks = {"cut55": (p.abs_angle <= 55) | p.abs_angle.isna(),
             "cut65": (p.abs_angle <= 65) | p.abs_angle.isna(),
             "width70": p.cross_fraction.abs() <= .7, "beam50": p.beam_fraction.abs() <= .5}
    for label, mask in masks.items():
        result[f"{label}_depth_m"] = p[mask].groupby("cell").depth_m.median()
    result["cos2_depth_m"] = g.apply(WEIGHTED_MEDIAN, include_groups=False)
    return result.reset_index()


def completion():
    t = pd.read_parquet(OUT / "hydrosweep_target_cells.parquet")
    e = pd.read_parquet(OUT / "hydrosweep_target_file_cells.parquet")
    frames = []
    for (cruise, key), eg in e.groupby(["cruise_id", "unit_id"]):
        tg = t[t.cruise == cruise]
        p = pd.read_parquet(OUT / "points" / cruise / f"{key}.parquet")
        p = p[p.cell.isin(tg.cell)]
        frames.append(file_statistics(p).assign(cruise=cruise, filekey=key))
    f = pd.concat(frames, ignore_index=True)
    g = f.groupby(["cruise", "cell"])
    result = g[["depth_m", *(f"{cut}_depth_m" for cut in CUTS)]].median().reset_index()
    result["decoded_files"] = g.size().to_numpy()
    t = t.drop(columns=["depth_m", "decoded_files", *(f"{cut}_depth_m" for cut in CUTS)])
    result = result.merge(t, on=["cruise", "cell"], validate="one_to_one")
    error = (result.depth_m - result.median_depth_m).abs().max()
    if error > 1e-8 or not (result.decoded_files == result.n_file_cells).all():
        raise ValueError(f"Hydrosweep cell completion differs from r3: {error}")
    result.to_parquet(OUT / "hydrosweep_completed_cells.parquet", index=False)
    rows = []
    for label, subset in [("all", result), *list(result.groupby("cruise"))]:
        for cut in ("r3", *CUTS):
            column = "median_depth_m" if cut == "r3" else f"{cut}_depth_m"
            s = subset[subset[column].notna()].copy()
            s["residual_m"] = s[column] - s.reference_m
            s["residual_pct"] = s.residual_m / s.reference_m * 100
            rows.append({"cruise": label, "method": cut, "lost_cells": len(subset) - len(s),
                         "median_change_m": (s[column] - s.median_depth_m).median(),
                         **METRICS(s)})
    pd.DataFrame(rows).to_csv(OUT / "hydrosweep_completed_cell_methods.tsv", sep="\t", index=False)
    print(json.dumps({"completed_cells": len(result), "max_median_error_m": error,
                      "required_files": e.unit_id.nunique()}, indent=2))


def reference_grid():
    central = pd.read_parquet(OUT / "central_file_cells.parquet")
    models = pd.read_parquet(OUT / "selected_files.parquet", columns=["cruise", "filekey", "mb_format"])
    central = central.merge(models, on=["cruise", "filekey"])
    central = central[(central.central_angle == 15) & (central.mb_format != 183)]
    c = central.groupby(["cruise", "cell"])["median"].median().reset_index()
    ref = c.groupby("cell")["median"].agg(["median", "size"]).rename(
        columns={"median": "reference_m", "size": "n_other_cruises"})
    keys = ref.index.to_numpy()
    depth = ref.reference_m.to_numpy()
    lat = (keys // 21601 + .5) / 60 - 90
    slope, relief = [], []
    count = np.zeros(len(keys), dtype=np.int16)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx == dy == 0:
                continue
            z = ref.reference_m.reindex(keys + dy * 21601 + dx).to_numpy()
            dz = np.abs(z - depth)
            distance = 1853.25 * np.hypot(dy, dx * np.cos(np.deg2rad(lat)))
            slope.append(np.degrees(np.arctan(dz / distance)))
            relief.append(dz)
            count += np.isfinite(z)
    ref["slope_deg"] = np.fmax.reduce(slope)
    ref["neighbor_relief_m"] = np.fmax.reduce(relief)
    ref["n_reference_neighbors"] = count
    ref["flat"] = ((count >= 3) & (ref.slope_deg <= .5)
                   & (ref.neighbor_relief_m / ref.reference_m <= .005))
    ref = ref[(ref.reference_m > 1000) & ref.flat].reset_index()
    ref["cell_id"] = "1min_" + (ref.cell // 21601).astype(str) + "_" + (ref.cell % 21601).astype(str)
    ref.to_parquet(OUT / "mb183_non_mb183_reference_grid.parquet", index=False)
    return ref


def select_other():
    ref = reference_grid()
    selected = pd.read_parquet(OUT / "selected_files.parquet")
    full = pd.read_parquet(SWATH / "files.parquet")
    full = full[(full.mb_format == 183) & (full.n_selected > 0) & (full.n_version_replaced_pings == 0)]
    a = pd.read_parquet(QC / "unit_actions.parquet",
                        columns=["unit_id", "n_retained_cells"])
    full = full.merge(a, left_on="filekey", right_on="unit_id")
    full = full[full.n_retained_cells > 0]
    cruises = sorted(set(full.cruise) - {"EW0207", "EW0309"})
    e = pd.read_parquet(QC / "evidence/round_03.parquet",
                        filters=[("cruise_id", "in", cruises)],
                        columns=["cruise_id", "unit_id", "cell_id"])
    e = e[e.cell_id.isin(ref.cell_id) & e.unit_id.isin(full.filekey)]
    removed = pd.read_parquet(QC / "removed_cells.parquet",
                              columns=["cruise_id", "unit_id", "cell_id"])
    e = e.merge(removed.assign(removed=True), on=["cruise_id", "unit_id", "cell_id"], how="left")
    e = e[e.removed.isna()]
    score = e.groupby("cruise_id").agg(flat_cells=("cell_id", "nunique"), files=("unit_id", "nunique"))
    score["year"] = score.index.str[2:4].astype(int) + 2000
    score.sort_values("flat_cells", ascending=False).to_csv(OUT / "mb183_available_cruises.tsv", sep="\t")
    chosen = []
    for year in (2001, 2004, 2005):
        g = score[score.year == year]
        if len(g):
            chosen.append(g.flat_cells.idxmax())
    for cruise in score.sort_values("flat_cells", ascending=False).index:
        if len(chosen) == 4:
            break
        if cruise not in chosen:
            chosen.append(cruise)
    rows = []
    for cruise in chosen:
        options = {key: set(g.cell_id) for key, g in e[e.cruise_id == cruise].groupby("unit_id")}
        covered = set()
        picked = []
        while options and len(picked) < 40:
            key = max(options, key=lambda x: len(options[x] - covered))
            new = options.pop(key)
            if not new - covered:
                break
            picked.append(key)
            covered |= new
        rows.append(full[(full.cruise == cruise) & full.filekey.isin(picked)])
    result = pd.concat(rows, ignore_index=True)
    result["decade"] = pd.to_datetime(result.ping_time_start_us, unit="us").dt.year // 10 * 10
    result["selection_role"] = "other_mb183_flat_overlap"
    result.to_parquet(OUT / "mb183_other_cruise_files.parquet", index=False)
    result.to_csv(OUT / "mb183_other_cruise_files.tsv", sep="\t", index=False)
    print(score.loc[chosen].to_string(), flush=True)
    print(json.dumps({"cruises": chosen, "files": len(result),
                      "points": int(result.n_selected.sum()), "bytes": int(result.raw_bytes.sum())}, indent=2))


def compare_other():
    ref = pd.read_parquet(OUT / "mb183_non_mb183_reference_grid.parquet")
    primary = pd.read_parquet(OUT / "selected_files.parquet")
    files = pd.concat([
        primary[primary.mb_format == 183],
        pd.read_parquet(OUT / "hydrosweep_additional_files.parquet"),
        pd.read_parquet(OUT / "mb183_other_cruise_files.parquet"),
    ], ignore_index=True).drop_duplicates(["cruise", "filekey"])
    frames = []
    for row in files.itertuples(index=False):
        p = pd.read_parquet(OUT / "points" / row.cruise / f"{row.filekey}.parquet")
        p = p.merge(ref.drop(columns="cell_id"), on="cell", validate="many_to_one")
        p = p[np.isfinite(p.angle_deg)].copy()
        if p.empty:
            continue
        p["cruise"], p["filekey"] = row.cruise, row.filekey
        p["width_zone"] = pd.cut(p.cross_fraction.abs(), [0, .25, .5, .75, .9, 1.001],
                                 labels=["0-.25", ".25-.5", ".5-.75", ".75-.9", ".9-1"],
                                 include_lowest=True)
        p["residual_m"] = p.depth_m - p.reference_m
        p["residual_pct"] = p.residual_m / p.reference_m * 100
        frames.append(p)
    p = pd.concat(frames, ignore_index=True)
    p.to_parquet(OUT / "mb183_other_cruise_soundings.parquet", index=False, compression="zstd")
    keys = ["cruise", "filekey", "cell", "width_zone"]
    a = p.groupby(keys, observed=True).agg(
        residual_m=("residual_m", "median"), residual_pct=("residual_pct", "median"),
        reference_m=("reference_m", "first"), soundings=("depth_m", "size")).reset_index()
    a.to_parquet(OUT / "mb183_other_cruise_file_sectors.parquet", index=False)
    c = a.groupby(["cruise", "cell", "width_zone"], observed=True).agg(
        residual_m=("residual_m", "median"), residual_pct=("residual_pct", "median"),
        reference_m=("reference_m", "first"), soundings=("soundings", "sum")).reset_index()
    rows = [{"cruise": cruise, "width_zone": str(zone), "cells": g.cell.nunique(),
             "soundings": int(g.soundings.sum()), **METRICS(g)}
            for (cruise, zone), g in c.groupby(["cruise", "width_zone"], observed=True)]
    pd.DataFrame(rows).to_csv(OUT / "mb183_other_cruise_sectors.tsv", sep="\t", index=False)
    for level, frame, pair_keys in [
        ("cell", c, ["cruise", "cell"]),
        ("file", a, ["cruise", "filekey", "cell"]),
    ]:
        inner = frame[frame.width_zone == "0-.25"]
        outer = frame[frame.width_zone.isin([".75-.9", ".9-1"])]
        pair = outer.merge(inner, on=pair_keys, suffixes=("_outer", "_inner"))
        pair["difference_m"] = pair.residual_m_outer - pair.residual_m_inner
        pair["difference_pct"] = pair.difference_m / pair.reference_m_outer * 100
        pair.to_parquet(OUT / f"mb183_other_cruise_{level}_pairs.parquet", index=False)
        rows = [{"cruise": cruise, "width_zone": str(zone), "n": len(g),
                 "cells": g.cell.nunique(), "median_m": g.difference_m.median(),
                 "median_pct": g.difference_pct.median(), "p10_m": g.difference_m.quantile(.1),
                 "p90_m": g.difference_m.quantile(.9)}
                for (cruise, zone), g in pair.groupby(["cruise", "width_zone_outer"], observed=True)]
        pd.DataFrame(rows).to_csv(OUT / f"mb183_other_cruise_{level}_pair_summary.tsv",
                                  sep="\t", index=False)
    print(pd.DataFrame(rows).to_string(index=False), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=["select-completion", "complete", "select-other", "compare-other"])
    stage = parser.parse_args().stage
    {"select-completion": select_completion, "complete": completion,
     "select-other": select_other, "compare-other": compare_other}[stage]()
