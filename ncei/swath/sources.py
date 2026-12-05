"""Find downloaded swath files and retain their historical source keys."""

from __future__ import annotations

import gzip
import hashlib
import json
import re
from collections import defaultdict
from collections.abc import Set
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pandas as pd
import pyarrow.parquet as pq

from _common.io_manifest import sha256_file

from .sonars import SIMRAD2_MODELS, identify_sonar

ROOT = Path(__file__).resolve().parents[2]
RAW_ROOTS = (
    ROOT / "ncei/raw_round2/platforms_tree",
    Path("/mnt/data1/pub/ship/ncei/raw_round2/platforms_tree"),
)
LEDGER = ROOT / "ncei/manifests/round2_download_log.parquet"
HISTORICAL = ROOT / "ncei/derived/mb_round2"
OUTPUT = ROOT / "ncei/derived/swath_rebuild_20261112"
SUPPORTED_FORMATS = {11, 15, 21, 32, 41, 43, 56, 57, 58, 59, 84, 94, 121, 183, 261}
UNSUPPORTED_REASONS = {
    51: "MBIO beam flags do not use the source Simrad quality byte",
    162: "ASCII XYZ does not contain ping times",
    163: "ASCII YXZ does not contain ping times",
    201: "MBIO beam flags are not equivalent to the source HYSWEEP quality values",
}
MB_SUFFIX = re.compile(r"\.mb(\d+)$")
ADDITIONAL_SUFFIXES = {".kmall": 261, ".gsf": 121, ".rec": 41}
RAW_SUFFIXES = {".all": 58, ".rc00": 15, **ADDITIONAL_SUFFIXES}
PANGAEA_FORMATS = {".sda": 181, ".s7k": 89}
SB2100RW_LABELS = (b"SB2100TR", b"SB2100PR", b"SB2100DR", b"SB2100SS")


def file_key(relpath: Path) -> str:
    return hashlib.sha256(relpath.as_posix().encode()).hexdigest()[:16]


def format_of(path: Path, historical_format: int | None = None,
              historical_note: str = "") -> tuple[int | None, str]:
    """Resolve source formats while retaining historical identities."""
    stem = path.name.lower().removesuffix(".gz")
    suffix = Path(stem).suffix
    if suffix in ADDITIONAL_SUFFIXES:
        return ADDITIONAL_SUFFIXES[suffix], f"suffix {suffix}"
    if historical_format == 43 or (historical_format is None and suffix == ".mb43"):
        opener = gzip.open if path.suffix.lower() == ".gz" else Path.open
        try:
            with opener(path, "rb") as stream:
                head = stream.read(8)
        except (OSError, EOFError) as error:
            return 43, f"MB43 header unreadable: {error}"
        if head in SB2100RW_LABELS:
            return 41, f"SeaBeam SB2100RW record label {head.decode('ascii')}"
    if historical_format is not None:
        return historical_format, historical_note
    if match := MB_SUFFIX.search(stem):
        return int(match[1]), f"suffix {match[0]}"
    if suffix in RAW_SUFFIXES:
        return RAW_SUFFIXES[suffix], f"suffix {suffix}"
    if path.suffix.lower() == ".gz" and (suffix == ".xyz" or re.fullmatch(r"\.d\d+", suffix)):
        return None, f"unidentified format: suffix {suffix}.gz"
    if path.suffix.lower() == ".gz":
        try:
            with gzip.open(path, "rb") as stream:
                head = stream.read(16)
        except (OSError, EOFError) as error:
            return None, f"unreadable gzip header: {error}"
        if head.startswith(b"ERGNMESS"):
            return 21, "content signature ERGNMESS"
        return None, f"unknown format: head={head!r}"
    return None, "unknown uncompressed format"


def is_swath_file(path: Path) -> bool:
    name = path.name.lower()
    if name.endswith(".gz"):
        return not name.endswith((".tar.gz", ".txt.gz", ".csv.gz", ".xml.gz", ".pdf.gz"))
    return bool(MB_SUFFIX.search(name)) or path.suffix.lower() in RAW_SUFFIXES


@dataclass(frozen=True)
class Source:
    cruise: str
    path: Path
    directory: Path
    relpath: Path
    file_ordinal: int
    filekey: str
    mb_format: int | None
    format_note: str
    bytes: int
    archive: str = "ncei"
    ship: str | None = None
    sonar: str | None = None
    sha256: str | None = None
    license: str | None = None
    source_url: str | None = None
    expected_bytes: int | None = None
    expected_sha256: str | None = None
    disposition: str | None = None
    disposition_reason: str | None = None
    format_override_reason: str | None = None
    reviewed_esf: Path | None = None

    @property
    def supported(self) -> bool:
        return self.disposition is None and self.mb_format in SUPPORTED_FORMATS


