"""Command-line entry point for streaming swath products."""

from __future__ import annotations

import argparse
import math
from pathlib import Path

import pandas as pd
import pyarrow as pa

from _common.file_io import atomic_write_parquet

from . import census, coverage, exclusions, pipeline, points, qc, sources
from .decode import ENVIRONMENT_RELATIVE
from .quality import QualityOptions, mbclean_options


def parser() -> argparse.ArgumentParser:
    main = argparse.ArgumentParser(prog="python -m ncei.swath", description=__doc__)
    commands = main.add_subparsers(dest="command", required=True)
    for name in ("census", "run", "points"):
        command = commands.add_parser(name)
        command.add_argument("--raw-root", type=Path, action="append", help="Repeat for multiple platform trees.")
        command.add_argument("--pangaea-root", type=Path, help="Read successful PANGAEA binary files from --ledger under this DOI-directory root.")
        command.add_argument("--output-root", type=Path)
        command.add_argument("--data-root", type=Path, default=sources.ROOT, help="Existing data checkout for MB-System and historical tables.")
        command.add_argument("--ledger", type=Path)
        if name == "points":
            command.add_argument("--cruise", required=True)
            command.add_argument("--files", nargs="+", default=[], help="Source names, paths, or historical filekeys.")
            command.add_argument("--bbox", nargs=4, type=float, metavar=("WEST", "SOUTH", "EAST", "NORTH"))
        else:
            group = command.add_mutually_exclusive_group()
            group.add_argument("--cruises", nargs="+", help="Default: all downloaded platform-tree cruises.")
        if name == "run":
            group.add_argument("--rerun-cruises", nargs="+", metavar="ID_OR_FILE",
                               help="Replace only these cruises in an existing run. Accept IDs or one list file.")
            command.add_argument("--resume", action="store_true")
            command.add_argument("--workers", type=int, default=1)
            command.add_argument("--concurrent-cruises", type=int, default=1,
                                 help="Cruises processed at once, each with --workers decoders (default: 1).")
            command.add_argument("--scratch-root", type=Path,
                                 help="Directory for transient decompressed sources and listings, e.g. /dev/shm/swath "
                                      "(default: the output _tmp directory).")
            command.add_argument("--no-version-selection", action="store_true")
            command.add_argument("--no-isolate-mblist-crashes", action="store_true",
                                 help="Treat mblist crashes as cruise failures even if other files contribute cells.")
            command.add_argument("--version-interval-margin-seconds", type=float, default=1,
                                 help="Pad same-line version intervals at each endpoint (default: 1 s).")
            command.add_argument("--no-archive-esf", action="store_true")
            command.add_argument("--max-navigation-speed-kmh", type=float, default=100,
                                 help="Reject ending ping above this adjacent-fix speed; 0 disables rejection.")
            command.add_argument("--mbclean-arg", action="append", default=[],
                                 help="Pass a cleaning option with its value, e.g. --mbclean-arg=-B0/200. Repeat to enable mbclean.")
            command.add_argument("--no-file-cells", action="store_true")
        if name in {"run", "points"}:
            command.add_argument("--mbsystem-environment", type=Path,
                                 help="Environment root containing bin/gzip and build/mbsystem/src/utilities.")
            group = command.add_mutually_exclusive_group()
            group.add_argument("--exclude-pings", type=Path)
            group.add_argument("--no-exclusions", action="store_true", help="Omit the 19 reviewed pings for numerical comparison.")
    command = commands.add_parser("coverage")
    command.add_argument("--output-root", type=Path)
    command.add_argument("--data-root", type=Path, default=sources.ROOT)
    command.add_argument("--strict-path", type=Path)
    command.add_argument("--regions-yaml", type=Path, default=coverage.REGIONS_YAML)
    qc.add_arguments(commands.add_parser("qc", help="Cross-cruise quality control of gridded swath depths."))
    return main


