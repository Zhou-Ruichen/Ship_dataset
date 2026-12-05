"""Command-line entry point for streaming swath products."""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import pandas as pd
import pyarrow as pa

from _common.file_io import atomic_write_parquet

from . import census, coverage, exclusions, file_rules, pipeline, points, qc, sources, survey_groups
from .decode import ENVIRONMENT_RELATIVE
from .quality import QualityOptions, mbclean_options


def parser() -> argparse.ArgumentParser:
    main = argparse.ArgumentParser(prog="python -m ncei.swath", description=__doc__)
    commands = main.add_subparsers(dest="command", required=True)
    for name in ("census", "run", "points"):
        command = commands.add_parser(name)
        command.add_argument("--raw-root", type=Path, action="append", help="Repeat for multiple platform trees.")
        command.add_argument("--archive", nargs=3, action="append", metavar=("NAME", "LEDGER", "ROOT"),
                             help="Repeat for ncei, mgds or pangaea inputs. Without --archive, use the NCEI defaults.")
        for table in file_rules.TABLES:
            if table != "beam_edits" or name == "run":
                command.add_argument("--" + table.replace("_", "-"), type=Path)
        command.add_argument("--output-root", type=Path)
        command.add_argument("--data-root", type=Path, default=sources.ROOT, help="Existing data checkout for MB-System and historical tables.")
        command.add_argument("--ledger", type=Path)
        if name == "points":
            command.add_argument("--cruise", required=True)
            command.add_argument("--files", nargs="+", default=[], help="Source names, paths, or historical filekeys.")
            command.add_argument("--bbox", nargs=4, type=float, metavar=("WEST", "SOUTH", "EAST", "NORTH"))
        else:
            group = command.add_mutually_exclusive_group()
            group.add_argument("--cruises", nargs="+", help="Default: all cruises in the selected archives.")
        if name == "run":
            command.add_argument("--processing-config", type=Path,
                                 help="JSON profile for file rules, standard beam edits, ping exclusions and navigation.")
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
            command.add_argument("--navigation-window-seconds", type=float, default=0,
                                 help="Half-window for spherical navigation continuity; 0 preserves r3 selection.")
            command.add_argument("--navigation-position-tolerance-km", type=float, default=100,
                                 help="Position tolerance in addition to travel during the navigation half-window.")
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
    survey_groups.add_arguments(commands.add_parser("survey-groups", help="Group and select surveys across swath archives."))
    return main


