"""Identify and select overlapping surveys from decoded swath inventories."""

from __future__ import annotations

import re
from collections import defaultdict
from itertools import combinations
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

from _common.file_io import atomic_write_parquet

from .format_times import DAY_US, interval_union
from .sonars import FORMAT_SONARS, sonar_model
from .sources import archive_of, ncei_records, platform_index, platform_record
from .versions import ROLE_PRIORITY

FILE_COLUMNS = ["cruise", "status", "n_selected", "raw_bytes", "source_path", "relpath", "mb_format", "version_role",
                "ping_time_start_us", "ping_time_end_us", "ping_intervals_us", "archive", "ship", "sonar", "sha256"]
MAX_LEGACY_SPAN_US = 7 * DAY_US
GROUP_COLUMNS = ["archive", "cruise", "group_id", "match_basis", "matched_cruises", "adopted", "adoption_reason"]


def add_arguments(parser) -> None:
    parser.add_argument("--input-root", type=Path, action="append", required=True,
                        help="Decoded swath root. Repeat; later roots replace earlier records for the same cruise.")
    parser.add_argument("--output", type=Path, required=True, help="New survey group Parquet file.")
    parser.add_argument("--ncei-ledger", type=Path, help="Recover ship and recorded hashes for historical NCEI files.")
    parser.add_argument("--survey-metadata", type=Path,
                        help="TSV with cruise, ship and optional sonar or documented version_role.")


def read_products(roots: list[Path]) -> tuple[pd.DataFrame, pd.DataFrame]:
    cruise_parts, file_parts = [], []
    seen = set()
    for root in reversed(roots):
        cruises = pd.read_parquet(root / "cruises.parquet", columns=["cruise", "status", "n_cells"])
        cruises = cruises.loc[~cruises.cruise.isin(seen)]
        seen.update(cruises.cruise)
        with pq.ParquetFile(root / "files.parquet") as parquet:
            columns = [column for column in FILE_COLUMNS if column in parquet.schema_arrow.names]
            files = parquet.read(columns=columns).to_pandas()
        cruise_parts.append(cruises)
        file_parts.append(files.loc[files.cruise.isin(cruises.cruise)])
    files = pd.concat(file_parts, ignore_index=True).reindex(columns=FILE_COLUMNS)
    return files, pd.concat(cruise_parts, ignore_index=True)


def add_historical_ncei_metadata(files: pd.DataFrame, ledger: Path) -> None:
    pending = files.archive.eq("ncei") & (files.ship.isna() | files.sha256.isna())
    if not pending.any():
        return
    records = ncei_records(ledger, set(files.loc[pending, "cruise"]))
    pending_rows = files.loc[pending].groupby("cruise", sort=False)
    for cruise, group in records.groupby("survey_id", sort=False):
        ship, index = platform_index(group, cruise)
        for row in pending_rows.get_group(cruise).itertuples():
            files.at[row.Index, "ship"] = row.ship if pd.notna(row.ship) else ship
            parts = Path(row.source_path).parts
            if pd.notna(row.sha256) or cruise not in parts:
                continue
            tail = parts[parts.index(cruise) + 1:]
            record = platform_record(index, tail) if tail else None
            if record and record.bytes == row.raw_bytes:
                files.at[row.Index, "sha256"] = record.sha256


def ship_key(value: str) -> str:
    name = re.sub(r"^(?:r[ /]?v|r[ /]?r[ /]?s|fs)\s+", "", value.strip().casefold())
    return re.sub(r"[^a-z0-9]", "", name)



def file_time_intervals(row):
    available = getattr(row, "ping_intervals_us", None)
    if pd.api.types.is_list_like(available):
        return available
    start, end = row.ping_time_start_us, row.ping_time_end_us
    if pd.notna(start) and pd.notna(end) and 0 <= end - start <= MAX_LEGACY_SPAN_US:
        return [(start, end)]
    return []

