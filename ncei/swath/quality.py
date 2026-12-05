"""Inspect source navigation and apply MB-System sounding edits."""

from __future__ import annotations

import math
import re
import struct
import subprocess
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from .decode import prepare_input, run_listing
from .sources import MB_SUFFIX, RAW_SUFFIXES, Source

ESF_RECORD = struct.Struct(">dii")
ESF_HEADER_SIZE = 1024
ESF_MULTIPLICITY = 100_000_000
SPEED_QUANTILES = (0.25, 0.50, 0.75, 0.95, 0.99)
SPEED_FIELDS = tuple(f"navigation_speed_p{int(q * 100):02d}_kmh" for q in SPEED_QUANTILES)


@dataclass(frozen=True)
class QualityOptions:
    select_versions: bool = True
    archive_esf: bool = True
    max_navigation_speed_kmh: float = 100.0
    mbclean_args: tuple[str, ...] = ()
    file_cells: bool = True
    version_interval_margin_seconds: float = 1.0
    navigation_window_seconds: float = 0.0
    navigation_position_tolerance_km: float = 100.0


@dataclass
class Edits:
    mode: int
    tolerance_seconds: float
    events: dict[tuple[float, int], list[tuple[int, int]]]


def read_esf(path: Path) -> Edits:
    content = path.read_bytes()
    tolerance = 0.0011
    mode = 0
    events = defaultdict(list)
    offset = 0
    while offset < len(content):
        if content.startswith((b"ESFVERSION02", b"ESFVERSION03"), offset):
            if offset + ESF_HEADER_SIZE > len(content):
                raise ValueError(f"incomplete ESF header: {path}")
            if content.startswith(b"ESFVERSION03", offset):
                match = re.match(rb"ESF Mode: ([0-2])\b", content[offset + 13:offset + ESF_HEADER_SIZE])
                if match is None:
                    raise ValueError(f"invalid ESF mode: {path}")
                mode = int(match[1])
            else:
                mode = 0
            tolerance = 0.0000011
            offset += ESF_HEADER_SIZE
            continue
        if offset + ESF_RECORD.size > len(content):
            raise ValueError(f"incomplete ESF edit: {path}")
        time, slot, action = ESF_RECORD.unpack_from(content, offset)
        if not (math.isfinite(time) and 0 <= time < 4.29497e9 and slot >= 0 and 1 <= action <= 5):
            raise ValueError(f"invalid ESF edit at byte {offset}: {path}")
        head, beam = divmod(slot, ESF_MULTIPLICITY)
        events[(time, head)].append((beam, action))
        offset += ESF_RECORD.size
    return Edits(mode, tolerance, events)


def archive_esf(source: Source) -> Path | None:
    path = source.path
    if path.suffix.lower() == ".gz":
        path = path.with_suffix("")
    candidates = [path]
    original = path.with_suffix("")
    if MB_SUFFIX.search(path.name.lower()) and original.suffix.lower() in {*RAW_SUFFIXES, ".xtf", ".xse"}:
        candidates.append(original)
    for candidate in candidates:
        par = Path(f"{candidate}.par")
        esf = Path(f"{candidate}.esf")
        if not (par.is_file() and esf.is_file()):
            continue
        parameters = dict(fields for line in par.read_text(encoding="ascii", errors="replace").splitlines()
                          if len(fields := line.split(maxsplit=1)) == 2 and fields[0] in {"EDITSAVEMODE", "EDITSAVEFILE"})
        target = parameters.get("EDITSAVEFILE")
        return esf if parameters.get("EDITSAVEMODE", "").strip() == "1" and (
            target is None or Path(target.strip()).name == esf.name) else None
    return None


def mbclean_options(arguments: tuple[str, ...]) -> None:
    long_options = {
        "bounds", "depth-range", "deviation-max", "distance-range", "flag-distance-angle", "fraction-range",
        "lonflip", "max-acrosstrack", "max-heading-rate", "max-slope", "min-good-beams", "mode",
        "ping-deviation-tolerance", "range-min", "speed-range", "spike-max", "timestamp-tolerance",
        "zap-beams", "zap-rails",
    }
    for arg in arguments:
        name, separator, value = arg.removeprefix("--").partition("=")
        if arg in {"-V", "-Z", "--verbose", "--zero-position"}:
            continue
        if arg.startswith("--") and name in long_options and separator and value:
            continue
        if len(arg) > 2 and arg[0] == "-" and arg[1].upper() in "WBADYGLERCUMNKPSTXQ":
            if re.fullmatch(r"[-+0-9.eE/]+", arg[2:]):
                continue
        raise ValueError(f"invalid mbclean option (pass the value in the same argument): {arg}")


def clean_source(source: Source, temp: Path, environment: Path, arguments: tuple[str, ...],
                 archived: Path | None = None) -> Edits:
    with TemporaryDirectory(dir=temp, prefix=f"{source.filekey}-mbclean-") as name:
        work = Path(name)
        path = prepare_input(source, work, environment)
        esf = Path(f"{path}.esf")
        if archived:
            esf.write_bytes(archived.read_bytes())
            Path(f"{path}.par").write_text(f"EDITSAVEMODE 1\nEDITSAVEFILE {esf.name}\n")
        run_listing([str(environment / "build/mbsystem/src/utilities/mbclean"), *arguments,
                     f"-I{path}", f"-F{source.mb_format}"], cwd=work, stdout=subprocess.DEVNULL)
        return read_esf(esf)


