"""Replay the November 12 samples under an isolated comparison root."""

import argparse
import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path


REPO = Path.cwd()
SOURCE = Path("/mnt/data2/00-Data/ship")
OUTPUT = REPO / "ncei/derived/declutter_check_20261120"
HISTORY = SOURCE / "ncei/derived/trackline_refactor_check"


def load(path):
    spec = importlib.util.spec_from_file_location("historical_check", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def trackline(stage, sample):
    driver = load(HISTORY / "run_samples.py")
    driver.S = OUTPUT / stage / "trackline"
    driver.I = driver.S / "inputs"
    driver.I.mkdir(parents=True, exist_ok=True)
    if sample == "file_cells":
        points = driver.S / "point-qc/derived_reg_chk/bathymetry_points.parquet"
        points.parent.mkdir(parents=True, exist_ok=True)
        if not points.exists():
            points.symlink_to(HISTORY / "point-qc/derived_reg_chk/bathymetry_points.parquet")
    if sample == "mgd77t_points":
        for label, args in (
            ("independent", ()),
            ("classified", ("--classification-manifest", driver.R / "trackline/source_manifest.parquet")),
        ):
            driver.run("mgd77t-points", "--workers", 1, "--tracks", "ar1-06",
                       "--no-legacy-comparison", "--output-root", driver.S / f"mgd77t_points_{label}", *args)
    elif sample == "mgd77t_netcdf":
        import csv

        inventory = HISTORY / "inputs/faa_inventory.csv"
        with inventory.open() as handle:
            row = next(csv.DictReader(handle))
        target = driver.S / "mgd77t_netcdf_single"
        target.mkdir(exist_ok=True)
        driver.run("mgd77t-netcdf", "--input", row["source_file"], "--header", row["formal_header"],
                   "--legacy-netcdf", row["legacy_netcdf"], "--output", target / "cntl01rr.nc")
        batch = driver.S / "mgd77t_netcdf_batch"
        driver.run("mgd77t-netcdf", "--inventory", inventory, "--output-root", batch)
        products = [batch / "netcdf/cntl01rr.nc", batch / "row_mapping/cntl01rr.parquet"]
        mtimes = [path.stat().st_mtime_ns for path in products]
        driver.run("mgd77t-netcdf", "--inventory", inventory, "--output-root", batch, "--verify-only")
        assert mtimes == [path.stat().st_mtime_ns for path in products]
    elif sample == "quality" and (REPO / "ncei/trackline/source_overlap.py").exists():
        within = driver.mod("source_overlap")
        between = driver.mod("branch_overlap")
        policy = driver.mod("quality_policy")
        driver.dirs(within, "quality-policy", "DERIVED_DIR")
        driver.dirs(between, "quality-policy", "DERIVED_DIR")
        driver.dirs(policy, "quality-policy", "DERIVED_DIR")
        for folder in ("singlebeam", "multibeam", "regional_mrar"):
            link = within.DERIVED_DIR / folder / "cells_1min"
            link.parent.mkdir(exist_ok=True)
            if not link.exists():
                link.symlink_to(driver.D / folder / "cells_1min", target_is_directory=True)
        driver.run("quality-policy", "--overwrite")
    else:
        getattr(driver, sample)()


def jamstec(stage, sample):
    driver = load(REPO / ".trellis/tasks/11-12-ship-refactor/research/jamstec_refactor_check.py")
    driver.JAM = SOURCE / "jamstec/multibeam"
    driver.CHECK = (OUTPUT / stage / "jamstec").resolve()
    driver.RESULTS = driver.CHECK / "comparison_results.tsv"
    driver.relative = lambda path: str(path.relative_to(SOURCE))
    run = driver.run

    def preserve_products(command, root, *args):
        run(command, root, *args)
        for owner, name in (
            ("manifest", "file_manifest"),
            ("file-cells", "file_cells_manifest_1min"),
        ):
            if command == owner:
                shutil.copyfile(root / f"manifests/{name}.parquet", root / f"{name}_{owner}.parquet")

    driver.run = preserve_products
    getattr(driver, f"check_{sample}")()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("stage")
    parser.add_argument("chain", choices=("trackline", "jamstec"))
    parser.add_argument("sample")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", args.stage):
        parser.error("stage must be a single comparison directory name")
    if args.stage == "baseline":
        paths = ("ncei/trackline", "jamstec/multibeam", "_common/singlebeam_bias.py", "_common/script_utils.py")
        result = subprocess.run(["git", "diff", "--quiet", "841843e", "--", *paths])
        if result.returncode and REPO != SOURCE:
            driver = Path(__file__).resolve()
            os.chdir(SOURCE)
            os.execv(sys.executable, [sys.executable, str(driver), *sys.argv[1:]])
        if result.returncode:
            parser.error("baseline package sources differ from 841843e; use a checkout of 841843e")
    sys.path.insert(0, str(REPO))
    globals()[args.chain](args.stage, args.sample)


if __name__ == "__main__":
    main()