def edges(files: pd.DataFrame):
    """Yield cruise pairs with identical file bytes or overlapping ship/sonar intervals."""
    identity = ["sha256", "raw_bytes"]
    digests = files.dropna(subset=identity)
    duplicates = digests.loc[digests.duplicated(identity, keep=False)]
    for _, rows in duplicates.groupby(identity, sort=False):
        cruises = rows[["cruise", "archive"]].drop_duplicates().itertuples(index=False)
        for left, right in combinations(cruises, 2):
            if left.archive != right.archive:
                yield left.cruise, right.cruise, "identical_sha256_and_bytes"

    available = files.dropna(subset=["ship", "sonar"])
    available = available.assign(ship=available.ship.map(ship_key), sonar=available.sonar.str.casefold())
    for _, rows in available.groupby(["ship", "sonar"], sort=False):
        if rows.archive.nunique() < 2:
            continue
        intervals = []
        for (cruise, archive), lines in rows.groupby(["cruise", "archive"], sort=False):
            merged = interval_union([tuple(span) for line in lines.itertuples() for span in file_time_intervals(line)])
            intervals.extend((start, end, cruise, archive) for start, end in merged)
        active = []
        for start, end, cruise, archive in sorted(intervals):
            active = [line for line in active if line[0] >= start]
            for _, other, other_archive in active:
                if other_archive != archive:
                    yield cruise, other, "same_ship_sonar_and_overlapping_pings"
            active.append((end, cruise, archive))


def group_surveys(files: pd.DataFrame, cruises: pd.DataFrame) -> pd.DataFrame:
    """Select one decoded version per connected cross-archive survey group."""
    cruises = cruises.set_index("cruise", verify_integrity=True).sort_index()
    eligible = cruises.index[cruises.status.eq("completed") & cruises.n_cells.gt(0)]
    decoded = files.loc[files.cruise.isin(eligible) & files.status.eq("ok")]
    usable = decoded.loc[decoded.n_selected.gt(0)]
    archive_by_cruise = files.drop_duplicates("cruise").set_index("cruise").archive
    ranks = usable.assign(rank=usable.version_role.map(ROLE_PRIORITY).fillna(-1)).groupby("cruise")["rank"].max()
    evidence = defaultdict(set)
    neighbors = defaultdict(set)
    for left, right, basis in edges(decoded):
        for cruise, other in ((left, right), (right, left)):
            neighbors[cruise].add(other)
            evidence[cruise].add(basis)

    rows = []
    visited = set()
    for cruise in cruises.index:
        if cruise in visited:
            continue
        members = {cruise}
        pending = [cruise]
        while pending:
            new = neighbors[pending.pop()] - members
            members.update(new)
            pending.extend(new)
        visited.update(members)
        candidates = members.intersection(eligible)
        winner = min(candidates, key=lambda member: (
            -ranks.get(member, -1), -cruises.at[member, "n_cells"], member,
        ), default=None)
        for member in sorted(members):
            rows.append((archive_by_cruise.get(member, archive_of(member)), member, cruise,
                         sorted(evidence[member]), sorted(neighbors[member]), member == winner,
                         "only_decoded_version" if winner == member and len(members) == 1 else
                         "preferred_version" if winner == member else
                         "alternate_version" if winner else "no_decoded_cells"))
    return pd.DataFrame(rows, columns=GROUP_COLUMNS).sort_values(["group_id", "cruise"])


def run(args) -> int:
    output = args.output.resolve()
    if output.exists() or any(output.is_relative_to(root.resolve()) for root in args.input_root):
        raise ValueError(f"write survey groups to a new path outside the decoded roots: {output}")
    files, cruises = read_products(args.input_root)
    for column in ("archive", "ship", "sonar", "sha256", "version_role"):
        files[column] = files[column].astype("string")
    files["archive"] = files.archive.fillna(files.cruise.map(archive_of))
    files["sonar"] = files.sonar.fillna(files.relpath.map(sonar_model)).fillna(files.mb_format.map(FORMAT_SONARS))
    if args.ncei_ledger:
        add_historical_ncei_metadata(files, args.ncei_ledger)
    if args.survey_metadata:
        metadata = pd.read_csv(args.survey_metadata, sep="\t", dtype=str).set_index("cruise", verify_integrity=True)
        for column in ("ship", "sonar", "version_role"):
            if column in metadata:
                # Explicit archive documentation can fill a field omitted from the original download ledger.
                value = files.cruise.map(metadata[column])
                if column == "version_role":
                    if not value.dropna().isin(ROLE_PRIORITY).all():
                        raise ValueError(f"unknown version_role in {args.survey_metadata}")
                    use = value.map(ROLE_PRIORITY).gt(files.version_role.map(ROLE_PRIORITY).fillna(-1))
                    files[column] = files[column].mask(use, value)
                else:
                    files[column] = files[column].fillna(value)
    groups = group_surveys(files, cruises)
    atomic_write_parquet(groups, output)
    print(f"{len(groups):,} cruises; {groups.group_id.nunique():,} survey groups; {groups.adopted.sum():,} adopted")
    return 0
