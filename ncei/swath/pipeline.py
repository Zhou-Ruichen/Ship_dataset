"""Run one cruise at a time and save completed cruise checkpoints."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import time
import traceback
import multiprocessing
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, ThreadPoolExecutor, wait
from contextlib import nullcontext
from dataclasses import asdict
from datetime import datetime, timezone
from functools import partial
from pathlib import Path

import numpy as np
import pandas as pd

from _common.file_io import atomic_write_parquet, atomic_write_text
from ncei.trackline.file_cells import AGGREGATION_VERSION

from . import exclusions, file_rules
from .aggregation import aggregate_cruise, aggregate_file
from .decode import ENVIRONMENT_RELATIVE, GzipCorruptionError, MblistCrashError, decode, partial_xtf_listing
from .quality import (SPEED_FIELDS, QualityOptions, apply_edits, archive_esf, clean_source,
                      navigation_continuity, navigation_speed, read_esf)
from .selection import BOUNDS, COUNTS, DEPTH_COUNTS, SELECTION_RULE, STAGE_COUNTS, depth_counts, depth_sign, grid_candidates
from .source_summary import source_summary
from .format_times import format_time_summary, ping_intervals
from .sources import ROOT, Source
from .sources import OUTPUT as LEGACY_OUTPUT
from .versions import ROLES, Scan, Version, scan_groups, scan_version, select_versions

FREE_BYTES_MIN = 300_000_000_000


# Worker pools start from a clean server process so that cruises can run in parallel threads.
POOL_CONTEXT = multiprocessing.get_context("forkserver")


def write_json(path: Path, value: dict) -> None:
    atomic_write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", path)


def scan_file(job: tuple[Source, bool], *, temp: Path, environment: Path) -> tuple[str, Scan | str | MblistCrashError]:
    """Read ping times for version selection; `temp` holds only transient decode files."""
    source, compare = job
    try:
        result = scan_version(source, temp=temp, environment=environment, compare_flags=compare)
    except MblistCrashError as error:
        result = error
    except (ValueError, OSError, RuntimeError) as error:
        result = "".join(traceback.format_exception(error))
    return source.filekey, result


def process_file(job: tuple[Source, str | None, np.ndarray, Scan | str | MblistCrashError | None], *,
                 temp: Path, invalid_pings: dict, environment: Path,
                 options: QualityOptions = QualityOptions(), scratch: Path | None = None,
                 isolate_mblist_crashes: bool = True,
                 ) -> dict:
    """Decode and select one source; transient decode files go to `scratch`, shards to `temp`."""
    scratch = scratch or temp
    started = time.monotonic()
    source, role, replaced_idx, scan = job
    key = source.filekey
    row = {
        "cruise": source.cruise, "filekey": source.filekey, "file_ordinal": source.file_ordinal,
        "archive": source.archive, "ship": source.ship, "sonar": source.sonar,
        "sha256": source.sha256, "license": source.license, "source_url": source.source_url,
        "disposition_reason": source.disposition_reason, "format_override_reason": source.format_override_reason,
        "relpath": str(source.relpath), "source_path": str(source.path), "mb_format": source.mb_format,
        "format_note": source.format_note, "raw_bytes": source.bytes,
        "format_correction": source.format_note if source.format_note.startswith("SeaBeam SB2100RW record label") else None,
        "status": source.disposition or "unsupported", "error_detail": source.disposition_reason or "",
        "mblist_returncode": None,
        "ping_time_start_us": None, "ping_time_end_us": None,
        "n_source_pings": 0, "n_invalid_navigation_pings": 0,
        "version_role": role, "n_version_replaced_pings": 0, "n_version_adopted_pings": 0, "n_duplicate_pings": 0,
        "archive_esf_path": None, "mbclean_applied": False,
        "reviewed_esf_path": None, "n_navigation_continuity_rejected_pings": 0,
        "n_navigation_speed_rejected_pings": 0, "n_navigation_speed_pairs": 0, "n_invalid_navigation_pings_after_speed": 0,
        "n_cells": 0, "file_cells_path": None,
        "n_xtf_bathymetry_packets": None, "n_xtf_listed_navigation_pings": None,
        "n_xtf_invalid_time_pings": None,
        "n_partial_decoding_rejected_selected_beams": 0,
        **dict.fromkeys((*SPEED_FIELDS, "navigation_speed_max_kmh")),
        **(scan.metadata if isinstance(scan, Scan) else {}),
    }
    counts = {**dict.fromkeys(COUNTS, 0), **dict.fromkeys(BOUNDS),
              **{sign: dict.fromkeys(STAGE_COUNTS, 0) for sign in ("positive", "negative")}}
    if source.disposition == "download_mismatch":
        row.update(observed_bytes=source.bytes, observed_sha256=source.sha256,
                   expected_bytes=source.expected_bytes, expected_sha256=source.expected_sha256)
    if source.supported:
        try:
            if isinstance(scan, MblistCrashError):
                raise scan
            beams = decode(source, scratch, environment, retain_navigation=True)
            navigation = beams.attrs.pop("navigation")
            row.update(beams.attrs)
            row["ping_intervals_us"] = ping_intervals(navigation.epoch_us.to_numpy())
            partial_xtf = partial_xtf_listing(row)
            if isinstance(scan, str):
                raise ValueError(f"version scan failed:\n{scan}")
            if scan is not None and not np.array_equal(navigation.epoch_us.to_numpy(), scan.times[
                navigation.ping_navigation_record_index.to_numpy()
            ]):
                raise ValueError("navigation differs between version scan and sounding decode")
            replaced_ping = navigation.ping_navigation_record_index.isin(replaced_idx).to_numpy()
            replaced = beams.ping_navigation_record_index.isin(replaced_idx).to_numpy()
            row["n_version_replaced_pings"] = int(replaced_ping.sum())
            if not partial_xtf:
                row["n_version_adopted_pings"] = len(navigation) - row["n_version_replaced_pings"]
            speed_rejected, speed_stats = navigation_speed(navigation, options.max_navigation_speed_kmh)
            row.update(speed_stats)
            continuity = navigation_continuity(navigation, options.max_navigation_speed_kmh,
                                               options.navigation_window_seconds,
                                               options.navigation_position_tolerance_km)
            row["n_navigation_continuity_rejected_pings"] = int(continuity.sum())
            speed_rejected |= continuity
            row["n_invalid_navigation_pings_after_speed"] = row["n_invalid_navigation_pings"] + int(speed_rejected.sum())
            rejected = beams.ping_navigation_record_index.isin(
                navigation.ping_navigation_record_index.to_numpy()[speed_rejected]).to_numpy()
            archive_good = clean_good = None
            if row["n_version_adopted_pings"]:
                good = beams.native_quality_state.eq("good").to_numpy()
                archived = (archive_esf(source) if options.archive_esf and
                            role not in {"edited", "processed_gsf", "processed_evidence"} else None)
                if archived:
                    archive_good = apply_edits(beams, navigation, good, read_esf(archived))
                    row["archive_esf_path"] = str(archived)
                if options.mbclean_args and role == "raw":
                    cleaned = clean_source(source, scratch, environment, options.mbclean_args, archived)
                    clean_good = apply_edits(beams, navigation, good, cleaned)
                    row["mbclean_applied"] = True
                if source.reviewed_esf is not None:
                    reviewed = read_esf(source.reviewed_esf)
                    archive_good = apply_edits(beams, navigation,
                                               good if archive_good is None else archive_good, reviewed)
                    if clean_good is not None:
                        clean_good = apply_edits(beams, navigation, clean_good, reviewed)
                    row["reviewed_esf_path"] = str(source.reviewed_esf)
            triples, counts = grid_candidates(beams, invalid_pings.get(key, set()), replaced=replaced,
                                              archive_good=archive_good, clean_good=clean_good,
                                              speed_rejected=rejected, include_ping_time=options.file_cells and not partial_xtf)
            if not partial_xtf:
                row["sign_depth_counts"] = depth_counts(beams.depth_raw.to_numpy()[~replaced])
        except GzipCorruptionError as error:
            row.update(status="source_gzip_corrupt" if source.expected_sha256 else "download_mismatch",
                       observed_bytes=source.bytes, observed_sha256=source.sha256,
                       expected_bytes=source.expected_bytes, expected_sha256=source.expected_sha256,
                       error_detail="".join(traceback.format_exception(error)))
        except MblistCrashError as error:
            isolated = isolate_mblist_crashes and source.supported
            row.update(status="mblist_crash" if isolated else "failed", mblist_returncode=error.returncode,
                       error_detail="".join(traceback.format_exception(error)))
        except (ValueError, OSError, RuntimeError) as error:
            row.update(status="failed", error_detail="".join(traceback.format_exception(error)))
        else:
            if partial_xtf:
                row["status"] = "decoded_partial"
                row["error_detail"] = (
                    f"mblist listed {row['n_xtf_listed_navigation_pings']} of "
                    f"{row['n_xtf_bathymetry_packets']} XTF bathymetry packets; "
                    f"{row['n_xtf_invalid_time_pings']} listings have negative source times"
                )
            else:
                row["status"] = "ok"
                if len(triples):
                    triples.to_parquet(temp / f"{key}.parquet", index=False, compression="zstd")
    return {**row, **counts, "runtime_seconds": time.monotonic() - started}


def process_cruise(cruise: str, sources: list[Source], output: Path,
                   invalid_pings: dict, workers: int, data_root: Path = ROOT, *,
                   environment: Path | None = None, options: QualityOptions = QualityOptions(),
                   scratch_root: Path | None = None, isolate_mblist_crashes: bool = True) -> tuple[list[dict], dict]:
    started = time.monotonic()
    temp = output / "_tmp" / cruise
    if temp.exists():
        shutil.rmtree(temp)
    temp.mkdir(parents=True)
    scratch = scratch_root / cruise if scratch_root else temp
    if scratch_root:
        shutil.rmtree(scratch, ignore_errors=True)
        scratch.mkdir(parents=True)
    cells = output / "cells_1min" / f"{cruise}.parquet"
    cells.unlink(missing_ok=True)
    file_cells = output / "file_cells_1min" / cruise
    if file_cells.exists():
        shutil.rmtree(file_cells)
    environment = environment or data_root / ENVIRONMENT_RELATIVE
    versions, groups = scan_groups(sources)
    if not options.select_versions:
        groups = []
    jobs = [(source, source.filekey in compare) for members, compare in groups for source in members]
    scan = partial(scan_file, temp=scratch, environment=environment)

    def pool_context():
        return (ProcessPoolExecutor(max_workers=workers, mp_context=POOL_CONTEXT)
                if workers > 1 else nullcontext())

    with pool_context() as pool:
        dispatch = pool.map if pool is not None else map
        results = dict(dispatch(scan, jobs))
        scans = {key: value for key, value in results.items() if isinstance(value, Scan)}
        original_versions = versions.copy()
        process = partial(process_file, temp=temp, invalid_pings=invalid_pings, environment=environment,
                          options=options, scratch=scratch, isolate_mblist_crashes=isolate_mblist_crashes)
        empty = np.empty(0, dtype=np.int64)
        rows_by_key = {}
        pending = sources
        while pending:
            for source in pending:
                key = source.filekey
                if key in scans:
                    versions[key] = original_versions[key]
                    for field in ("version_evidence", "version_pairs"):
                        scans[key].metadata.pop(field, None)
            replaced = select_versions(groups, versions, scans,
                                        interval_margin_us=round(options.version_interval_margin_seconds * 1e6))
            file_jobs = (
                (source, versions[source.filekey].role if source.supported else None,
                 replaced.get(source.filekey, empty), results.get(source.filekey))
                for source in pending
            )
            newly_crashed = set()
            for row in dispatch(process, file_jobs):
                key = row["filekey"]
                rows_by_key[key] = row
                if row["status"] == "mblist_crash" and key in scans:
                    del scans[key]
                    newly_crashed.add(key)
            groups = [(members, compare) for members, compare in groups
                      if any(source.filekey in newly_crashed for source in members)]
            pending = [source for members, _ in groups for source in members
                       if rows_by_key[source.filekey]["status"] == "ok"]
            for source in pending:
                (temp / f"{source.filekey}.parquet").unlink(missing_ok=True)
        rows = [rows_by_key[source.filekey] for source in sources]
    sign_counts = [row.pop("sign_depth_counts", {}) for row in rows]
    sign_name, sign = depth_sign({name: sum(row.get(name, 0) for row in sign_counts) for name in DEPTH_COUNTS})
    for row in rows:
        chosen = row.pop("positive" if sign == 1 else "negative")
        row.pop("negative" if sign == 1 else "positive")
        if row["status"] == "decoded_partial":
            row["n_partial_decoding_rejected_selected_beams"] = chosen["n_selected"]
            chosen["n_selected"] = 0
        row.update(chosen)
    usable_totals = [row for row in rows if row["status"] != "decoded_partial"]
    counts = {name: sum(row[name] for row in usable_totals) for name in COUNTS}
    bounds = {}
    for name in BOUNDS:
        values = [row[name] for row in usable_totals if row[name] is not None]
        bounds[name] = (min if "_min" in name else max)(values) if values else None
    ok = [row for row in rows if row["status"] == "ok"]
    n_partial = len(rows) - len(usable_totals)
    blocking_failures = sum(row["status"] in {"failed", "download_mismatch"} for row in rows)
    n_mblist_crashes = sum(row["status"] == "mblist_crash" for row in rows)
    failed = blocking_failures > 0 or (n_mblist_crashes > 0 and not counts["n_selected"])
    unsupported = sum(row["status"] == "unsupported" for row in rows)
    formats = sorted({row["mb_format"] for row in ok if row["n_version_adopted_pings"]})
    directories = sorted({source.directory for source in sources})
    archive = sources[0].archive if sources else "ncei"
    format_summary = format_time_summary(rows)
    summary = {
        **format_summary,
        **source_summary(cruise, formats, directories, counts, bounds, sign_name, data_root, archive=archive),
        **counts, "cruise": cruise, "archive": archive, "sign_flip": sign, "mb_formats": formats,
        "mbsystem_version": environment.name,
        "mbsystem_environment": str(environment),
        "n_files": len(rows), "n_unsupported_files": unsupported,
        "n_excluded_files": sum(row["status"].startswith("excluded") for row in rows),
        "n_failed_files": blocking_failures + n_mblist_crashes, "n_mblist_crash": n_mblist_crashes,
        "n_partial_files": n_partial,
        "n_source_gzip_corrupt": sum(row["status"] == "source_gzip_corrupt" for row in rows),
        "n_download_mismatch": sum(row["status"] == "download_mismatch" for row in rows),
        "n_missing_sources": sum(source.bytes == 0 and not source.path.is_file() for source in sources), "raw_bytes": sum(row["raw_bytes"] for row in rows),
        "n_cells": 0, "cells_path": None,
        "status": "failed" if failed else "completed" if ok else "decoded_partial" if n_partial else "no_usable_files",
        "n_source_pings": sum(row["n_source_pings"] for row in usable_totals),
        "n_duplicate_pings": sum(row["n_duplicate_pings"] for row in usable_totals),
        "n_version_replaced_pings": sum(row["n_version_replaced_pings"] for row in usable_totals),
        "n_navigation_speed_rejected_pings": sum(row["n_navigation_speed_rejected_pings"] for row in usable_totals),
        **{f"n_adopted_pings_{role}": sum(row["n_version_adopted_pings"] for row in ok
                                       if row["version_role"] == role) for role in ROLES},
    }
    if ok and summary["status"] == "completed":
        shards = [temp / f"{row['filekey']}.parquet" for row in ok if row["n_selected"]]
        staged_cells = temp / cells.parent.name / cells.name
        staged_file_cells = temp / file_cells.parent.name
        with pool_context() as pool:
            dispatch = pool.map if pool is not None else map
            if options.file_cells:
                selected = [row for row in ok if row["n_selected"]]
                keys = [row["filekey"] for row in selected]
                n_file_cells = dispatch(aggregate_file, [temp / f"{key}.parquet" for key in keys],
                                        [staged_file_cells] * len(keys), [cruise] * len(keys), keys,
                                        [row["mb_format"] for row in selected], [sign] * len(keys),
                                        [bool(n_mblist_crashes)] * len(keys), [archive] * len(keys))
                for row, key, n in zip(selected, keys, n_file_cells):
                    row["n_cells"] = n
                    row["file_cells_path"] = str((file_cells / f"{key}.parquet").relative_to(output))
            result = aggregate_cruise(shards, temp, staged_cells, cruise, formats, sign, counts["n_selected"],
                                      dispatch=dispatch, has_mblist_crash=bool(n_mblist_crashes), archive=archive)
        if result["n_selected"] != counts["n_selected"]:
            raise ValueError(f"{cruise}: selected-file and aggregated beam counts disagree")
        cells.parent.mkdir(parents=True, exist_ok=True)
        staged_cells.replace(cells)
        if staged_file_cells.exists():
            file_cells.parent.mkdir(parents=True, exist_ok=True)
            staged_file_cells.replace(file_cells)
        summary.update(n_cells=result["n_cells"], cells_path=str(cells.relative_to(output)))
    if scratch_root:
        shutil.rmtree(scratch, ignore_errors=True)
    summary["runtime_seconds"] = time.monotonic() - started
    return rows, summary


def checkpoint(output: Path, rows: list[dict], summary: dict) -> None:
    cruise = summary["cruise"]
    write_json(output / "_checkpoints" / f"{cruise}.json", {"files": rows, "cruise": summary})
    if summary["status"] == "completed":
        atomic_write_text("completed\n", output / "_completed" / cruise)
    shutil.rmtree(output / "_tmp" / cruise)


def publish_manifests(output: Path, cruises: list[str] | None = None) -> None:
    directory = output / "_checkpoints"
    checkpoints = (sorted(directory.glob("*.json")) if cruises is None else
                   sorted(path for cruise in cruises if (path := directory / f"{cruise}.json").is_file()))
    if not checkpoints:
        return
    records = [json.loads(path.read_text()) for path in checkpoints]
    replaced = {record["cruise"]["cruise"] for record in records}
    for name, rows in (
        ("files", [row for record in records for row in record["files"]]),
        ("cruises", [record["cruise"] for record in records]),
    ):
        path = output / f"{name}.parquet"
        frame = pd.DataFrame(rows)
        if path.exists():
            previous = pd.read_parquet(path)
            frame = pd.concat([previous[~previous.cruise.isin(replaced)], frame], ignore_index=True)
        order = ["cruise", "file_ordinal"] if name == "files" and "file_ordinal" in frame else ["cruise"]
        if frame.empty and "cruise" not in frame:
            frame["cruise"] = pd.Series(dtype=str)
        if name == "files":
            for column in ("mb_format", "ping_time_start_us", "ping_time_end_us", "mblist_returncode"):
                if column in frame:
                    frame[column] = frame[column].astype("Int64")
        elif "n_mblist_crash" in frame:
            frame["n_mblist_crash"] = frame["n_mblist_crash"].astype("Int64")
        atomic_write_parquet(frame.sort_values(order), path)
        if name == "files":
            pending = frame[frame.status.eq("download_mismatch")] if "status" in frame else frame
            columns = ["cruise", "source_path", "source_url", "mb_format", "raw_bytes", "observed_bytes",
                       "observed_sha256", "expected_bytes", "expected_sha256", "error_detail"]
            atomic_write_parquet(pending.reindex(columns=columns), output / "download_mismatches.parquet")
    for path in checkpoints:
        path.unlink()


def prepare_run(output: Path, roots: list[Path], resume: bool,
                exclusion_path: Path | None, default_exclusions: bool, ledger: Path | None = None,
                data_root: Path = ROOT, *, environment: Path | None = None,
                options: QualityOptions = QualityOptions(), archive_inputs: dict | None = None,
                rule_inputs: dict | None = None) -> dict:
    if output.resolve().is_relative_to(LEGACY_OUTPUT.resolve()):
        raise ValueError("the 20261112 product is read-only")
    parameters_path = output / "run_parameters.json"
    if parameters_path.exists() and not resume:
        raise FileExistsError(f"use --resume for {output}")
    if not parameters_path.exists() and output.exists() and any(
        path.name != "census.parquet" for path in output.iterdir()
    ):
        raise FileExistsError(f"output contains files from a different run: {output}")
    if default_exclusions:
        exclusion_path = output / exclusions.EXCLUSION_TABLE
        if not exclusion_path.exists():
            exclusions.write_default(exclusion_path, data_root / "ncei/derived/processing_revision_20261025/swath")
    invalid_pings = exclusions.load(exclusion_path)
    quality_parameters = {**asdict(options), "mbclean_args": list(options.mbclean_args)}
    if not options.navigation_window_seconds:
        for key in ("navigation_window_seconds", "navigation_position_tolerance_km"):
            quality_parameters.pop(key)
    processing = {
        "raw_roots": [str(root) for root in roots],
        "data_root": str(data_root),
        "selection_policy": "basic_native_good_valid_ping_navigation_case_review" if exclusion_path
                            else "basic_native_good_valid_ping_navigation",
        "selection_rule": SELECTION_RULE if exclusion_path else SELECTION_RULE.split(" & ~")[0],
        "exclusion_sha256": hashlib.sha256(exclusion_path.read_bytes()).hexdigest() if exclusion_path else None,
        "aggregation_version": AGGREGATION_VERSION,
        "swath_quality": quality_parameters,
    }
    environment = environment or data_root / ENVIRONMENT_RELATIVE
    processing.update(mbsystem_version=environment.name, mbsystem_environment=str(environment))
    processing.update(archive_inputs=archive_inputs or {}, **(rule_inputs or {}))
    if parameters_path.exists():
        saved = json.loads(parameters_path.read_text())
        if saved.get("pangaea_root") or any(
            saved.get(key, {} if key == "archive_inputs" else None) != processing.get(key)
            for key in processing.keys() | set(file_rules.TABLES)
        ):
            raise ValueError("resume processing parameters differ from run_parameters.json")
    else:
        sensitivity = output / exclusions.SENSITIVITY_TABLE
        exclusions.write_sensitivity(sensitivity, data_root / "ncei/derived/mb_round2")
        write_json(parameters_path, {
            **processing, "ledger": str(ledger) if ledger else None,
            "exclusion_path": str(exclusion_path) if exclusion_path else None,
            "sensitivity_path": str(sensitivity),
            "sensitivity_sha256": hashlib.sha256(sensitivity.read_bytes()).hexdigest(),
            "code_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        })
    return invalid_pings


def record_invocation(output: Path, targets: list[str], ledger: Path | None, workers: int, resume: bool, *, rerun: bool,
                      isolate_mblist_crashes: bool) -> None:
    with (output / "run_invocations.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({
            "started_at_utc": datetime.now(timezone.utc).isoformat(),
            "cruises": targets, "ledger": str(ledger) if ledger else None, "workers": workers, "resume": resume,
            "rerun_cruises": targets if rerun else [],
            "isolate_mblist_crashes": isolate_mblist_crashes,
            "code_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        }) + "\n")


def run(output: Path, targets: list[str], inputs: dict[str, list[Source]], invalid_pings: dict,
        workers: int, resume: bool, data_root: Path = ROOT, *, rerun: bool = False,
        environment: Path | None = None, options: QualityOptions = QualityOptions(),
        concurrent_cruises: int = 1, scratch_root: Path | None = None, isolate_mblist_crashes: bool = True) -> int:
    """Process cruises in list order; up to `concurrent_cruises` run at once, each with its own pool."""
    failures = 0

    def one(cruise: str) -> dict:
        if rerun:
            (output / "_completed" / cruise).unlink(missing_ok=True)
            (output / "_checkpoints" / f"{cruise}.json").unlink(missing_ok=True)
        rows, summary = process_cruise(cruise, inputs[cruise], output, invalid_pings, workers, data_root,
                                       environment=environment, options=options, scratch_root=scratch_root,
                                       isolate_mblist_crashes=isolate_mblist_crashes)
        checkpoint(output, rows, summary)
        print(f"{cruise}: {summary['status']}; {summary['n_rows']:,} beams; "
              f"{summary['n_selected']:,} selected; {summary['n_cells']:,} cells; "
              f"{summary['runtime_seconds']:.2f} s", flush=True)
        return summary

    try:
        with ThreadPoolExecutor(max_workers=concurrent_cruises) as executor:
            running = set()
            for cruise in targets:
                marker = output / "_completed" / cruise
                if resume and not rerun and marker.is_file():
                    remaining = output / "_tmp" / cruise
                    if remaining.exists():
                        shutil.rmtree(remaining)
                    continue
                while len(running) >= concurrent_cruises:
                    done, running = wait(running, return_when=FIRST_COMPLETED)
                    failures += sum(future.result()["status"] == "failed" for future in done)
                if shutil.disk_usage(data_root).free < FREE_BYTES_MIN:
                    print(f"Stopped before {cruise}: data2 has less than 300 GB free", flush=True)
                    break
                running.add(executor.submit(one, cruise))
            for future in running:
                failures += future.result()["status"] == "failed"
    finally:
        publish_manifests(output, targets if rerun else None)
    return int(failures > 0)
