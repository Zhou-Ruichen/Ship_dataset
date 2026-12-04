"""Reproduce selected r3 soundings and retain cross-track diagnostics."""
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import json
import os
import subprocess
import time

os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[:8])
import numpy as np
import pandas as pd

from _common.cells import compute_bins
from ncei.swath.decode import (
    ENVIRONMENT, MBIO_FLAG_FORMATS, BEAM_COLUMNS, prepare_input, listing_args,
    navigation_listing, run_listing, read_beams, join_beams, duplicate_ping_indices,
)
from ncei.swath.quality import navigation_speed, apply_edits, read_esf
from ncei.swath.selection import basic_checks, excluded_pings
from ncei.swath.sources import Source

ROOT = Path("/mnt/data2/00-Data/ship")
OUT = Path("/mnt/data3/ship_work/swath_outer_beam_20261205")
SWATH = ROOT / "ncei/derived/swath_rebuild_20261120"
QC = ROOT / "ncei/derived/swath_qc_20261120_file_r3"


def decode_one(row):
    started = time.monotonic()
    key, cruise = row["filekey"], row["cruise"]
    dest = OUT / "points" / cruise
    dest.mkdir(parents=True, exist_ok=True)
    stats_path = dest / f"{key}.json"
    if stats_path.exists():
        return json.loads(stats_path.read_text())
    source_path = Path(row["source_path"])
    source = Source(cruise, source_path, source_path.parent, Path(row["relpath"]),
                    int(row["file_ordinal"]), key, int(row["mb_format"]),
                    str(row["format_note"]), int(row["raw_bytes"]))
    with TemporaryDirectory(dir=OUT / "scratch", prefix=f"{key}-") as tmp:
        work = Path(tmp)
        path = prepare_input(source, work, ENVIRONMENT)
        args = listing_args(path, source.mb_format, ENVIRONMENT)
        nav = navigation_listing(args, work)
        u3path = work / "u3.tsv"
        # D: horizontal cross-track metres. G: atan(D/(depth-sensor_depth)), degrees.
        run_listing([*args, "-MA", "-U3", "-OMN#XYzHFDG", f"-X{u3path}"],
                    stdout=subprocess.DEVNULL)
        cols = [*BEAM_COLUMNS, "mbio_flag", "acrosstrack_m", "angle_deg"]
        types = {"epoch": str, "native_ping_counter": "int64", "beam_index": "int64",
                 "mbio_flag": "int16", **dict.fromkeys(cols[3:7] + cols[8:], "float64")}
        u3 = pd.read_csv(u3path, sep="\t", header=None, names=cols, dtype=types,
                         float_precision="round_trip", skipinitialspace=True)
        u0path = work / "u0.tsv"
        run_listing([*args, "-MA", "-U0", "-OMN#XYzH", f"-X{u0path}"],
                    stdout=subprocess.DEVNULL)
        u0 = read_beams(u0path)
        beams = join_beams(u3, u0, nav, classify_flags=source.mb_format in MBIO_FLAG_FORMATS)
        beams["mbio_flag"] = u3.mbio_flag.to_numpy()
        beams["angle_deg"] = u3.angle_deg.to_numpy()
        beams["acrosstrack_m"] = u3.acrosstrack_m.to_numpy()
        ping = beams.ping_navigation_record_index
        # Separate port and starboard half-widths prevent asymmetric swaths
        # from changing the meaning of normalized transverse distance.
        x = beams.acrosstrack_m.where(np.isfinite(beams.depth_raw))
        max_port = (-x.clip(upper=0)).groupby(ping).transform("max").to_numpy()
        max_starboard = x.clip(lower=0).groupby(ping).transform("max").to_numpy()
        scale = np.where(x < 0, max_port, max_starboard)
        beams["cross_fraction"] = np.divide(x, scale, out=np.zeros(len(x)), where=scale > 0)
        max_beam = beams.beam_index.groupby(ping).transform("max").to_numpy()
        beams["beam_fraction"] = np.divide(2 * beams.beam_index, max_beam,
                                           out=np.zeros(len(x)), where=max_beam > 0) - 1
        duplicates = duplicate_ping_indices(u3[cols[:8]], u0, beams, nav)
        multiplicity = np.zeros(len(nav), dtype=np.int64)
        for i in np.flatnonzero(np.abs(np.diff(nav.epoch_us.to_numpy())) <= 1) + 1:
            multiplicity[i] = multiplicity[i - 1] + 1
        nav["esf_ping_multiplicity"] = multiplicity
        speed_rejected, _ = navigation_speed(nav, 100.0)
        rejected_records = nav.ping_navigation_record_index.to_numpy()[speed_rejected]
        good = beams.native_quality_state.eq("good").to_numpy()
        esf = row.get("archive_esf_path")
        if isinstance(esf, str) and esf:
            good = apply_edits(beams, nav, good, read_esf(Path(esf)))
        exclusions = pd.read_parquet(SWATH / "excluded_pings.parquet")
        identities = set(exclusions[exclusions.filekey == key][[
            "ping_navigation_record_index", "epoch_us", "native_ping_counter"
        ]].itertuples(index=False, name=None))
        depth = beams.depth_raw.to_numpy() * row["sign_flip"]
        basic = basic_checks(beams.lon.to_numpy(), beams.lat.to_numpy(), depth)["point_check_pass_basic"]
        selected = (basic & good & beams.valid_ping_navigation.to_numpy()
                    & ~excluded_pings(beams, identities)
                    & ~ping.isin(rejected_records).to_numpy()
                    & ~ping.isin(duplicates).to_numpy())
        p = beams.loc[selected, ["lon", "lat", "angle_deg", "cross_fraction", "beam_fraction"]].copy()
        p["depth_m"] = depth[selected]
        lb, ab = compute_bins(p.lon.to_numpy(), p.lat.to_numpy(), cells_per_degree=60.0)
        p["cell"] = ab * 21601 + lb
        # These comparisons detect a changed sounding selection or wrong grid
        # arithmetic before either can become a cross-track bias observation.
        original = pd.read_parquet(SWATH / "file_cells_1min" / cruise / f"{key}.parquet",
                                   columns=["lon_bin", "lat_bin", "n_points_pass", "median_depth_m"])
        original["cell"] = original.lat_bin * 21601 + original.lon_bin
        computed = p.groupby("cell").depth_m.agg(["size", "median"])
        check = original.set_index("cell").join(computed, how="outer")
        count_match = bool((check.n_points_pass == check["size"]).all())
        median_diff = float((check.median_depth_m - check["median"]).abs().max())
        if len(p) != row["n_selected"] or not count_match or median_diff > 1e-8:
            raise ValueError(f"{cruise}/{key}: r3 differs: points={len(p)}/{row['n_selected']}, "
                             f"counts={count_match}, max median difference={median_diff}")
        removals = pd.read_parquet(QC / "removed_cells.parquet",
                                   filters=[("unit_id", "==", key)],
                                   columns=["cell_id"])
        removed = removals.cell_id.str.split("_", expand=True)
        if len(removed):
            removed_keys = removed[1].astype("int64") * 21601 + removed[2].astype("int64")
            p = p[~p.cell.isin(removed_keys)]
        for name in ("angle_deg", "cross_fraction", "beam_fraction"):
            p[name] = p[name].astype("float32")
        p.to_parquet(dest / f"{key}.parquet", index=False, compression="zstd")
        result = {"cruise": cruise, "filekey": key, "points_before_qc": int(selected.sum()),
                  "points": len(p), "cells": p.cell.nunique(),
                  "count_match": count_match, "max_median_difference_m": median_diff,
                  "finite_angle_points": int(np.isfinite(p.angle_deg).sum()),
                  "angle_min": float(p.angle_deg.min()), "angle_max": float(p.angle_deg.max()),
                  "seconds": time.monotonic() - started}
        stats_path.write_text(json.dumps(result, indent=2))
        return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--files-table", type=Path, default=OUT / "selected_files.parquet")
    args = parser.parse_args()
    (OUT / "scratch").mkdir(exist_ok=True)
    f = pd.read_parquet(args.files_table)
    signs = pd.read_parquet(SWATH / "cruises.parquet", columns=["cruise", "sign_flip"])
    f = f.merge(signs, on="cruise")
    # Short jobs first expose the actual sample quickly; every selected file is retained.
    f = f.sort_values("n_rows")
    if args.limit:
        f = f.head(args.limit)
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(decode_one, row): row for row in f.to_dict("records")}
        for n, future in enumerate(as_completed(futures), 1):
            result = future.result()
            print(json.dumps({"completed": n, "total": len(f), **result}), flush=True)


if __name__ == "__main__":
    main()
