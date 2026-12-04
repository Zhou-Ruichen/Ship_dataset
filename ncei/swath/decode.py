"""Decode one swath source using the retained MB-System environment."""

from __future__ import annotations

import shutil
import subprocess
import warnings
from decimal import Decimal, InvalidOperation
from pathlib import Path
from struct import Struct
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from _common.mbsystem import PING_NAVIGATION_SCHEMA, read_ping_navigation, timestamp_us

from . import cross_track
from .sources import ROOT, Source

MBSYSTEM_VERSION = "5.8.3beta16-1d9a52ce+48093946+readfix"
ENVIRONMENT_RELATIVE = Path("ncei/derived/mbsystem_environments") / MBSYSTEM_VERSION
ENVIRONMENT = ROOT / ENVIRONMENT_RELATIVE
BEAM_COLUMNS = ["epoch", "native_ping_counter", "beam_index", "lon", "lat", "depth_raw", "heading"]
MBIO_FLAG_FORMATS = {43, 56, 59, 94, 183, 261}
XTF_PACKET = Struct("<HBBHHHI")
XTF_HEADER_BYTES = 1024


class GzipCorruptionError(RuntimeError):
    """A gzip stream could not be decompressed because its data are invalid."""


class MblistCrashError(RuntimeError):
    def __init__(self, returncode: int, detail: str):
        super().__init__(returncode, detail)
        self.returncode = returncode

    def __str__(self) -> str:
        return self.args[1]


def run_listing(argv: list[str], **kwargs) -> None:
    """Include MB-System diagnostics in the per-source failure record."""
    result = subprocess.run(argv, stderr=subprocess.PIPE, check=False, **kwargs)
    if result.returncode:
        detail = f"{argv}: exit {result.returncode}\n{result.stderr.decode(errors='replace')}"
        if Path(argv[0]).name == "mblist" and result.returncode in {-11, -6}:
            raise MblistCrashError(result.returncode, detail)
        raise RuntimeError(detail)


def xtf_navigation_units(path: Path) -> int:
    with path.open("rb") as stream:
        header = stream.read(166)
    if len(header) != 166 or header[0] != 123:
        raise ValueError(f"invalid XTF file header: {path}")
    return int.from_bytes(header[164:166], "little")


def xtf_bathymetry_packets(path: Path) -> int:
    """Count complete type-2 bathymetry packets by the XTF record lengths."""
    count = 0
    end = path.stat().st_size
    if end < XTF_HEADER_BYTES:
        raise ValueError(f"incomplete XTF file header: {path}")
    with path.open("rb", buffering=1024 * 1024) as stream:
        offset = stream.seek(XTF_HEADER_BYTES)
        while offset < end:
            header = stream.read(XTF_PACKET.size)
            if len(header) != XTF_PACKET.size:
                raise ValueError(f"incomplete XTF packet at offset {offset}: {path}")
            magic, kind, _, _, _, _, length = XTF_PACKET.unpack(header)
            if magic != 0xFACE or length < XTF_PACKET.size or offset + length > end:
                raise ValueError(f"invalid XTF packet length or sync at offset {offset}: {path}")
            count += kind == 2
            offset = stream.seek(offset + length)
    return count


def xtf_listing_counts(path: Path, navigation: pd.DataFrame) -> dict:
    return {
        "n_xtf_bathymetry_packets": xtf_bathymetry_packets(path),
        "n_xtf_listed_navigation_pings": len(navigation),
        "n_xtf_invalid_time_pings": int(navigation.epoch_us.lt(0).sum()),
    }


def partial_xtf_listing(counts: dict) -> bool:
    packets = counts.get("n_xtf_bathymetry_packets")
    return packets is not None and (counts["n_xtf_listed_navigation_pings"] < packets or
                                    counts["n_xtf_invalid_time_pings"] > 0)


