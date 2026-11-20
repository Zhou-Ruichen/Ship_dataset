#!/usr/bin/env python3
"""
01_build_multibeam_manifest.py

Build file_manifest and subzip_manifest from NCEI multibeam .dat files.

Reads:
  - raw/dat_by_subzip/         (all files, recursively)
  - docs/dat_manifest.tsv      (known dat file index, optional)
  - raw/subzips_bad/           (corrupt subzip names for status flagging)

Writes (full mode):
  - manifests/file_manifest.parquet + .tsv
  - manifests/subzip_manifest.parquet + .tsv
  - manifests/nonstandard_dat_files.tsv
  - docs/format_audit_report.md
  - output/logs/01_build_multibeam_manifest.log

Writes (sample/targeted mode):
  - manifests/samples/file_manifest_sample.parquet + .tsv
  - manifests/samples/subzip_manifest_sample.parquet + .tsv
  - manifests/samples/nonstandard_dat_files_sample.tsv
  - docs/format_audit_report_sample.md

Recognized formats:
  - 3-col:  lon lat depth                          -> ok_xyz_3col
  - 6-col:  date time sonar_idx lon lat depth       -> ok_xyz_6col_time_sonar_lonlatdepth
  - Other:  non-bathymetric or unrecognizable       -> various non-ok statuses

Usage:
    # Full run (overwrites):
    python 01_build_multibeam_manifest.py --overwrite

    # Random sample:
    python 01_build_multibeam_manifest.py --sample-n-files 20

    # Targeted sample by regex:
    python 01_build_multibeam_manifest.py --include-filename-regex 'dist_p10r|_t[.]dat$|T[0-9]{8}[.]dat$'
    python 01_build_multibeam_manifest.py --include-path-regex '2_OpenCheckData'

    # Limit files:
    python 01_build_multibeam_manifest.py --limit-files 100
"""

import argparse
import csv
import logging
import os
import re
import random
from pathlib import Path
from typing import Optional

import pandas as pd

from _common.file_io import atomic_write_df
from _common.script_utils import setup_logging

from ._paths import PROJECT_ROOT
from .manifest_report import write_audit_report
from .dat_audit import (
    LAYOUT_UNKNOWN,
    NON_OK_STATUSES,
    OK_STATUSES,
    audit_dat_file,
)

ROOT_DIR = PROJECT_ROOT

DAT_BY_SUBZIP = ROOT_DIR / "raw" / "dat_by_subzip"
DAT_MANIFEST_TSV = ROOT_DIR / "docs" / "dat_manifest.tsv"
SUBZIPS_BAD_DIR = ROOT_DIR / "raw" / "subzips_bad"

LOG_PATH = ROOT_DIR / "output" / "logs" / "01_build_multibeam_manifest.log"

SAMPLE_DIR = ROOT_DIR / "manifests" / "samples"

RE_TRANSIT_FILENAME = re.compile(r"^(T\d{8}\.dat|.*_t\.dat)$", re.IGNORECASE)
RE_DATE_YYYYMMDD = re.compile(r"(?:^|[^0-9])(\d{8})(?:[^0-9]|$)")

# ---------------------------------------------------------------------------
# Status constants
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Data layout constants
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Range constants
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Range-check helpers
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Output path resolution
# ---------------------------------------------------------------------------
def get_output_paths(is_sample: bool):
    """Return (file_manifest_pq, file_manifest_tsv, subzip_manifest_pq,
    subzip_manifest_tsv, nonstandard_tsv, audit_report) based on mode."""
    if is_sample:
        return (
            SAMPLE_DIR / "file_manifest_sample.parquet",
            SAMPLE_DIR / "file_manifest_sample.tsv",
            SAMPLE_DIR / "subzip_manifest_sample.parquet",
            SAMPLE_DIR / "subzip_manifest_sample.tsv",
            SAMPLE_DIR / "nonstandard_dat_files_sample.tsv",
            ROOT_DIR / "docs" / "format_audit_report_sample.md",
        )
    return (
        ROOT_DIR / "manifests" / "file_manifest.parquet",
        ROOT_DIR / "manifests" / "file_manifest.tsv",
        ROOT_DIR / "manifests" / "subzip_manifest.parquet",
        ROOT_DIR / "manifests" / "subzip_manifest.tsv",
        ROOT_DIR / "manifests" / "nonstandard_dat_files.tsv",
        ROOT_DIR / "docs" / "format_audit_report.md",
    )