def apply_edits(beams: pd.DataFrame, navigation: pd.DataFrame, good: np.ndarray,
                edits: Edits) -> np.ndarray:
    time = navigation.epoch_us.to_numpy() / 1e6
    multiplicity = navigation.esf_ping_multiplicity.to_numpy()
    flags = beams.mbio_flag.to_numpy(copy=True)
    finite_sounding = np.isfinite(beams.depth_raw.to_numpy()) & (good | ((flags & 1) != 0))
    ping_indices = beams.ping_navigation_record_index.to_numpy()
    beam_indices = beams.beam_index.to_numpy()
    records = navigation.ping_navigation_record_index.to_numpy()
    edit_times = sorted(edits.events)
    times = np.array([pair[0] for pair in edit_times])
    first = np.searchsorted(times, time - edits.tolerance_seconds)
    last = np.searchsorted(times, time + edits.tolerance_seconds, side="right")
    result = good.copy()
    for idx in (range(len(time)) if edits.mode else np.flatnonzero(first != last)):
        start = np.searchsorted(ping_indices, records[idx])
        stop = np.searchsorted(ping_indices, records[idx], side="right")
        if start == stop:
            continue
        applied = np.zeros(stop - start, dtype=bool)
        slots = beam_indices[start:stop]
        for key in edit_times[first[idx]:last[idx]]:
            if key[1] != multiplicity[idx] or abs(key[0] - time[idx]) > edits.tolerance_seconds:
                continue
            for beam, action in edits.events[key]:
                position = np.searchsorted(slots, beam)
                if position == len(slots) or slots[position] != beam:
                    continue
                row = start + position
                flag = flags[row]
                if flag == 1 or flag & 0x41 == 0x41:
                    continue
                flags[row] = {1: flag | 5, 2: 0, 3: 1, 4: flag | 9, 5: flag | 129}[action]
                result[row] = action == 2
                applied[position] = True
        if edits.mode:
            result[start:stop][~applied] = edits.mode == 2
    return result & finite_sounding


def navigation_speed(navigation: pd.DataFrame, limit: float) -> tuple[np.ndarray, dict]:
    """Measure adjacent valid source fixes; assign each segment to its ending ping."""
    speed = np.full(len(navigation), np.nan)
    elapsed = np.diff(navigation.epoch_us.to_numpy()) / 1e6
    valid = navigation.valid_ping_navigation.to_numpy()
    use = (elapsed > 0) & valid[:-1] & valid[1:]
    if use.any():
        indices = np.flatnonzero(use)
        lon = np.deg2rad(navigation.ping_lon.to_numpy())
        lat = np.deg2rad(navigation.ping_lat.to_numpy())
        haversine = (np.sin((lat[indices + 1] - lat[indices]) / 2)**2 +
                     np.cos(lat[indices]) * np.cos(lat[indices + 1]) *
                     np.sin((lon[indices + 1] - lon[indices]) / 2)**2)
        speed[indices + 1] = 2 * 6371.0088 * np.arcsin(np.sqrt(np.clip(haversine, 0, 1))) * 3600 / elapsed[use]
    measured = speed[np.isfinite(speed)]
    rejected = speed > limit if limit else np.zeros(len(speed), dtype=bool)
    quantiles = np.quantile(measured, SPEED_QUANTILES).tolist() if len(measured) else [None] * len(SPEED_FIELDS)
    return rejected, {
        "n_navigation_speed_pairs": len(measured),
        "n_navigation_speed_rejected_pings": int(rejected.sum()),
        "navigation_speed_max_kmh": float(measured.max()) if len(measured) else None,
        **dict(zip(SPEED_FIELDS, quantiles)),
    }


def navigation_continuity(navigation: pd.DataFrame, limit: float, window_seconds: float,
                          position_tolerance_km: float) -> np.ndarray:
    """Reject fixes unreachable from the local majority trajectory on the sphere.

    The centered time window bridges numerically invalid fixes and includes
    repeated timestamps. Cartesian medians avoid longitude wrap and polar
    singularities. The position tolerance preserves short-interval jitter;
    the speed allowance preserves travel throughout the half-window.
    """
    rejected = np.zeros(len(navigation), dtype=bool)
    if not window_seconds or not limit:
        return rejected
    indices = np.flatnonzero(navigation.valid_ping_navigation.to_numpy())
    order = np.argsort(navigation.epoch_us.to_numpy()[indices], kind="stable")
    indices = indices[order]
    lon = np.deg2rad(navigation.ping_lon.to_numpy()[indices])
    lat = np.deg2rad(navigation.ping_lat.to_numpy()[indices])
    xyz = np.column_stack((np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)))
    times = pd.to_datetime(navigation.epoch_us.to_numpy()[indices], unit="us", utc=True)
    reference = pd.DataFrame(xyz, index=times).rolling(
        pd.Timedelta(seconds=2 * window_seconds), center=True, min_periods=3,
    ).median().to_numpy()
    norm = np.linalg.norm(reference, axis=1)
    reference = np.divide(reference, norm[:, None], out=np.full_like(reference, np.nan),
                          where=norm[:, None] > 0)
    distance = 6371.0088 * np.arctan2(np.linalg.norm(np.cross(xyz, reference), axis=1),
                                     np.einsum("ij,ij->i", xyz, reference))
    rejected[indices] = distance > position_tolerance_km + limit * window_seconds / 3600
    return rejected
