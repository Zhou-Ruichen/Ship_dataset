"""Detect temporal overlap between source formats in a cruise."""

from __future__ import annotations

from itertools import combinations

import numpy as np

DAY_US = 86_400_000_000



def ping_intervals(times: np.ndarray) -> list[list[int]]:
    """Record occupied ping intervals without bridging day-long gaps."""
    times = np.sort(times[times >= 0])
    if not len(times):
        return []
    breaks = np.flatnonzero(np.diff(times) >= DAY_US)
    return [[int(start), int(end)] for start, end in zip(
        times[np.r_[0, breaks + 1]], times[np.r_[breaks, len(times) - 1]],
    )]

def interval_union(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def interval_intersection(left: list[tuple[int, int]], right: list[tuple[int, int]]) -> list[tuple[int, int]]:
    overlap = []
    i = j = 0
    while i < len(left) and j < len(right):
        start, end = max(left[i][0], right[j][0]), min(left[i][1], right[j][1])
        if start <= end:
            overlap.append((start, end))
        if left[i][1] < right[j][1]:
            i += 1
        else:
            j += 1
    return interval_union(overlap)


def format_time_summary(rows: list[dict]) -> dict:
    usable = [row for row in rows if row["status"] == "ok"]
    formats = sorted({row["mb_format"] for row in usable})
    counts, intervals = [], {}
    for fmt in formats:
        group = [row for row in usable if row["mb_format"] == fmt]
        union = interval_union([(row["ping_time_start_us"], row["ping_time_end_us"]) for row in group
                                if row["ping_time_start_us"] is not None])
        intervals[fmt] = union
        counts.append({"mb_format": fmt, "n_files": len(group), "n_beams": sum(row["n_rows"] for row in group),
                       "intervals_us": [list(interval) for interval in union]})
    overlaps = []
    for left, right in combinations(formats, 2):
        union = interval_intersection(intervals[left], intervals[right])
        if union:
            overlaps.append({"left_format": left, "right_format": right, "intervals_us": [list(x) for x in union],
                             "overlap_us": sum(end - start for start, end in union)})
    return {"formats": formats, "format_counts": counts, "format_overlaps": overlaps,
            "format_overlap_us": sum(row["overlap_us"] for row in overlaps)}