# ---------------------------------------------------------------------------
# Collect all files
# ---------------------------------------------------------------------------
def collect_all_files(base_dir: Path) -> list[dict]:
    entries = []
    for dirpath, _dirnames, filenames in os.walk(base_dir):
        dir_p = Path(dirpath)
        for fn in filenames:
            fp = dir_p / fn
            rel = fp.relative_to(base_dir)
            parts = rel.parts
            subzip_id = parts[0]
            relative_path = str(rel)
            stat = fp.stat()
            entries.append({
                "subzip_id": subzip_id,
                "relative_path": relative_path,
                "filename": fn,
                "ext": fp.suffix.lower(),
                "size_bytes": stat.st_size,
                "_full_path": str(fp),
            })
    return entries


def load_dat_manifest(path: Path) -> set[str]:
    if not path.exists():
        return set()
    known = set()
    with open(path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            p = row.get("Path", "").strip()
            if p:
                known.add(p)
    return known


def load_bad_subzips(bad_dir: Path) -> set[str]:
    bad = set()
    if not bad_dir.exists():
        return bad
    for fp in bad_dir.iterdir():
        if fp.is_file() and fp.suffix.lower() == ".zip":
            bad.add(fp.stem)
    return bad


# ---------------------------------------------------------------------------
# Audit a single .dat file
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Guess cruise_id, date, track_kind
# ---------------------------------------------------------------------------
def guess_metadata(subzip_id: str, filename: str) -> dict:
    if RE_TRANSIT_FILENAME.match(filename):
        track_kind = "transit"
    elif "_transit" in filename.lower() or "/transit/" in (subzip_id + "/" + filename).lower():
        track_kind = "transit"
    else:
        track_kind = "unknown_or_survey"

    cruise_id_guess = re.sub(
        r"_(?:bathymetry|leg\d+_bathymetry|bathymetry_dmo|bathymetry_pi)(?:_.*)?$",
        "", subzip_id,
    )
    if subzip_id.isdigit():
        cruise_id_guess = subzip_id

    date_guess = None
    m = re.match(r"^T(\d{8})\.dat$", filename, re.IGNORECASE)
    if m:
        date_guess = m.group(1)
    else:
        m = re.match(r"^(\d{8})\.dat$", filename)
        if m:
            date_guess = m.group(1)
        else:
            m = RE_DATE_YYYYMMDD.search(filename)
            if m:
                date_guess = m.group(1)

    return {
        "cruise_id_guess": cruise_id_guess or "",
        "date_guess": date_guess or "",
        "track_kind": track_kind,
    }


# ---------------------------------------------------------------------------
# Filter dat files by regex
# ---------------------------------------------------------------------------
def filter_dat_files(
    dat_files: list[dict],
    filename_regex: Optional[re.Pattern],
    path_regex: Optional[re.Pattern],
) -> list[dict]:
    if filename_regex is None and path_regex is None:
        return dat_files
    out = []
    for f in dat_files:
        if filename_regex and filename_regex.search(f["filename"]):
            out.append(f)
            continue
        if path_regex and path_regex.search(f["relative_path"]):
            out.append(f)
            continue
    return out


# ---------------------------------------------------------------------------
# Build file_manifest
# ---------------------------------------------------------------------------
def build_file_manifest(
    all_files: list[dict],
    known_dat_paths: set[str],
    bad_subzips: set[str],
    logger: logging.Logger,
    sample_n: Optional[int] = None,
    limit_files: Optional[int] = None,
    filename_regex: Optional[re.Pattern] = None,
    path_regex: Optional[re.Pattern] = None,
) -> pd.DataFrame:
    dat_files = [f for f in all_files if f["ext"] == ".dat"]
    non_dat_files = [f for f in all_files if f["ext"] != ".dat"]

    # Regex filter first (targeted sample)
    if filename_regex is not None or path_regex is not None:
        dat_files = filter_dat_files(dat_files, filename_regex, path_regex)
        logger.info(f"After regex filter: {len(dat_files)} dat files match")

    if limit_files is not None:
        dat_files = dat_files[:limit_files]

    if sample_n is not None and sample_n < len(dat_files):
        random.seed(42)
        dat_files = random.sample(dat_files, sample_n)
        logger.info(f"Sampled {sample_n} dat files for auditing")

    total_dat = len(dat_files)
    logger.info(f"Auditing {total_dat} dat files + {len(non_dat_files)} non-dat files")

    rows = []
    for i, fentry in enumerate(dat_files):
        if (i + 1) % 500 == 0:
            logger.info(f"  Progress: {i+1}/{total_dat}")

        audit = audit_dat_file(fentry["_full_path"], logger)
        meta = guess_metadata(fentry["subzip_id"], fentry["filename"])

        subzip = fentry["subzip_id"]
        is_bad_subzip = subzip in bad_subzips

        combined_status = audit["status"]
        if is_bad_subzip:
            combined_status = "bad_subzip"

        file_id = f"{subzip}::{fentry['filename']}"
        if len(fentry["relative_path"].split("/")) > 2:
            file_id = f"{subzip}::{fentry['relative_path']}"

        rows.append({
            "file_id": file_id,
            "subzip_id": subzip,
            "relative_path": fentry["relative_path"],
            "filename": fentry["filename"],
            "ext": fentry["ext"],
            "size_bytes": fentry["size_bytes"],
            **audit,
            **meta,
        })

    for fentry in non_dat_files:
        file_id = f"{fentry['subzip_id']}::{fentry['filename']}"
        rows.append({
            "file_id": file_id,
            "subzip_id": fentry["subzip_id"],
            "relative_path": fentry["relative_path"],
            "filename": fentry["filename"],
            "ext": fentry["ext"],
            "size_bytes": fentry["size_bytes"],
            "line_count": None, "col_count": None,
            "is_ascii": None, "has_header": None,
            "lon_min": None, "lon_max": None,
            "lat_min": None, "lat_max": None,
            "depth_min": None, "depth_max": None,
            "depth_sign": "", "status": "non_dat", "notes": "",
            "first_lines": "", "used_for_points": False,
            "data_layout": LAYOUT_UNKNOWN,
            "lon_col": None, "lat_col": None, "depth_col": None,
            "date_col": None, "time_col": None, "sonar_idx_col": None,
            "cruise_id_guess": "", "date_guess": "", "track_kind": "",
        })

    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Build subzip_manifest
# ---------------------------------------------------------------------------
def build_subzip_manifest(
    file_manifest: pd.DataFrame,
    bad_subzips: set[str],
    logger: logging.Logger,
) -> pd.DataFrame:
    rows = []
    for subzip_id, group in file_manifest.groupby("subzip_id"):
        n_files = len(group)
        n_dat = int((group["ext"] == ".dat").sum())
        n_pdf = int((group["ext"] == ".pdf").sum())
        n_txt = int((group["ext"] == ".txt").sum())

        dat_group = group[group["ext"] == ".dat"]
        ok_mask = dat_group["status"].isin(OK_STATUSES)
        n_readable = int(ok_mask.sum())
        non_ok = dat_group[~ok_mask]
        n_bad = int(len(non_ok[non_ok["status"] != "non_dat"]))
        total_size = int(group["size_bytes"].sum())

        lon_min = dat_group["lon_min"].min()
        lon_max = dat_group["lon_max"].max()
        lat_min = dat_group["lat_min"].min()
        lat_max = dat_group["lat_max"].max()
        depth_min = dat_group["depth_min"].min()
        depth_max = dat_group["depth_max"].max()

        depth_signs = dat_group["depth_sign"].dropna().unique()
        depth_sign = ""
        if len(depth_signs) == 1:
            depth_sign = depth_signs[0]
        elif len(depth_signs) > 1:
            depth_sign = "mixed"

        contains_transit = bool((dat_group["track_kind"] == "transit").any())

        cruise_ids = dat_group["cruise_id_guess"].dropna().unique()
        cruise_id_guess = cruise_ids[0] if len(cruise_ids) > 0 else ""

        is_bad = subzip_id in bad_subzips
        if is_bad:
            status = "bad_subzip"
        elif n_bad > 0 and n_readable == 0:
            status = "all_dat_bad"
        elif n_bad > 0:
            status = "partial_bad"
        else:
            status = "ok"

        rows.append({
            "subzip_id": subzip_id,
            "n_files": n_files,
            "n_dat_files": n_dat,
            "n_pdf_files": n_pdf,
            "n_txt_files": n_txt,
            "n_readable_dat": n_readable,
            "n_bad_dat": n_bad,
            "total_size_bytes": total_size,
            "lon_min": lon_min, "lon_max": lon_max,
            "lat_min": lat_min, "lat_max": lat_max,
            "depth_min": depth_min, "depth_max": depth_max,
            "depth_sign": depth_sign,
            "contains_transit": contains_transit,
            "cruise_id_guess": cruise_id_guess,
            "status": status, "notes": "",
        })

    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Nonstandard dat files export
# ---------------------------------------------------------------------------
def write_nonstandard_dat_files(
    file_manifest: pd.DataFrame,
    out_path: Path,
    logger: logging.Logger,
):
    dat = file_manifest[file_manifest["ext"] == ".dat"]
    ns = dat[dat["status"].isin(NON_OK_STATUSES)]
    if len(ns) == 0:
        logger.info("No non-standard dat files found.")
    else:
        logger.info(f"Writing {len(ns)} non-standard dat entries to {out_path}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    cols = ["relative_path", "filename", "subzip_id", "col_count",
            "status", "data_layout", "notes", "first_lines"]
    ns_out = ns[cols].copy()
    tmp = out_path.with_suffix(".tsv.tmp")
    ns_out.to_csv(tmp, sep="\t", index=False)
    os.replace(tmp, out_path)
    logger.info(f"Wrote nonstandard_dat_files: {out_path.name} ({len(ns)} rows)")


# ---------------------------------------------------------------------------
# Audit report
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Atomic write
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(
        description="Build file_manifest and subzip_manifest for NCEI multibeam data."
    )
    parser.add_argument(
        "--sample-n-files", type=int, default=None,
        help="Randomly sample N dat files for auditing.",
    )
    parser.add_argument(
        "--limit-files", type=int, default=None,
        help="Only audit the first N dat files.",
    )
    parser.add_argument(
        "--overwrite", action="store_true",
        help="Overwrite existing full-mode output files.",
    )
    parser.add_argument(
        "--include-filename-regex", type=str, default=None,
        help="Only audit dat files whose filename matches this regex.",
    )
    parser.add_argument(
        "--include-path-regex", type=str, default=None,
        help="Only audit dat files whose relative path matches this regex.",
    )
    args = parser.parse_args(argv)

    logger = setup_logging(LOG_PATH, "jamstec.manifest")
    logger.info("=" * 60)
    logger.info("Starting 01_build_multibeam_manifest.py")
    logger.info(f"Args: {vars(args)}")

    is_sample = (
        args.sample_n_files is not None
        or args.include_filename_regex is not None
        or args.include_path_regex is not None
    )

    (
        fm_pq, fm_tsv, sm_pq, sm_tsv,
        ns_tsv, audit_md,
    ) = get_output_paths(is_sample)

    if not is_sample:
        output_files = [fm_pq, fm_tsv, sm_pq, sm_tsv]
        if not args.overwrite and all(f.exists() for f in output_files):
            logger.info("All output files exist. Use --overwrite to regenerate. Exiting.")
            print("All output files exist. Use --overwrite to regenerate.")
            return

    fn_re = re.compile(args.include_filename_regex) if args.include_filename_regex else None
    path_re = re.compile(args.include_path_regex) if args.include_path_regex else None

    known_dat_paths = load_dat_manifest(DAT_MANIFEST_TSV)
    logger.info(f"Loaded {len(known_dat_paths)} known dat paths from dat_manifest.tsv")

    bad_subzips = load_bad_subzips(SUBZIPS_BAD_DIR)
    logger.info(f"Found {len(bad_subzips)} bad subzips")

    logger.info(f"Scanning {DAT_BY_SUBZIP} ...")
    all_files = collect_all_files(DAT_BY_SUBZIP)
    logger.info(f"Found {len(all_files)} total files")

    ext_summary = {}
    for f in all_files:
        ext_summary[f["ext"]] = ext_summary.get(f["ext"], 0) + 1
    logger.info(f"Extension breakdown: {ext_summary}")

    file_manifest = build_file_manifest(
        all_files, known_dat_paths, bad_subzips, logger,
        sample_n=args.sample_n_files,
        limit_files=args.limit_files,
        filename_regex=fn_re,
        path_regex=path_re,
    )
    logger.info(f"file_manifest: {len(file_manifest)} rows")

    subzip_manifest = build_subzip_manifest(file_manifest, bad_subzips, logger)
    logger.info(f"subzip_manifest: {len(subzip_manifest)} rows")

    atomic_write_df(file_manifest, fm_pq, fm_tsv, logger)
    atomic_write_df(subzip_manifest, sm_pq, sm_tsv, logger)

    write_nonstandard_dat_files(file_manifest, ns_tsv, logger)
    write_audit_report(file_manifest, subzip_manifest, audit_md, logger, is_sample=is_sample, non_ok_statuses=NON_OK_STATUSES)

    logger.info("Done.")
    logger.info("=" * 60)

    dat_rows = file_manifest[file_manifest["ext"] == ".dat"]
    n_ok_3col = int((dat_rows["status"] == "ok_xyz_3col").sum())
    n_ok_6col = int((dat_rows["status"] == "ok_xyz_6col_time_sonar_lonlatdepth").sum())
    n_used = int(dat_rows["used_for_points"].sum())
    print(f"\n{'='*55}")
    print(f"  Mode: {'SAMPLE' if is_sample else 'FULL'}")
    print(f"  file_manifest: {len(file_manifest)} files ({len(dat_rows)} .dat)")
    print(f"  subzip_manifest: {len(subzip_manifest)} subzips")
    print(f"  ok_xyz_3col: {n_ok_3col}  |  ok_xyz_6col: {n_ok_6col}")
    print(f"  used_for_points: {n_used}")
    print(f"  Output: {fm_pq.parent}/")
    print(f"{'='*55}\n")


if __name__ == "__main__":
    main()
