"""Resolve ping coverage between documented versions of the same sonar."""

from __future__ import annotations

import re
import struct
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from .decode import (listing_args, navigation_listing, partial_xtf_listing, prepare_input, run_listing,
                     xtf_listing_counts, xtf_navigation_units)
from .sources import MB_SUFFIX, RAW_SUFFIXES, Source

PING_TOLERANCE_US = 1_000
SONAR_DIRECTORY = re.compile(r"(.+)_(raw|processed)_(em\d+)((?:_[a-z0-9]+)*)")
SONAR_MODEL_DIRECTORY = re.compile(r"(?:em|reson|seabat|seabeam)[-_]?\d+[a-z0-9]*")
EX_EM304_LINE = re.compile(r"(\d{4}_\d{8}_\d{6})(?:_ex\d{4}_mb)?(?:_em304)?")
PROCESSED = re.compile(r"(?:^|[_.-])processed(?:$|[_.-])")
PROCESSED_SUFFIX = re.compile(r"(?<=\d)p+$|(?<=shipname)p+$|(?<=\.all)p+$|(?<=\.rec)p+$")
ROLE_PRIORITY = {"raw": 0, "processing_format": 1, "processed_gsf": 2, "edited": 3,
                 "conversion": -1, "processed_evidence": 2}
ROLES = tuple(ROLE_PRIORITY)


@dataclass(frozen=True)
class Version:
    group: tuple
    role: str
    priority: tuple[int, int, int]
    line: tuple = ()


def describe(source: Source, *, sibling_names: set[str] = frozenset()) -> Version:
    path = source.path.relative_to(source.directory)
    parents = tuple(piece.lower() for piece in path.parts[:-1])
    name = path.name.lower().removesuffix(".gz")
    mb_suffix = MB_SUFFIX.search(name)
    stem = name[:mb_suffix.start()] if mb_suffix else name
    suffixes = (*RAW_SUFFIXES, ".xtf")
    edit_count = 0
    while True:
        if stem.endswith(".ed"):
            stem = stem.removesuffix(".ed")
            edit_count += 1
        elif mb_suffix and (match := PROCESSED_SUFFIX.search(stem)):
            edit_count += len(match[0])
            stem = stem[:match.start()]
        elif mb_suffix and stem.endswith("p") and (
                stem[:-1] in sibling_names or stem[:-1] + mb_suffix[0] in sibling_names):
            stem = stem[:-1]
            edit_count += 1
        elif (suffix := Path(stem).suffix) in suffixes:
            stem = stem.removesuffix(suffix)
        else:
            break
    stem = stem.removesuffix("_raw").removeprefix("processed_").removesuffix("_processed")
    line = (*parents, stem)
    group = ("line", *line)
    model = None
    if parents and SONAR_MODEL_DIRECTORY.fullmatch(parents[-1]):
        group = ("sonar_directory", *parents)
        model = parents[-1]
    elif len(parents) >= 2 and (match := SONAR_DIRECTORY.fullmatch(parents[-1])):
        prefix, role, model, qualifiers = match.groups()
        if parents[-2] == ("level_00" if role == "raw" else "level_01"):
            qualifiers = re.sub(r"_(?:oer|oet|inkfish)$", "", qualifiers)
            group = ("sonar", *parents[:-2], prefix, model, qualifiers)
    if (model == "em304" and group[0] != "line" and source.mb_format in {121, 261}
            and re.fullmatch(r"EX\d{4}", source.cruise)
            and (match := EX_EM304_LINE.fullmatch(stem))):
        line = (*group, match[1])
    if edit_count:
        return Version(group, "edited", (ROLE_PRIORITY["edited"], edit_count, int(source.mb_format == 43)), line)
    if source.mb_format == 121 and ("level_01" in parents or any(PROCESSED.search(part) for part in (*parents, name))):
        return Version(group, "processed_gsf", (ROLE_PRIORITY["processed_gsf"], 0, 0), line)
    if source.mb_format in {57, 59}:
        return Version(group, "processing_format", (ROLE_PRIORITY["processing_format"], 0, 0), line)
    return Version(group, "raw", (ROLE_PRIORITY["raw"], 0, 0), line)


@dataclass
class Scan:
    times: np.ndarray
    flags: frozenset[int]
    metadata: dict
    complete: bool = True