def prepare_input(source: Source, work: Path, environment: Path = ENVIRONMENT) -> Path:
    path = work / f"input.mb{source.mb_format}"
    compressed = source.path.suffix.lower() == ".gz"
    if compressed:
        with path.open("wb") as output:
            try:
                run_listing([str(environment / "bin/gzip"), "-dc", "--", str(source.path)], stdout=output)
            except RuntimeError as error:
                if any(text in str(error) for text in (
                    "invalid compressed data", "unexpected end of file", "not in gzip format",
                )):
                    raise GzipCorruptionError(str(error)) from error
                raise
    else:
        path.symlink_to(source.path.resolve())
    if source.mb_format == 84:
        nav_units = xtf_navigation_units(path)
        if nav_units == 0:
            stem = source.path.with_suffix("") if compressed else source.path
            sidecar = Path(f"{stem}.prj")
            if not sidecar.read_text(encoding="ascii").strip():
                raise ValueError(f"empty MB84 source projection: {sidecar}")
            shutil.copyfile(sidecar, Path(f"{path}.prj"))
        elif nav_units != 3:
            raise ValueError(f"unsupported XTF NavUnits {nav_units}: {source.path}")
    return path


def listing_args(path: Path, mb_format: int, environment: Path = ENVIRONMENT) -> list[str]:
    return [str(environment / "build/mbsystem/src/utilities/mblist"), f"-I{path}", f"-F{mb_format}", "-P1", "-L0"]


def navigation_listing(args: list[str], work: Path, *, retain_negative_times: bool = False) -> pd.DataFrame:
    path = work / "navigation.tsv"
    run_listing([*args, "-U3", "-OMNXYzH", f"-X{path}"], stdout=subprocess.DEVNULL)
    return read_ping_navigation(path, include_listing_values=True,
                                retain_negative_times=retain_negative_times).to_pandas()


def read_beams(path: Path, *, include_flag: bool = False, include_geometry: bool = False) -> pd.DataFrame:
    """Parse listing floats with the same rounding as Python float()."""
    columns = [*BEAM_COLUMNS, "mbio_flag"] if include_flag else BEAM_COLUMNS
    types = {"epoch": str, "native_ping_counter": "int64", "beam_index": "int64",
             **dict.fromkeys(BEAM_COLUMNS[3:], "float64")}
    if include_flag:
        types["mbio_flag"] = "int16"
    if include_geometry:
        columns += [cross_track.ACROSSTRACK, cross_track.ANGLE]
        types.update(dict.fromkeys((cross_track.ACROSSTRACK, cross_track.ANGLE), "float64"))
    with warnings.catch_warnings():
        warnings.simplefilter("error", pd.errors.ParserWarning)
        try:
            frame = pd.read_csv(
                path, sep="\t", header=None, names=columns, index_col=False, dtype=types,
                skipinitialspace=True, float_precision="round_trip",
                keep_default_na=False, na_values=["NaN", "nan", "NAN", "-NaN", "-nan", "-NAN",
                                                  "+NaN", "+nan", "+NAN"],
            )
        except pd.errors.ParserWarning as error:
            raise ValueError(f"invalid beam listing: {path}") from error
    if ((frame.native_ping_counter < 0).any() or (~frame.beam_index.between(0, np.iinfo(np.int32).max)).any()
            or not np.isfinite(frame.heading).all()):
        raise ValueError(f"invalid beam identity or heading in {path}")
    return frame