def main(argv: list[str] | None = None) -> int:
    ap = parser()
    args = ap.parse_args(argv)
    pa.set_cpu_count(1)
    pa.set_io_thread_count(1)
    if args.command == "qc":
        return qc.run(args)
    data_root = args.data_root.resolve()
    legacy = (data_root / sources.OUTPUT.relative_to(sources.ROOT)).resolve()
    output = (args.output_root or legacy).resolve()
    read_only = output.is_relative_to(legacy) or output.is_relative_to(sources.OUTPUT.resolve())
    if args.command == "coverage":
        return coverage.coverage_stats(output, args.strict_path or data_root /
                                       "ncei/derived/validation_cells_1min/strict_primary_multibeam_cells.parquet",
                                       args.regions_yaml, write=not read_only)
    if args.output_root is None or read_only:
        ap.error(f"{args.command} requires --output-root outside the 20261112 product")
    if args.command == "run" and args.workers < 1:
        ap.error("--workers must be positive")
    if args.command == "run" and args.concurrent_cruises < 1:
        ap.error("--concurrent-cruises must be positive")
    if args.pangaea_root and args.ledger is None:
        ap.error("--pangaea-root requires --ledger")
    if args.command == "run":
        if not math.isfinite(args.max_navigation_speed_kmh) or args.max_navigation_speed_kmh < 0:
            ap.error("--max-navigation-speed-kmh requires a nonnegative finite value")
        if not math.isfinite(args.version_interval_margin_seconds) or not 0 <= args.version_interval_margin_seconds <= 86_400:
            ap.error("--version-interval-margin-seconds requires a value from 0 to 86400")
        try:
            mbclean_options(tuple(args.mbclean_arg))
        except ValueError as error:
            ap.error(str(error))
        options = QualityOptions(
            select_versions=not args.no_version_selection, archive_esf=not args.no_archive_esf,
            max_navigation_speed_kmh=args.max_navigation_speed_kmh, mbclean_args=tuple(args.mbclean_arg),
            file_cells=not args.no_file_cells,
            version_interval_margin_seconds=args.version_interval_margin_seconds,
        )
    roots = [root.resolve() for root in args.raw_root or [data_root / "ncei/raw_round2/platforms_tree", sources.RAW_ROOTS[1]]]
    ledger = (args.ledger or data_root / "ncei/manifests/round2_download_log.parquet").resolve()
    downloaded = sources.downloaded_cruises(ledger)
    pangaea_root = args.pangaea_root.resolve() if args.pangaea_root else None
    pangaea = sources.pangaea_sources(ledger, pangaea_root) if pangaea_root else {}
    requested = [args.cruise] if args.command == "points" else args.cruises
    rerun = args.command == "run" and args.rerun_cruises is not None
    if rerun:
        values = args.rerun_cruises
        listing = Path(values[0])
        content = listing.read_text(encoding="utf-8") if len(values) == 1 and listing.is_file() else " ".join(values)
        requested = content.replace(",", " ").split()
        if not requested:
            ap.error("--rerun-cruises requires a nonempty cruise list")
        if not (output / "run_parameters.json").is_file():
            ap.error("--rerun-cruises requires an existing run in --output-root")
        args.resume = True
    available = downloaded | pangaea.keys()
    targets = sorted(available) if not requested else list(dict.fromkeys(requested))
    if not targets or not set(targets) <= available or any(Path(c).name != c or c in {".", ".."} for c in targets):
        ap.error("cruises must have status=ok in the download ledger and an input root for their source")
    if args.command == "points" and args.bbox:
        west, south, east, north = args.bbox
        if not (-180 <= west <= east <= 180 and -90 <= south <= north <= 90):
            ap.error("--bbox requires -180 <= WEST <= EAST <= 180 and -90 <= SOUTH <= NORTH <= 90")
    if not requested and "RR0913" in targets:
        targets.remove("RR0913")
        targets.insert(0, "RR0913")
    platform_targets = set(targets) - pangaea.keys()
    directories = sources.cruise_directories(roots, platform_targets, downloaded) if platform_targets else {}
    if args.command == "census":
        rows = []
        for cruise in targets:
            inputs = (pangaea[cruise] if cruise in pangaea else
                      sources.discover(cruise, directories[cruise], data_root / "ncei/derived/mb_round2"))
            rows.extend(census.census_rows(cruise, inputs))
        frame = pd.DataFrame(rows)
        atomic_write_parquet(frame, output / "census.parquet")
        print(frame.groupby(["mb_format", "supported"], dropna=False)[["n_files", "raw_bytes"]].sum().to_string())
        return 0
    exclusion_path = args.exclude_pings.resolve() if args.exclude_pings else None
    environment = (args.mbsystem_environment or data_root / ENVIRONMENT_RELATIVE).resolve()
    if args.command == "points":
        if exclusion_path is None and not args.no_exclusions:
            exclusion_path = output / exclusions.EXCLUSION_TABLE
            if not exclusion_path.exists():
                exclusions.write_default(exclusion_path, data_root / "ncei/derived/processing_revision_20261025/swath")
        inputs = (pangaea[args.cruise] if args.cruise in pangaea else
                  sources.discover(args.cruise, directories[args.cruise], data_root / "ncei/derived/mb_round2"))
        path = output / "points_checked" / f"{args.cruise}.parquet"
        points.write_points(inputs, path, set(args.files), args.bbox, exclusions.load(exclusion_path), environment)
        print(path)
        return 0
    invalid_pings = pipeline.prepare_run(output, roots, args.resume, exclusion_path,
                                         not args.no_exclusions and exclusion_path is None, ledger, data_root,
                                         environment=environment, options=options, pangaea_root=pangaea_root)
    isolate_mblist_crashes = not args.no_isolate_mblist_crashes
    pipeline.record_invocation(output, targets, ledger, args.workers, args.resume, rerun=rerun,
                               isolate_mblist_crashes=isolate_mblist_crashes)
    return pipeline.run(output, targets, directories, invalid_pings, args.workers, args.resume, data_root,
                        rerun=rerun, ledger=ledger, environment=environment, options=options,
                        concurrent_cruises=args.concurrent_cruises, scratch_root=args.scratch_root,
                        isolate_mblist_crashes=isolate_mblist_crashes, pangaea=pangaea)
