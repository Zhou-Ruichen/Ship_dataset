"""Write compact, reproducible effect and coverage tables."""
from pathlib import Path
import json
import os

os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[:8])
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

OUT = Path("/mnt/data3/ship_work/swath_outer_beam_20261205")
ROOT = Path("/mnt/data2/00-Data/ship")
CUTS = ("cut55", "cut65", "width70", "beam50", "cos2")


def metrics(x):
    return {"n": len(x), "median_m": float(x.residual_m.median()),
            "median_pct": float(x.residual_pct.median()),
            "abs_p50_m": float(x.residual_m.abs().median()),
            "abs_p95_m": float(x.residual_m.abs().quantile(.95)),
            "p10_m": float(x.residual_m.quantile(.10)),
            "p90_m": float(x.residual_m.quantile(.90))}


def main():
    c = pd.read_parquet(OUT / "cruise_cells.parquet")
    f = pd.read_parquet(OUT / "file_cells.parquet")
    p = pd.read_parquet(OUT / "matched_soundings.parquet")
    # Cross-track distance avoids conditioning the horizontal coordinate
    # directly on the sounding depth used to compute geometric angle G.
    p["width_zone"] = pd.cut(p.cross_fraction.abs(), [0, .25, .5, .75, .9, 1.001],
                             labels=["0-.25", ".25-.5", ".5-.75", ".75-.9", ".9-1"],
                             include_lowest=True)
    width_keys = ["cruise", "filekey", "cell", "mb_format", "sonar_model", "decade", "width_zone"]
    width = p.groupby(width_keys, observed=True).agg(
        residual_m=("residual_m", "median"), residual_pct=("residual_pct", "median"),
        reference_m=("reference_m", "first"), flat=("flat", "first"),
        depth_bin=("depth_bin", "first"), slope_bin=("slope_bin", "first"),
        n_other_cruises=("n_other_cruises", "first"),
        n_reference_neighbors=("n_reference_neighbors", "first"),
        soundings=("depth_m", "size")).reset_index()
    width = width.groupby([k for k in width_keys if k != "filekey"], observed=True).agg(
        residual_m=("residual_m", "median"), residual_pct=("residual_pct", "median"),
        reference_m=("reference_m", "first"), flat=("flat", "first"),
        depth_bin=("depth_bin", "first"), slope_bin=("slope_bin", "first"),
        n_other_cruises=("n_other_cruises", "first"),
        n_reference_neighbors=("n_reference_neighbors", "first"),
        soundings=("soundings", "sum")).reset_index()
    width.to_parquet(OUT / "width_sector_cruise_cells.parquet", index=False)
    for label, subset, groups in [
        ("flat_width_format", width[width.flat], ["mb_format", "width_zone"]),
        ("flat_width_sonar_depth", width[width.flat], ["sonar_model", "depth_bin", "width_zone"]),
        ("flat_width_cruise", width[width.flat], ["cruise", "mb_format", "width_zone"]),
        ("slope_width", width[width.n_reference_neighbors >= 3], ["slope_bin", "width_zone"]),
    ]:
        rows = [{**dict(zip(groups, k if isinstance(k, tuple) else (k,))), **metrics(g),
                 "cruises": g.cruise.nunique(), "cells": g.cell.nunique(),
                 "soundings": int(g.soundings.sum())}
                for k, g in subset.groupby(groups, observed=True)]
        pd.DataFrame(rows).to_csv(OUT / f"{label}.tsv", sep="\t", index=False)
    wi = width[width.width_zone == "0-.25"]
    wo = width[width.width_zone.isin([".75-.9", ".9-1"])]
    wp = wo.merge(wi, on=["cruise", "cell", "mb_format", "sonar_model", "decade"],
                  suffixes=("_outer", "_inner"))
    wp["outer_minus_inner_m"] = wp.residual_m_outer - wp.residual_m_inner
    wp["outer_minus_inner_pct"] = wp.outer_minus_inner_m / wp.reference_m_outer * 100
    wp.to_parquet(OUT / "same_cell_width_pairs.parquet", index=False)
    rows = []
    for (fmt, zone), g in wp[wp.flat_outer].groupby(["mb_format", "width_zone_outer"], observed=True):
        rows.append({"mb_format": fmt, "width_zone": zone, "n": len(g),
                     "cruises": g.cruise.nunique(), "median_m": g.outer_minus_inner_m.median(),
                     "median_pct": g.outer_minus_inner_pct.median(),
                     "q10_m": g.outer_minus_inner_m.quantile(.10),
                     "q90_m": g.outer_minus_inner_m.quantile(.90)})
    pd.DataFrame(rows).to_csv(OUT / "same_cell_width_pair_summary.tsv", sep="\t", index=False)
    min_width = f.groupby(["cruise", "cell"]).min_abs_width.min().rename("min_abs_width").reset_index()
    c = c.merge(min_width, on=["cruise", "cell"], validate="one_to_one")
    c["outer_only_width75"] = c.min_abs_width > .75
    # Exact angular sectors, equal files then equal target cruise-cell votes.
    p["zone"] = pd.cut(p.angle_deg.abs(), [0, 15, 35, 55, 65, 91],
                       labels=["0-15", "15-35", "35-55", "55-65", "65+"],
                       include_lowest=True)
    keys = ["cruise", "filekey", "cell", "mb_format", "sonar_model", "decade", "zone"]
    a = p.groupby(keys, observed=True).agg(
        residual_m=("residual_m", "median"), residual_pct=("residual_pct", "median"),
        reference_m=("reference_m", "first"), flat=("flat", "first"),
        depth_bin=("depth_bin", "first"), slope_bin=("slope_bin", "first"),
        n_other_cruises=("n_other_cruises", "first"),
        n_reference_neighbors=("n_reference_neighbors", "first"),
        soundings=("depth_m", "size")).reset_index()
    a = a.groupby([k for k in keys if k != "filekey"], observed=True).agg(
        residual_m=("residual_m", "median"), residual_pct=("residual_pct", "median"),
        reference_m=("reference_m", "first"), flat=("flat", "first"),
        depth_bin=("depth_bin", "first"), slope_bin=("slope_bin", "first"),
        n_other_cruises=("n_other_cruises", "first"),
        n_reference_neighbors=("n_reference_neighbors", "first"),
        soundings=("soundings", "sum")).reset_index()
    a.to_parquet(OUT / "angular_sector_cruise_cells.parquet", index=False)
    for label, subset, groups in [
        ("flat_sectors_format", a[a.flat], ["mb_format", "zone"]),
        ("flat_sectors_sonar_depth", a[a.flat], ["sonar_model", "depth_bin", "zone"]),
        ("flat_sectors_decade", a[a.flat], ["decade", "zone"]),
        ("flat_sectors_cruise", a[a.flat], ["cruise", "mb_format", "sonar_model", "zone"]),
        ("slope_sectors", a[a.n_reference_neighbors >= 3], ["slope_bin", "zone"]),
        ("flat_sectors_two_references", a[a.flat & (a.n_other_cruises >= 2)], ["mb_format", "zone"]),
    ]:
        rows = [{**dict(zip(groups, k if isinstance(k, tuple) else (k,))), **metrics(g),
                 "cruises": g.cruise.nunique(), "cells": g.cell.nunique(),
                 "soundings": int(g.soundings.sum())}
                for k, g in subset.groupby(groups, observed=True)]
        pd.DataFrame(rows).to_csv(OUT / f"{label}.tsv", sep="\t", index=False)
    # Both sectors use the same independent central-beam reference.
    # Pair only identical target cruise, cell and sonar, keeping terrain fixed.
    inner = a[a.zone == "0-15"]
    outer = a[a.zone.isin(["55-65", "65+"])]
    pair = outer.merge(inner, on=["cruise", "cell", "mb_format", "sonar_model", "decade"],
                        suffixes=("_outer", "_inner"))
    pair["outer_minus_inner_m"] = pair.residual_m_outer - pair.residual_m_inner
    pair["outer_minus_inner_pct"] = pair.outer_minus_inner_m / pair.reference_m_outer * 100
    pair.to_parquet(OUT / "same_cell_angular_pairs.parquet", index=False)
    paired = []
    for (fmt, zone), g in pair[pair.flat_outer].groupby(["mb_format", "zone_outer"], observed=True):
        paired.append({"mb_format": fmt, "zone": zone, "n": len(g),
                       "cruises": g.cruise.nunique(),
                       "median_m": g.outer_minus_inner_m.median(),
                       "median_pct": g.outer_minus_inner_pct.median(),
                       "q10_m": g.outer_minus_inner_m.quantile(.10),
                       "q90_m": g.outer_minus_inner_m.quantile(.90)})
    pd.DataFrame(paired).to_csv(OUT / "same_cell_angular_pair_summary.tsv", sep="\t", index=False)
    # Cell impacts preserve the production median hierarchy and exact complete cells.
    rows = []
    method_subsets = [
        ("flat_deep_complete", c[c.flat & c.complete & (c.reference_m > 1000)]),
        ("all_deep_complete", c[c.complete & (c.reference_m > 1000)]),
        ("all_complete", c[c.complete]),
    ]
    for subset_name, subset in method_subsets:
        for cut in CUTS:
            kept = subset[subset[f"{cut}_depth_m"].notna()].copy()
            kept["residual_m"] = kept[f"{cut}_depth_m"] - kept.reference_m
            kept["residual_pct"] = kept.residual_m / kept.reference_m * 100
            base = subset.loc[kept.index]
            row = {"subset": subset_name, "method": cut, "n_before": len(subset),
                   "n_kept": len(kept), "n_lost": len(subset) - len(kept),
                   "n_compared_residuals": int(kept.residual_m.notna().sum()),
                   "base_abs_p50_m_same_cells": base.residual_m.abs().median(),
                   "base_abs_p95_m_same_cells": base.residual_m.abs().quantile(.95),
                   **metrics(kept)}
            delta = kept[f"{cut}_depth_m"] - base.median_depth_m
            row["change_abs_p50_m"] = delta.abs().median()
            row["change_abs_p95_m"] = delta.abs().quantile(.95)
            rows.append(row)
    pd.DataFrame(rows).to_csv(OUT / "cell_method_comparison.tsv", sep="\t", index=False)
    sector_rows = []
    for flat_label, subset in [
        ("flat_deep", c[c.flat & (c.reference_m > 1000) & c.complete]),
        ("all_deep", c[(c.reference_m > 1000) & c.complete]),
    ]:
        for label, mask in [("all", np.ones(len(subset), dtype=bool)),
                            ("outer_only55", subset.outer_only55),
                            ("outer_only_width75", subset.outer_only_width75),
                            ("no_central15", subset.no_central15)]:
            s = subset.loc[mask]
            sector_rows.append({"subset": flat_label, "selection": label,
                                "cruises": s.cruise.nunique(), **metrics(s)})
        for fmt, g in subset.groupby("mb_format"):
            sector_rows.append({"subset": flat_label, "selection": f"format{fmt}",
                                "cruises": g.cruise.nunique(), **metrics(g)})
    pd.DataFrame(sector_rows).to_csv(OUT / "cell_residual_summary.tsv", sep="\t", index=False)
    global_ = pd.read_parquet(OUT / "global_sample_cells.parquet")
    contributors = pd.read_parquet(OUT / "r3_all_contributors_sample_cells.parquet")
    exposure = contributors.merge(c[["cruise", "cell", "complete", "outer_only_width75"]],
                                   on=["cruise", "cell"], how="left")
    exposure["known_all_outer_width75"] = (
        exposure.complete.fillna(False) & exposure.outer_only_width75.fillna(False))
    global_["known_all_outer_width75"] = global_.cell.map(
        exposure.groupby("cell").known_all_outer_width75.all())
    global_.to_parquet(OUT / "global_sample_cells.parquet", index=False)
    full_global = global_[global_.fully_decoded]
    effects = []
    for cut in CUTS:
        kept = full_global[full_global[f"{cut}_depth_m"].notna()]
        delta = kept[f"{cut}_depth_m"] - kept.r3_depth_m
        effects.append({"method": cut, "complete_sample_cells": len(full_global),
                        "lost_cells": len(full_global) - len(kept),
                        "changed_cells": int((delta.abs() > 1e-8).sum()),
                        "change_abs_p50_m": delta.abs().median(),
                        "change_abs_p95_m": delta.abs().quantile(.95),
                        "change_abs_max_m": delta.abs().max()})
    pd.DataFrame(effects).to_csv(OUT / "global_method_coverage.tsv", sep="\t", index=False)
    n_r3 = pq.ParquetFile(ROOT / "ncei/derived/swath_qc_20261120_file_r3/combined_cells_1min.parquet").metadata.num_rows
    primary_keys = set(pd.read_parquet(OUT / "selected_files.parquet", columns=["filekey"]).filekey)
    stats = [json.loads(p.read_text()) for p in (OUT / "points").glob("*/*.json")
             if p.stem in primary_keys]
    summary = {
        "decoded_files": len(stats), "decoded_cruises": c.cruise.nunique(),
        "points_before_qc": sum(s["points_before_qc"] for s in stats),
        "points_after_qc": sum(s["points"] for s in stats),
        "finite_angle_points": sum(s["finite_angle_points"] for s in stats),
        "all_counts_match": all(s["count_match"] for s in stats),
        "max_file_median_difference_m": max(s["max_median_difference_m"] for s in stats),
        "r3_global_cells": n_r3, "sample_global_cells": len(global_),
        "fully_decoded_global_cells": int(global_.fully_decoded.sum()),
        "known_global_outer_only55_cells": int(global_.known_all_outer55.sum()),
        "known_global_no_central15_cells": int(global_.known_no_central15.sum()),
        "known_global_outer_only_width75_cells": int(global_.known_all_outer_width75.sum()),
        "global_outer_only_width75_confirmed_lower_bound_pct":
            global_.known_all_outer_width75.sum() / n_r3 * 100,
        "global_outer_only55_confirmed_lower_bound_pct": global_.known_all_outer55.sum() / n_r3 * 100,
        "complete_cruise_cells": int(c.complete.sum()),
        "complete_outer_only55_cruise_cells": int((c.complete & c.outer_only55).sum()),
        "complete_outer_only_width75_cruise_cells": int((c.complete & c.outer_only_width75).sum()),
        "matched_deep_soundings": len(p), "matched_flat_deep_soundings": int(p.flat.sum()),
        "flat_deep_complete_cruise_cells": int((c.flat & c.complete & (c.reference_m > 1000)).sum()),
        "flat_deep_outer_only55_complete_cruise_cells": int(
            (c.flat & c.complete & (c.reference_m > 1000) & c.outer_only55).sum()),
    }
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2, default=int))
    print(json.dumps(summary, indent=2, default=int))


if __name__ == "__main__":
    main()