def gsf_metadata(path: Path) -> dict:
    """Read GSF record headers and processing parameters, without decoding beams."""
    parameters = set()
    tide_cm = set()
    ignored_pings = 0
    with path.open("rb") as stream:
        while header := stream.read(8):
            size, identifier = struct.unpack(">II", header)
            end = stream.tell() + size + (4 if identifier & 0x80000000 else 0)
            if identifier & 0x80000000:
                stream.seek(4, 1)
            record = identifier & 0x003FFFFF
            if record == 2 and size >= 26:
                ping = stream.read(26)
                flags, _, tide = struct.unpack_from(">HHh", ping, 20)
                ignored_pings += bool(flags & 1)
                if tide != 9999:
                    tide_cm.add(tide)
            elif record == 4 and size >= 10:
                payload = stream.read(size)
                n_parameters, = struct.unpack_from(">H", payload, 8)
                offset = 10
                for _ in range(n_parameters):
                    length, = struct.unpack_from(">H", payload, offset)
                    offset += 2
                    value = payload[offset:offset + length].decode("ascii", errors="replace").strip("\0 ").upper()
                    parameters.add(value)
                    offset += length
            stream.seek(end)
    return {
        "gsf_processing_parameters": sorted(parameters),
        "gsf_tide_corrector_min_m": min(tide_cm) / 100 if tide_cm else None,
        "gsf_tide_corrector_max_m": max(tide_cm) / 100 if tide_cm else None,
        "gsf_ignored_ping_headers": ignored_pings,
    }


def scan_version(source: Source, *, temp: Path, environment: Path, compare_flags: bool) -> Scan:
    with TemporaryDirectory(dir=temp, prefix=f"{source.filekey}-nav-") as name:
        work = Path(name)
        path = prepare_input(source, work, environment)
        args = listing_args(path, source.mb_format, environment)
        degrees_xtf = source.mb_format == 84 and xtf_navigation_units(path) == 3
        navigation = navigation_listing(args, work, retain_negative_times=degrees_xtf)
        complete = not degrees_xtf or not partial_xtf_listing(xtf_listing_counts(path, navigation))
        flags = frozenset()
        if compare_flags:
            flag_file = work / "flags.tsv"
            run_listing([*args, "-MA", "-U3", "-OF", f"-X{flag_file}"])
            with flag_file.open() as stream:
                flags = frozenset(flag & 0x1D for flag in map(int, stream) if flag & 1 and flag & 0x1C)
        metadata = gsf_metadata(path) if source.mb_format == 121 and compare_flags else {}
        return Scan(navigation.epoch_us.to_numpy(), flags, metadata, complete)


def scan_groups(sources: list[Source]) -> tuple[dict[str, Version], list[tuple[list[Source], set[str]]]]:
    names = defaultdict(set)
    for source in sources:
        if source.supported:
            names[source.path.relative_to(source.directory).parent].add(source.path.name.lower().removesuffix(".gz"))
    versions = {source.filekey: describe(source, sibling_names=names[source.path.relative_to(source.directory).parent])
                for source in sources if source.supported}
    groups = defaultdict(list)
    for source in sources:
        if source.supported:
            groups[versions[source.filekey].group].append(source)
    scans = []
    for members in groups.values():
        priorities = {versions[source.filekey].priority for source in members}
        conversions = conversion_sources(members, versions)
        if len(priorities) > 1 or conversions:
            lines = {versions[filekey].line for filekey in conversions}
            compare = {member.filekey for member in members if versions[member.filekey].line in lines}
            scans.append((members, compare))
    return versions, scans


def conversion_sources(members: list[Source], versions: dict[str, Version]) -> set[str]:
    formats = defaultdict(set)
    for source in members:
        formats[versions[source.filekey].line].add(source.mb_format)
    return {source.filekey for source in members if versions[source.filekey].role == "raw" and (
        (source.mb_format == 121 and len(formats[versions[source.filekey].line]) > 1)
        or (source.mb_format == 43 and 41 in formats[versions[source.filekey].line]))}