def pangaea_format(path: Path) -> tuple[int | None, str]:
    suffix = path.suffix.lower()
    if suffix in PANGAEA_FORMATS:
        return PANGAEA_FORMATS[suffix], f"suffix {suffix}; not enabled for production swath"
    if suffix == ".all":
        with path.open("rb") as stream:
            header = stream.read(8)
        if len(header) == 8 and header[4] == 2 and any(
            int.from_bytes(header[6:8], order) in SIMRAD2_MODELS for order in ("little", "big")
        ):
            return 56, "Simrad 2 model in .all datagram"
    return format_of(path)


def cruise_directories(roots: list[Path], cruises: set[str], downloaded: set[str]) -> dict[str, list[tuple[Path, Path]]]:
    """Index the flat and ship-prefixed platform trees in root priority order."""
    result = {cruise: [] for cruise in cruises}
    for root in roots:
        if not root.is_dir():
            continue
        for directory in sorted(root.iterdir()):
            if not directory.is_dir():
                continue
            if directory.name in cruises:
                result[directory.name].append((root, directory))
            elif directory.name not in downloaded:
                for child in sorted(directory.iterdir()):
                    if child.name in cruises and child.is_dir():
                        result[child.name].append((root, child))
    return result


def discover(cruise: str, directories: list[tuple[Path, Path]],
             historical_root: Path = HISTORICAL) -> list[Source]:
    """Discover source files, preferring historical keys and compressed copies."""
    if not directories:
        return []
    paths: dict[Path, tuple[Path, Path, Path]] = {}
    for root, directory in directories:
        for path in sorted(directory.rglob("*")):
            if is_swath_file(path) and path.is_file():
                tail = path.relative_to(directory)
                normalized = tail.with_suffix("") if tail.suffix.lower() == ".gz" else tail
                current = paths.get(normalized)
                if current is None or (current[1] == directory and tail.suffix.lower() == ".gz"):
                    paths[normalized] = path, directory, root

    sources = []
    next_ordinal = 0
    historical = historical_root / cruise / "extraction_manifest.parquet"
    if historical.is_file():
        columns = ["relpath", "file_ordinal", "filekey", "mb_format", "format_note"]
        with pq.ParquetFile(historical) as manifest:
            rows = (manifest.read(columns=columns).to_pandas().sort_values("file_ordinal").itertuples()
                    if manifest.metadata.num_rows else ())
        for row in rows:
            rel = Path(row.relpath)
            tail = Path(*rel.parts[rel.parts.index(cruise) + 1:])
            key = tail.with_suffix("") if tail.suffix.lower() == ".gz" else tail
            next_ordinal = max(next_ordinal, row.file_ordinal + 1)
            if key not in paths:
                # Some legacy sources were unpacked and lost the MBIO suffix.
                if MB_SUFFIX.search(key.name):
                    key = key.with_suffix("")
                for root, directory in directories:
                    if (directory / key).is_file():
                        paths.setdefault(key, (directory / key, directory, root))
                        break
            fmt = int(row.mb_format) if pd.notna(row.mb_format) else None
            if key in paths:
                path, directory, _ = paths.pop(key)
                fmt, note = format_of(path, fmt, row.format_note)
                size = path.stat().st_size
            else:
                # Retain missing historical sources so the cruise cannot complete partially.
                _, directory = directories[0]
                path, size, note = directory / tail, 0, row.format_note
            sources.append(Source(cruise, path, directory, rel, row.file_ordinal,
                                  row.filekey, fmt, note, size))
    for ordinal, (path, directory, root) in enumerate(sorted(paths.values()), next_ordinal):
        rel = path.relative_to(root)
        fmt, note = format_of(path)
        sources.append(Source(cruise, path, directory, rel, ordinal, file_key(rel),
                              fmt, note, path.stat().st_size))
    return sources


SOURCE_CLASSIFICATION_NOTES = {
    "ncei": "multibeam; raw .all.mb58 swath source (stage-2 provenance)",
    "pangaea": "multibeam; PANGAEA binary swath source",
    "mgds": "multibeam; MGDS multibeam files",
}
ARCHIVE_NAMES = {
    "ncei": "ncei platforms tree direct download (raw_round2, 2026-09)",
    "pangaea": "PANGAEA DOI binary files",
    "mgds": "MGDS multibeam files",
}


def ncei_url_parts(url: str, cruise: str) -> tuple[str | None, tuple[str, ...]]:
    parts = Path(unquote(urlsplit(url).path)).parts
    if cruise not in parts:
        return None, ()
    index = parts.index(cruise)
    ship = parts[index - 1] if index > 1 and "ships" in parts[:index] else None
    return ship, parts[index + 1:]


def ncei_records(ledger: Path, requested: set[str]) -> pd.DataFrame:
    filters = [("channel", "=", "platforms_tree"), ("status", "=", "ok")]
    if requested:
        filters.append(("survey_id", "in", sorted(requested)))
    return pd.read_parquet(ledger, columns=["survey_id", "source_url", "bytes", "sha256"], filters=filters)


def platform_index(records, cruise: str) -> tuple[str | None, dict]:
    by_name = defaultdict(list)
    ships = set()
    for row in records.itertuples(index=False):
        ship, parts = ncei_url_parts(row.source_url, cruise)
        if ship:
            ships.add(ship)
        if parts:
            by_name[parts[-1]].append((parts, row))
    return next(iter(ships)) if len(ships) == 1 else None, by_name


