"""Apply reviewed file dispositions and format overrides by manifest identity."""

from dataclasses import replace
import json
from pathlib import Path

import pandas as pd

from _common.io_manifest import sha256_file

from .sources import SUPPORTED_FORMATS, Source

TABLES = {"file_dispositions": "disposition", "format_overrides": "mb_format", "beam_edits": "par"}
KEYS = ["cruise", "filekey"]


def load_profile(path: Path) -> dict:
    """Resolve the small processing profile relative to its own directory."""
    profile = json.loads(path.read_text())
    allowed = {*TABLES, "exclude_pings", "navigation_window_seconds", "navigation_position_tolerance_km"}
    if unknown := profile.keys() - allowed:
        raise ValueError(f"unknown processing configuration fields: {sorted(unknown)}")
    for key in {*TABLES, "exclude_pings"} & profile.keys():
        profile[key] = (path.parent / profile[key]).resolve()
    return profile


def reviewed_edits(path: Path) -> dict:
    """Resolve standard PAR/ESF sidecars and check the indexed edit content."""
    rows = pd.read_csv(path, sep="\t", dtype=str, keep_default_na=False)
    required = [*KEYS, "par", "esf", "sha256", "reason"]
    if rows[required].eq("").any().any() or rows.duplicated(KEYS).any():
        raise ValueError(f"blank fields or duplicate file identities: {path}")
    result = {}
    for row in rows.itertuples(index=False):
        par, esf = (path.parent / row.par).resolve(), (path.parent / row.esf).resolve()
        parameters = dict(fields for line in par.read_text().splitlines()
                          if len(fields := line.split(maxsplit=1)) == 2
                          and fields[0] in {"EDITSAVEMODE", "EDITSAVEFILE"})
        if parameters.get("EDITSAVEMODE") != "1" or parameters.get("EDITSAVEFILE") != esf.name:
            raise ValueError(f"PAR must enable its indexed ESF: {par}")
        if sha256_file(esf) != row.sha256:
            raise ValueError(f"ESF SHA-256 differs from the index: {esf}")
        result[(row.cruise, row.filekey)] = esf
    return result


def load(paths: dict[str, Path]) -> tuple[dict, dict]:
    tables, inputs = {}, {}
    for kind, path in paths.items():
        if kind == "beam_edits":
            tables[kind] = reviewed_edits(path)
            inputs[kind] = {"path": str(path), "sha256": sha256_file(path)}
            continue
        value = TABLES[kind]
        fields = [*KEYS, value, "reason"]
        rows = pd.read_csv(path, sep="\t", usecols=fields, dtype=str, keep_default_na=False)
        if rows.apply(lambda col: col.str.strip().eq("")).any().any() or rows.duplicated(KEYS).any():
            raise ValueError(f"blank fields or duplicate file identities: {path}")
        if kind == "file_dispositions" and not rows.disposition.str.startswith("excluded").all():
            raise ValueError(f"expected excluded dispositions: {path}")
        if kind == "format_overrides":
            rows[value] = rows[value].astype(int)
            if not rows[value].isin(SUPPORTED_FORMATS).all():
                raise ValueError(f"format override must specify a supported MB format: {path}")
        tables[kind] = rows.set_index(KEYS)[[value, "reason"]].to_dict("index")
        inputs[kind] = {"path": str(path), "sha256": sha256_file(path)}
    return tables, inputs


def apply(inputs: list[Source], tables: dict) -> list[Source]:
    dispositions = tables.get("file_dispositions", {})
    overrides = tables.get("format_overrides", {})
    result = []
    for source in inputs:
        key = (source.cruise, source.filekey)
        if row := overrides.get(key):
            source = replace(source, mb_format=row["mb_format"], format_override_reason=row["reason"],
                             format_note=f"explicit MB{row['mb_format']}: {row['reason']}")
        if row := dispositions.get(key):
            source = replace(source, disposition=row["disposition"], disposition_reason=row["reason"])
        if esf := tables.get("beam_edits", {}).get(key):
            source = replace(source, reviewed_esf=esf)
        result.append(source)
    return result
