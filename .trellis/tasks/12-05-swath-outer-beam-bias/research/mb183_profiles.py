"""Compare MB183 cruise profiles and actual r3 cell medians."""
from pathlib import Path
import os
import runpy

os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[:8])
import numpy as np
import pandas as pd

ROOT = Path("/mnt/data2/00-Data/ship")
OUT = Path("/mnt/data3/ship_work/swath_outer_beam_20261205")
SCRIPT = ROOT / ".trellis/tasks/12-05-swath-outer-beam-bias/research"
helper = runpy.run_path(str(SCRIPT / "hydrosweep_followup.py"))
metrics, file_statistics, CUTS = helper["METRICS"], helper["file_statistics"], helper["CUTS"]


def main():
    p = pd.read_parquet(OUT / "mb183_other_cruise_soundings.parquet")
    p["depth_bin"] = pd.cut(p.reference_m, [1000, 3000, 6000, np.inf],
                            labels=["1-3km", "3-6km", "6km+"], include_lowest=True)
    profile = p.groupby(["cruise", "filekey", "width_zone"], observed=True).agg(
        residual_m=("residual_m", "median"), residual_pct=("residual_pct", "median"),
        reference_m=("reference_m", "median"), cells=("cell", "nunique")).reset_index()
    inner = profile[profile.width_zone == "0-.25"]
    outer = profile[profile.width_zone.isin([".75-.9", ".9-1"])]
    pair = outer.merge(inner, on=["cruise", "filekey"], suffixes=("_outer", "_inner"))
    pair["difference_m"] = pair.residual_m_outer - pair.residual_m_inner
    pair["difference_pct"] = pair.residual_pct_outer - pair.residual_pct_inner
    pair.to_parquet(OUT / "mb183_file_profile_differences.parquet", index=False)
    rows = []
    for (cruise, zone), g in pair.groupby(["cruise", "width_zone_outer"], observed=True):
        rows.append({"cruise": cruise, "width_zone": str(zone), "files": len(g),
                     "median_m": g.difference_m.median(), "median_pct": g.difference_pct.median(),
                     "p10_m": g.difference_m.quantile(.1), "p90_m": g.difference_m.quantile(.9)})
    pd.DataFrame(rows).to_csv(OUT / "mb183_file_profile_differences.tsv", sep="\t", index=False)
    a = p.groupby(["cruise", "filekey", "cell", "width_zone", "depth_bin"], observed=True).agg(
        residual_m=("residual_m", "median"), residual_pct=("residual_pct", "median"),
        reference_m=("reference_m", "first"), angle_median=("angle_deg", "median"),
        soundings=("depth_m", "size")).reset_index()
    a = a.groupby(["cruise", "cell", "width_zone", "depth_bin"], observed=True).agg(
        residual_m=("residual_m", "median"), residual_pct=("residual_pct", "median"),
        reference_m=("reference_m", "first"), angle_median=("angle_median", "median"),
        soundings=("soundings", "sum")).reset_index()
    rows = [{"cruise": cruise, "depth_bin": str(depth), "width_zone": str(zone),
             "median_angle_deg": g.angle_median.median(), "soundings": int(g.soundings.sum()),
             **metrics(g)}
            for (cruise, depth, zone), g in a.groupby(["cruise", "depth_bin", "width_zone"], observed=True)]
    pd.DataFrame(rows).to_csv(OUT / "mb183_cruise_depth_profiles.tsv", sep="\t", index=False)
    ref = pd.read_parquet(OUT / "mb183_non_mb183_reference_grid.parquet")
    actual, recreated = [], []
    for cruise, cg in p.groupby("cruise"):
        r3 = pd.read_parquet(ROOT / "ncei/derived/swath_qc_20261120_file_r3/cells_1min"
                             / f"{cruise}.parquet",
                             columns=["lon_bin", "lat_bin", "median_depth_m", "n_file_cells"])
        r3["cell"] = r3.lat_bin * 21601 + r3.lon_bin
        r3 = r3.merge(ref.drop(columns="cell_id"), on="cell", validate="one_to_one")
        r3["cruise"] = cruise
        r3["residual_m"] = r3.median_depth_m - r3.reference_m
        r3["residual_pct"] = r3.residual_m / r3.reference_m * 100
        actual.append(r3)
        frames = [file_statistics(fg).assign(cruise=cruise, filekey=key)
                  for key, fg in cg.groupby("filekey")]
        f = pd.concat(frames, ignore_index=True)
        g = f.groupby("cell")
        c = g[["depth_m", *(f"{cut}_depth_m" for cut in CUTS)]].median().reset_index()
        c["decoded_files"] = g.size().to_numpy()
        c = c.merge(r3, on="cell", validate="one_to_one")
        c["complete"] = c.decoded_files == c.n_file_cells
        error = (c.loc[c.complete, "depth_m"] - c.loc[c.complete, "median_depth_m"]).abs().max()
        if pd.notna(error) and error > 1e-8:
            raise ValueError(f"{cruise}: recreated median error {error}")
        recreated.append(c)
    actual = pd.concat(actual, ignore_index=True)
    actual.to_parquet(OUT / "mb183_actual_r3_flat_cells.parquet", index=False)
    rows = [{"cruise": cruise, "median_reference_m": g.reference_m.median(), **metrics(g)}
            for cruise, g in actual.groupby("cruise")]
    pd.DataFrame(rows).to_csv(OUT / "mb183_actual_r3_flat_cells.tsv", sep="\t", index=False)
    recreated = pd.concat(recreated, ignore_index=True)
    recreated.to_parquet(OUT / "mb183_recreated_flat_cells.parquet", index=False)
    rows = []
    for cruise, g in recreated[recreated.complete].groupby("cruise"):
        for cut in ("r3", *CUTS):
            col = "median_depth_m" if cut == "r3" else f"{cut}_depth_m"
            s = g[g[col].notna()].copy()
            s["residual_m"] = s[col] - s.reference_m
            s["residual_pct"] = s.residual_m / s.reference_m * 100
            base = g.loc[s.index]
            rows.append({"cruise": cruise, "method": cut, "n_before": len(g),
                         "lost_cells": len(g) - len(s),
                         "base_abs_p50_m_same_cells": base.residual_m.abs().median(),
                         "base_abs_p95_m_same_cells": base.residual_m.abs().quantile(.95),
                         **metrics(s)})
    pd.DataFrame(rows).to_csv(OUT / "mb183_cruise_cell_method_comparison.tsv", sep="\t", index=False)
    print(pd.DataFrame(rows).round(3).to_string(index=False), flush=True)


if __name__ == "__main__":
    main()
