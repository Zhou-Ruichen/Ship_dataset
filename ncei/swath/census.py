"""Summarize discovered file formats without decoding source soundings."""

from __future__ import annotations

from .sources import UNSUPPORTED_REASONS, Source


def census_rows(cruise: str, inputs: list[Source]) -> list[dict]:
    if not inputs:
        return [{"cruise": cruise, "mb_format": None, "supported": False,
                 "status": "no_source_files", "n_files": 0, "raw_bytes": 0,
                 "unsupported_reason": None, "format_correction": None}]
    groups = {}
    for source in inputs:
        correction = (source.format_note if source.format_note.startswith("SeaBeam SB2100RW record label") else None)
        counts = groups.setdefault((source.mb_format, source.supported, correction), [0, 0])
        counts[0] += 1
        counts[1] += source.bytes
    return [
        {"cruise": cruise, "mb_format": fmt, "supported": supported,
         "status": "supported" if supported else "unsupported", "n_files": n, "raw_bytes": size,
         "format_correction": correction,
         "unsupported_reason": None if supported else UNSUPPORTED_REASONS.get(
             fmt, "unidentified format" if fmt is None else "format not enabled")}
        for (fmt, supported, correction), (n, size) in groups.items()
    ]