def main(argv: list[str] | None = None) -> int:
    ap = parser()
    args = ap.parse_args(argv)
    pa.set_cpu_count(1)
    pa.set_io_thread_count(1)
    if args.command == "qc":
        return qc.run(args)
    if args.command == "survey-groups":
        return survey_groups.run(args)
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
    if args.command == "run":
        if args.processing_config is not None:
            profile = file_rules.load_profile(args.processing_config.resolve())
            for name, value in profile.items():
                # Individual command-line options take precedence over profile values.
                flag = "--" + name.replace("_", "-")
                if not any(item == flag or item.startswith(flag + "=") for item in
                           (argv if argv is not None else sys.argv[1:])):
                    if name != "exclude_pings" or not args.no_exclusions:
                        setattr(args, name, value)
        if not math.isfinite(args.max_navigation_speed_kmh) or args.max_navigation_speed_kmh < 0:
            ap.error("--max-navigation-speed-kmh requires a nonnegative finite value")
        if not math.isfinite(args.version_interval_margin_seconds) or not 0 <= args.version_interval_margin_seconds <= 86_400:
            ap.error("--version-interval-margin-seconds requires a value from 0 to 86400")
        for name in ("navigation_window_seconds", "navigation_position_tolerance_km"):
            if not math.isfinite(getattr(args, name)) or getattr(args, name) < 0:
                ap.error("--" + name.replace("_", "-") + " requires a nonnegative finite value")
        try:
            mbclean_options(tuple(args.mbclean_arg))
        except ValueError as error:
            ap.error(str(error))
        options = QualityOptions(
            select_versions=not args.no_version_selection, archive_esf=not args.no_archive_esf,
            max_navigation_speed_kmh=args.max_navigation_speed_kmh, mbclean_args=tuple(args.mbclean_arg),
            file_cells=not args.no_file_cells,
            version_interval_margin_seconds=args.version_interval_margin_seconds,
            navigation_window_seconds=args.navigation_window_seconds,
            navigation_position_tolerance_km=args.navigation_position_tolerance_km,
        )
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
    archive_sources = {}
    for name, ledger_path, raw_root in args.archive or []:
        if name not in sources.READERS:
            ap.error(f"unknown archive: {name}")
        path = Path(ledger_path).resolve()
        if name not in archive_sources:
            archive_sources[name] = (path, [])
        if archive_sources[name][0] != path or (archive_sources[name][1] and name != "ncei"):
            ap.error("use one ledger per archive and one root for MGDS and PANGAEA")
        archive_sources[name][1].append(Path(raw_root).resolve())
    if not archive_sources or args.raw_root or args.ledger:
        if "ncei" in archive_sources:
            ap.error("use --archive ncei or --raw-root/--ledger for NCEI")
        ledger = (args.ledger or data_root / "ncei/manifests/round2_download_log.parquet").resolve()
        roots = args.raw_root or [data_root / "ncei/raw_round2/platforms_tree", sources.RAW_ROOTS[1]]
        archive_sources["ncei"] = (ledger, [root.resolve() for root in roots])
    requested_set = set(requested or [])
    if any(Path(c).name != c or c in {".", ".."} for c in requested_set):
        ap.error("invalid cruise ID")
    historical = data_root / "ncei/derived/mb_round2"
    completed = set()
    marker_dir = output / "_completed"
    if args.command == "run" and args.resume and not rerun and marker_dir.is_dir():
        completed = {path.name for path in marker_dir.iterdir() if path.is_file()}
    inputs = {}
    for name, (ledger_path, raw_roots) in archive_sources.items():
        if requested_set and not any(sources.archive_of(cruise) == name for cruise in requested_set):
            continue
        inputs.update(sources.READERS[name](ledger_path, raw_roots, requested_set, historical, completed))
    targets = sorted(inputs) if not requested else list(dict.fromkeys(requested))
    if not targets or not set(targets) <= inputs.keys():
        ap.error(f"cruises require successful download records and a configured archive: {sorted(set(targets) - inputs.keys())}")
    tables, rule_inputs = file_rules.load({table: path.resolve() for table in file_rules.TABLES
                                          if (path := getattr(args, table, None)) is not None})
    inputs = {cruise: file_rules.apply(cruise_inputs, tables) for cruise, cruise_inputs in inputs.items()}
    if args.command == "points" and args.bbox:
        west, south, east, north = args.bbox
        if not (-180 <= west <= east <= 180 and -90 <= south <= north <= 90):
            ap.error("--bbox requires -180 <= WEST <= EAST <= 180 and -90 <= SOUTH <= NORTH <= 90")
    if args.command == "census":
        rows = [row for cruise in targets for row in census.census_rows(cruise, inputs[cruise])]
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
        path = output / "points_checked" / f"{args.cruise}.parquet"
        points.write_points(inputs[args.cruise], path, set(args.files), args.bbox, exclusions.load(exclusion_path), environment)
        print(path)
        return 0
    ledger, roots = archive_sources.get("ncei", (None, []))
    archive_parameters = {name: {"ledger": str(path), "roots": [str(root) for root in raw_roots]}
                          for name, (path, raw_roots) in archive_sources.items() if name != "ncei"}
    invalid_pings = pipeline.prepare_run(output, roots, args.resume, exclusion_path,
                                         not args.no_exclusions and exclusion_path is None, ledger, data_root,
                                         environment=environment, options=options, archive_inputs=archive_parameters,
                                         rule_inputs=rule_inputs)
    isolate_mblist_crashes = not args.no_isolate_mblist_crashes
    pipeline.record_invocation(output, targets, ledger, args.workers, args.resume, rerun=rerun,
                               isolate_mblist_crashes=isolate_mblist_crashes)
    return pipeline.run(output, targets, inputs, invalid_pings, args.workers, args.resume, data_root,
                        rerun=rerun, environment=environment, options=options,
                        concurrent_cruises=args.concurrent_cruises, scratch_root=args.scratch_root,
                        isolate_mblist_crashes=isolate_mblist_crashes)