def matching_ping_records(low: np.ndarray, high: np.ndarray) -> np.ndarray:
    """Choose one-to-one matches, preferring exact times before near matches."""
    if not len(low) or not len(high):
        return np.empty(0, dtype=np.int64)
    high = np.sort(high, kind="stable")
    left = np.searchsorted(high, low - PING_TOLERANCE_US)
    right = np.searchsorted(high, low + PING_TOLERANCE_US, side="right")
    edges = sorted((abs(int(low[index] - high[other])), int(index), other)
                   for index in np.flatnonzero(left != right) for other in range(left[index], right[index]))
    used = set()
    taken = set()
    for _, index, other in edges:
        if index not in taken and other not in used:
            used.add(other)
            taken.add(index)
    return np.array(sorted(taken), dtype=np.int64)


def nearest_ping_differences(low: np.ndarray, high: np.ndarray) -> np.ndarray:
    high = np.sort(high)
    insertion = np.searchsorted(high, low)
    before = high[np.maximum(insertion - 1, 0)] - low
    after = high[np.minimum(insertion, len(high) - 1)] - low
    return np.where(np.abs(before) <= np.abs(after), before, after)


def select_versions(groups: list[tuple[list[Source], set[str]]], versions: dict[str, Version],
                    scans: dict[str, Scan], *, interval_margin_us: int = 1_000_000) -> dict[str, np.ndarray]:
    replaced = {}
    for members, compare in groups:
        if compare:
            conversion = conversion_sources(members, versions)
            raw_flags = defaultdict(set)
            for source in members:
                key = source.filekey
                if key not in conversion and key in scans and versions[key].role == "raw":
                    raw_flags[versions[key].line].update(scans[key].flags)
            for source in members:
                key = source.filekey
                if key not in conversion or key not in scans:
                    continue
                info = scans[key].metadata
                parameters = set(info.get("gsf_processing_parameters", []))
                evidence = set()
                for value in ("TIDE_COMPENSATED=YES", "DEPTH_CALCULATION=CORRECTED", "RAY_TRACING=YES"):
                    if value in parameters:
                        evidence.add(value)
                if any(info.get(f"gsf_tide_corrector_{limit}_m") not in {None, 0} for limit in ("min", "max")):
                    evidence.add("nonzero_tide_corrector")
                if info.get("gsf_ignored_ping_headers"):
                    evidence.add("GSF_IGNORE_PING")
                if scans[key].flags - raw_flags[versions[key].line]:
                    evidence.add("manual_or_filter_beam_flags")
                info["version_evidence"] = sorted(evidence)
                role = "processed_evidence" if evidence else "conversion"
                versions[key] = Version(versions[key].group, role, (ROLE_PRIORITY[role], 0, 0), versions[key].line)
        ordered = sorted((source for source in members if source.filekey in scans),
                         key=lambda source: versions[source.filekey].priority, reverse=True)
        retained = []
        previous = defaultdict(list)
        for source in ordered:
            key = source.filekey
            version = versions[key]
            source_times = scans[key].times
            valid = np.flatnonzero(source_times >= 0)
            times = source_times[valid]
            if not len(times):
                continue
            covered = np.zeros(len(times), dtype=bool)
            same_line = previous[version.line]
            for higher_key, higher_version, higher in same_line:
                if higher_version.priority <= version.priority:
                    continue
                low, high = int(higher.min()), int(higher.max())
                in_range = (times >= low - interval_margin_us) & (times <= high + interval_margin_us)
                offsets = nearest_ping_differences(times, higher)
                scans[key].metadata.setdefault("version_pairs", []).append({
                    "preferred_filekey": higher_key, "preferred_start_us": low, "preferred_end_us": high,
                    "nearest_offset_min_us": int(offsets.min()), "nearest_offset_median_us": float(np.median(offsets)),
                    "nearest_offset_max_us": int(offsets.max()), "n_covered_pings": int(in_range.sum()),
                    "n_outside_pings": int((~in_range).sum()),
                })
                covered |= in_range
            if scans[key].complete:
                same_line.append((key, version, times))
            lower = times.min() - PING_TOLERANCE_US
            upper = times.max() + PING_TOLERANCE_US
            candidates = [values for higher, minimum, maximum, values in retained
                          if higher.line != version.line and higher.priority > version.priority
                          and minimum <= upper and maximum >= lower]
            if candidates:
                remaining = np.flatnonzero(~covered)
                covered[remaining[matching_ping_records(times[remaining], np.concatenate(candidates))]] = True
            if covered.any():
                replaced[key] = valid[covered]
                times = times[~covered]
            if len(times) and scans[key].complete:
                retained.append((version, times.min(), times.max(), times))
    return replaced
