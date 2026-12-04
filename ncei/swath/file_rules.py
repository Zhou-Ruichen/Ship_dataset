"""Apply reviewed file dispositions and format overrides by manifest identity."""

from dataclasses import replace
from pathlib import Path

import pandas as pd

from _common.io_manifest import sha256_file

from .sources import SUPPORTED_FORMATS, Source

TABLES = {"file_dispositions": "disposition", "format_overrides": "mb_format"}
KEYS = ["cruise", "filekey"]


def load(paths: dict[str, Path]) -> tuple[dict, dict]:
    tables, inputs = {}, {}
    for kind, path in paths.items():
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
        result.append(source)
    return result
