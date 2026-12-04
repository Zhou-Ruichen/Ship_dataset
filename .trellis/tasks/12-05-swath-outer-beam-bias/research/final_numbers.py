"""Summarize retained tables for the result record without decoding again."""
from pathlib import Path
import json
import os
import runpy

os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[:8])
import pandas as pd

ROOT = Path("/mnt/data2/00-Data/ship")
OUT = Path("/mnt/data3/ship_work/swath_outer_beam_20261205")
METRICS = runpy.run_path(str(ROOT / ".trellis/tasks/12-05-swath-outer-beam-bias/research/summarize.py"))["metrics"]


def main():
    width = pd.read_parquet(OUT / "width_sector_cruise_cells.parquet")
    rows = [{"decade": decade, "width_zone": str(zone), "cruises": g.cruise.nunique(), **METRICS(g)}
            for (decade, zone), g in width[width.flat].groupby(["decade", "width_zone"], observed=True)]
    pd.DataFrame(rows).to_csv(OUT / "flat_width_decade.tsv", sep="\t", index=False)
    versions = {15: pd.read_parquet(OUT / "cruise_cells.parquet")}
    for angle in (10, 20):
        versions[angle] = pd.read_parquet(OUT / f"cruise_cells_reference{angle}.parquet")
    common = None
    for angle, c in versions.items():
        keys = set(c.loc[c.complete & c.flat & (c.reference_m > 1000),
                         ["cruise", "cell"]].itertuples(index=False, name=None))
        common = keys if common is None else common & keys
    rows = []
    for angle, c in sorted(versions.items()):
        mask = pd.MultiIndex.from_frame(c[["cruise", "cell"]]).isin(common)
        rows.append({"central_angle_deg": angle, **METRICS(c.loc[mask])})
    pd.DataFrame(rows).to_csv(OUT / "central_reference_sensitivity.tsv", sep="\t", index=False)
    manifests = ["selected_files", "hydrosweep_additional_files", "mb183_other_cruise_files"]
    files = pd.concat([pd.read_parquet(OUT / f"{name}.parquet") for name in manifests],
                      ignore_index=True).drop_duplicates(["cruise", "filekey"])
    stats = [json.loads((OUT / "points" / row.cruise / f"{row.filekey}.json").read_text())
             for row in files.itertuples(index=False)]
    summary = {"total_cruises": int(files.cruise.nunique()), "total_files": len(files),
               "total_source_bytes": int(files.raw_bytes.sum()),
               "total_selected_before_qc": sum(s["points_before_qc"] for s in stats),
               "total_selected_after_qc": sum(s["points"] for s in stats),
               "finite_angle_points_after_qc": sum(s["finite_angle_points"] for s in stats),
               "all_selected_counts_match": all(s["count_match"] for s in stats),
               "max_file_median_error_m": max(s["max_median_difference_m"] for s in stats),
               "manifests": {name: len(pd.read_parquet(OUT / f"{name}.parquet")) for name in manifests}}
    global_ = pd.read_parquet(OUT / "global_sample_cells.parquet")
    summary["complete_global_cells"] = int(global_.fully_decoded.sum())
    summary["complete_global_outer_width75_pct"] = (
        float(global_.known_all_outer_width75.sum() / global_.fully_decoded.sum() * 100))
    summary["complete_global_outer55_pct"] = (
        float(global_.known_all_outer55.sum() / global_.fully_decoded.sum() * 100))
    summary["strict_primary_sources_in_complete_global_cells"] = (
        global_[global_.fully_decoded].strict_primary_source.value_counts().to_dict())
    full = pd.read_parquet(OUT / "mb183_recreated_flat_cells.parquet")
    complete = full[full.complete]
    summary["mb183_complete_cruise_cells"] = len(complete)
    summary["mb183_max_complete_cruise_median_error_m"] = (
        float((complete.depth_m - complete.median_depth_m).abs().max()))
    (OUT / "delivery_summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()