def beam_ping_indices(frame: pd.DataFrame, navigation: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """Match contiguous beam groups to exact source time and native ping counter."""
    epoch = frame.epoch.to_numpy()
    native = frame.native_ping_counter.to_numpy()
    beam = frame.beam_index.to_numpy()
    starts = np.r_[0, np.flatnonzero((epoch[1:] != epoch[:-1]) | (native[1:] != native[:-1])
                                    | (beam[1:] <= beam[:-1])) + 1]
    if not len(frame):
        empty = np.empty(0, dtype=np.int64)
        return empty, empty
    try:
        group_epoch = [Decimal(value) for value in epoch[starts]]
    except (InvalidOperation, TypeError) as error:
        raise ValueError("invalid M in beam listing") from error
    if any(not value.is_finite() for value in group_epoch):
        raise ValueError("invalid M in beam listing")
    group_time = [timestamp_us(value) for value in group_epoch]
    nav_keys = list(zip(navigation.epoch_us, navigation.native_ping_counter))
    beam_keys = list(zip(group_time, native[starts]))
    indices = []
    position = 0
    for key in beam_keys:
        while position < len(nav_keys) and nav_keys[position] != key:
            position += 1
        if position == len(nav_keys):
            raise ValueError("beam ping keys absent from navigation or out of source order")
        indices.append(position)
        position += 1
    lengths = np.diff(starts, append=len(frame))
    return np.repeat(indices, lengths), np.repeat(np.arange(len(starts)), lengths)


def join_beams(all_beams: pd.DataFrame, good_beams: pd.DataFrame, navigation: pd.DataFrame, *,
               classify_flags: bool = True) -> pd.DataFrame:
    """Attach U0 native quality and source ping navigation to U3 soundings."""
    indices, parser_indices = beam_ping_indices(all_beams, navigation)
    positions = np.flatnonzero((all_beams.mbio_flag.to_numpy() & 1) == 0)
    keys = ["epoch", "native_ping_counter", "beam_index"]
    if not all_beams.iloc[positions][keys].reset_index(drop=True).equals(good_beams[keys].reset_index(drop=True)):
        raise ValueError("U0 beam keys do not match the ordered good U3 slots")
    u3_finite = np.isfinite(all_beams.lon) & np.isfinite(all_beams.lat)
    u0_finite = np.isfinite(good_beams.lon) & np.isfinite(good_beams.lat)
    both_finite = u3_finite.to_numpy()[positions] & u0_finite.to_numpy()
    for name, tolerance in (("lon", 1e-10), ("lat", 1e-10), ("depth_raw", 1e-4), ("heading", 1e-3)):
        left = all_beams[name].to_numpy()[positions]
        right = good_beams[name].to_numpy()
        if name in {"lon", "lat"}:
            left, right = left[both_finite], right[both_finite]
        if name == "depth_raw":
            finite = np.isfinite(left) & np.isfinite(right)
            left, right = left[finite], right[finite]
        if np.any(np.abs(left - right) > tolerance):
            raise ValueError(f"U0/U3 value mismatch in {name}")
    # The archived SQLite join maps negative zero to positive zero.
    depth = all_beams.depth_raw.to_numpy(dtype=np.float64, copy=True)
    depth[depth == 0] = 0.0
    if classify_flags:
        flags = all_beams.mbio_flag.to_numpy()
        flagged = ((flags & 1) != 0) & ((flags & 0xFC) != 0)
        quality = np.select([flags == 1, flagged], ["null", "flagged"], default="unknown")
    else:
        quality = np.where(np.isnan(depth), "null", "flagged")
    usable = np.isfinite(good_beams.depth_raw.to_numpy()) & np.isfinite(depth[positions])
    quality[positions[usable]] = "good"
    quality[positions[~usable]] = "null"
    lon = all_beams.lon.where(u3_finite).to_numpy(dtype=np.float64)
    lat = all_beams.lat.where(u3_finite).to_numpy(dtype=np.float64)
    lat[lat == 0] = 0.0
    lon = ((lon + 180.0) % 360.0) - 180.0
    return pd.DataFrame({
        "lon": lon, "lat": lat, "depth_raw": depth, "native_quality_state": quality,
        "parser_ping_index": parser_indices, "beam_index": all_beams.beam_index.astype("int32"),
        **{column: navigation[column].to_numpy()[indices] for column in PING_NAVIGATION_SCHEMA.names},
    })


def duplicate_ping_indices(all_beams: pd.DataFrame, good_beams: pd.DataFrame, joined: pd.DataFrame,
                           navigation: pd.DataFrame) -> set[int]:
    keys = ["epoch_us", "native_ping_counter"]
    repeated = navigation[navigation.duplicated(keys, keep=False)]
    if repeated.empty:
        return set()
    ping_indices = joined.ping_navigation_record_index.to_numpy()
    good_positions = np.flatnonzero((all_beams.mbio_flag.to_numpy() & 1) == 0)
    fields = ["ping_lon", "ping_lat", "navigation_listing_depth", "navigation_listing_heading"]
    duplicate = set()
    for _, group in repeated.groupby(keys, sort=False):
        retained = []
        for index in group.index:
            start, stop = np.searchsorted(ping_indices, index, side="left"), np.searchsorted(ping_indices, index, side="right")
            values = all_beams.iloc[start:stop, :len(BEAM_COLUMNS) + 1].reset_index(drop=True)
            good_start, good_stop = np.searchsorted(good_positions, [start, stop])
            good = good_beams.iloc[good_start:good_stop].reset_index(drop=True)
            if any(navigation.loc[index, fields].equals(navigation.loc[previous, fields])
                   and values.equals(previous_values) and good.equals(previous_good)
                   for previous, previous_values, previous_good in retained):
                duplicate.add(index)
            else:
                retained.append((index, values, good))
    return duplicate


def decode(source: Source, temp: Path, environment: Path = ENVIRONMENT, *,
           retain_navigation: bool = False) -> pd.DataFrame:
    """Return one file of decoded soundings; remove transient MB-System listings."""
    with TemporaryDirectory(dir=temp, prefix=f"{source.filekey}-") as name:
        work = Path(name)
        path = prepare_input(source, work, environment)
        args = listing_args(path, source.mb_format, environment)
        degrees_xtf = source.mb_format == 84 and xtf_navigation_units(path) == 3
        navigation = navigation_listing(args, work, retain_negative_times=degrees_xtf)
        xtf_counts = xtf_listing_counts(path, navigation) if degrees_xtf else {}
        frames = []
        for mode in (3, 0):
            path = work / f"u{mode}.tsv"
            include_flag = mode == 3
            fields = "-O" + ("MN#XYzHFDG" if include_flag else "MN#XYzH")
            run_listing([*args, "-MA", f"-U{mode}", fields, f"-X{path}"], stdout=subprocess.DEVNULL)
            frames.append(read_beams(path, include_flag=include_flag, include_geometry=include_flag))
            path.unlink()
        beams = join_beams(*frames, navigation, classify_flags=source.mb_format in MBIO_FLAG_FORMATS)
        duplicates = duplicate_ping_indices(*frames, beams, navigation)
        for column in (cross_track.ACROSSTRACK, cross_track.ANGLE):
            beams[column] = frames[0][column].to_numpy()
        beams[cross_track.FRACTION] = cross_track.fraction(
            beams[cross_track.ACROSSTRACK], beams.depth_raw, beams.ping_navigation_record_index,
        )
        if retain_navigation:
            beams["mbio_flag"] = frames[0].mbio_flag.to_numpy()
            multiplicity = np.zeros(len(navigation), dtype=np.int64)
            for idx in np.flatnonzero(np.abs(np.diff(navigation.epoch_us.to_numpy())) <= 1) + 1:
                multiplicity[idx] = multiplicity[idx - 1] + 1
            navigation["esf_ping_multiplicity"] = multiplicity
        if duplicates:
            beams = beams[~beams.ping_navigation_record_index.isin(duplicates)].reset_index(drop=True)
            navigation = navigation.drop(index=list(duplicates))
        valid_times = navigation.loc[navigation.epoch_us.ge(0), "epoch_us"] if degrees_xtf else navigation.epoch_us
        beams.attrs["ping_time_start_us"] = int(valid_times.min()) if len(valid_times) else None
        beams.attrs["ping_time_end_us"] = int(valid_times.max()) if len(valid_times) else None
        beams.attrs["n_source_pings"] = len(navigation)
        beams.attrs["n_invalid_navigation_pings"] = int((~navigation.valid_ping_navigation).sum())
        if retain_navigation:
            beams.attrs["navigation"] = navigation
            beams.attrs["n_duplicate_pings"] = len(duplicates)
            beams.attrs.update(xtf_counts)
        return beams
