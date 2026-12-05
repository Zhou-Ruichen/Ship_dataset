"""Load reviewed ping identities and reproduce the frozen beam sensitivity keys."""

from __future__ import annotations

from pathlib import Path
import json

import pandas as pd
import pyarrow.parquet as pq

from _common.file_io import atomic_write_parquet

from .selection import PING_ID
from .sources import HISTORICAL, ROOT

REVISION = ROOT / "ncei/derived/processing_revision_20261025/swath"
REVIEW_SOURCES = json.loads((Path(__file__).with_name("config") / "frozen_review_sources.json").read_text())
REVIEWS = tuple(REVISION / name for name in REVIEW_SOURCES["ping_reviews"])
EXCLUSION_TABLE = "excluded_pings.parquet"
SENSITIVITY_TABLE = "hnro14rr_sensitivity_beams.parquet"
PING_KEYS = ["filekey", *PING_ID]
DIAGNOSIS = HISTORICAL / REVIEW_SOURCES["beam_sensitivity"]["diagnosis"]


def write_default(path: Path, revision_root: Path = REVISION) -> None:
    reviews = [revision_root / review.relative_to(REVISION) for review in REVIEWS]
    frames = [pd.read_parquet(review, columns=PING_KEYS, filters=[
        ("source_navigation_invalid_confirmed", "=", True),
    ]) for review in reviews]
    atomic_write_parquet(pd.concat(frames, ignore_index=True).sort_values(PING_KEYS), path)


def load(path: Path | None) -> dict[str, set[tuple[int, int, int]]]:
    if path is None:
        return {}
    rows = (pd.read_csv(path, sep="\t", usecols=PING_KEYS, dtype={"filekey": str})
            if path.suffix == ".tsv" else pd.read_parquet(path, columns=PING_KEYS))
    if rows.isna().any().any() or rows.duplicated().any():
        raise ValueError(f"missing or duplicate ping identities: {path}")
    return {key: set(group[PING_ID].itertuples(index=False, name=None))
            for key, group in rows.groupby("filekey")}


def write_sensitivity(path: Path, historical_root: Path = HISTORICAL) -> None:
    """Translate the declared beam diagnosis without widening it to whole pings."""
    columns = ["staging_stem", "staging_row", "file_ordinal", "time_us", "ping_number", "beam_index"]
    diagnosis = pd.read_parquet(historical_root / DIAGNOSIS.relative_to(HISTORICAL), columns=columns).rename(columns={"staging_stem": "filekey"})
    frames = []
    sensitivity = REVIEW_SOURCES["beam_sensitivity"]
    for key, group in diagnosis.groupby("filekey", sort=False):
        staging = historical_root / sensitivity["staging"] / f"{key}.parquet"
        table = pq.read_table(staging, columns=["file_ordinal", "time_us", "point_index_in_file"])
        beams = table.take(group.staging_row.to_numpy()).to_pandas()
        ping, beam = divmod(beams.point_index_in_file.to_numpy(), sensitivity["beams_per_ping"])
        expected = group[["file_ordinal", "time_us", "ping_number", "beam_index"]].to_numpy()
        actual = beams.assign(ping_number=ping + 1, beam_index=beam)[
            ["file_ordinal", "time_us", "ping_number", "beam_index"]
        ].to_numpy()
        if (actual != expected).any() or (beams.point_index_in_file.to_numpy() != group.staging_row).any():
            raise ValueError(f"reviewed beam diagnosis does not match staging: {key}")
        frames.append(group.assign(ping_navigation_record_index=ping).rename(columns={
            "time_us": "epoch_us", "ping_number": "native_ping_counter",
        })[[*PING_KEYS, "beam_index"]])
    atomic_write_parquet(pd.concat(frames, ignore_index=True).sort_values([*PING_KEYS, "beam_index"]), path)