def platform_record(index: dict, tail: tuple[str, ...]):
    return next((row for parts, row in reversed(index.get(tail[-1], ())) if parts[-len(tail):] == tail), None)


def ncei_sources(ledger: Path, roots: list[Path], requested: set[str], historical: Path,
                 completed: Set[str] = frozenset()) -> dict[str, list[Source]]:
    records = ncei_records(ledger, requested)
    surveys = set(records.survey_id)
    directories = cruise_directories(roots, surveys - completed, surveys) if surveys - completed else {}
    result = {}
    for cruise, group in records.groupby("survey_id", sort=False):
        if cruise in completed:
            result[cruise] = []
            continue
        ship, index = platform_index(group, cruise)
        inputs = []
        for source in discover(cruise, directories[cruise], historical):
            tail = source.path.relative_to(source.directory).parts
            record = platform_record(index, tail)
            if record is None:
                continue
            digest = sha256_file(source.path) if source.path.is_file() else None
            fields = {"ship": ship, "sha256": digest, "source_url": record.source_url,
                      "expected_bytes": int(record.bytes), "expected_sha256": record.sha256}
            if digest is not None and source.bytes == record.bytes and digest == record.sha256:
                fields["sonar"] = identify_sonar(source.path, source.mb_format, "/".join(tail))
            else:
                fields.update(disposition="download_mismatch", disposition_reason="Source differs from download record")
            inputs.append(replace(source, **fields))
        result[cruise] = inputs
    return result


def jsonl_records(ledger: Path):
    with ledger.open() as stream:
        for line in stream:
            if not line.endswith("\n"):
                break  # Downloader may be appending the last record.
            yield json.loads(line)


def verified_sources(records, archive: str, requested: set[str], format_reader,
                     completed: Set[str]) -> dict[str, list[Source]]:
    result = defaultdict(list)
    for cruise, path, row in records:
        if row["status"] != "ok" or (requested and cruise not in requested):
            continue
        if cruise in completed:
            result.setdefault(cruise, [])
            continue
        if not path.is_file() or path.stat().st_size != row["bytes"] or sha256_file(path) != row["sha256"]:
            continue
        relpath = Path(cruise) / path.name
        fmt, note = format_reader(path)
        result[cruise].append(Source(
            cruise, path, path.parent, relpath, len(result[cruise]), file_key(relpath), fmt, note, row["bytes"],
            archive=archive, sonar=identify_sonar(path, fmt, path.name), sha256=row["sha256"], license=row.get("license"),
            source_url=row["source_url"], expected_bytes=row["bytes"], expected_sha256=row["sha256"],
        ))
    return dict(result)


def pangaea_sources(ledger: Path, roots: list[Path], requested: set[str], _historical: Path,
                     completed: Set[str] = frozenset()) -> dict[str, list[Source]]:
    root, = roots
    latest = {(row["survey_id"], row["source_url"]): row for row in jsonl_records(ledger)}

    def entries():
        for (cruise, source_url), row in sorted(latest.items()):
            if requested and cruise not in requested:
                continue
            if not re.fullmatch(r"pangaea:\d+", cruise):
                raise ValueError(f"invalid PANGAEA cruise key: {cruise!r}")
            doi = cruise.split(":")[1]
            url = urlsplit(source_url)
            if (url.scheme, url.netloc) != ("https", "download.pangaea.de"):
                continue  # The download log also records DOI landing-page metadata.
            parent, _, encoded_name = url.path.rpartition("/")
            name = unquote(encoded_name)
            if parent != f"/dataset/{doi}/files" or (
                not name or Path(name).name != name or name in {".", ".."}
            ):
                raise ValueError(f"invalid PANGAEA source URL: {source_url!r}")
            path = root / doi / name
            if is_swath_file(path) or path.suffix.lower() in PANGAEA_FORMATS:
                yield cruise, path, row

    return verified_sources(entries(), "pangaea", requested, pangaea_format, completed)


def mgds_sources(ledger: Path, roots: list[Path], requested: set[str], _historical: Path,
                 completed: Set[str] = frozenset()) -> dict[str, list[Source]]:
    root, = roots
    latest = {row["data_uid"]: row for row in jsonl_records(ledger)}
    entries = {}
    for row in latest.values():
        if row["status"] == "ok":
            survey, name = row["survey"], Path(row["path"]).name
            if Path(survey).name != survey or survey in {".", ".."}:
                raise ValueError(f"invalid MGDS survey: {survey!r}")
            entries[f"mgds:{survey}", root / survey / name] = row
    return verified_sources(((cruise, path, row) for (cruise, path), row in sorted(entries.items())),
                            "mgds", requested, format_of, completed)


READERS = {"ncei": ncei_sources, "pangaea": pangaea_sources, "mgds": mgds_sources}


def archive_of(cruise: str) -> str:
    prefix, separator, _ = cruise.partition(":")
    return prefix if separator and prefix in READERS else "ncei"
