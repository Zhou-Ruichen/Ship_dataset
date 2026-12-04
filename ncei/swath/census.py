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
        status = source.disposition or ("supported" if source.supported else "unsupported")
        reason = source.disposition_reason
        if status == "unsupported":
            reason = UNSUPPORTED_REASONS.get(source.mb_format, source.format_note if source.mb_format is None
                                             else "format not enabled")
        counts = groups.setdefault((source.mb_format, status, correction, reason), [0, 0])
        counts[0] += 1
        counts[1] += source.bytes
    return [
        {"cruise": cruise, "mb_format": fmt, "supported": status == "supported",
         "status": status, "n_files": n, "raw_bytes": size, "format_correction": correction,
         "unsupported_reason": reason}
        for (fmt, status, correction, reason), (n, size) in groups.items()
    ]
