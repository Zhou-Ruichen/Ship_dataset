"""Inspect the structure and coordinate ranges of JAMSTEC DAT files."""

from __future__ import annotations

import logging

OK_STATUSES = {
    "ok_xyz_3col",
    "ok_xyz_6col_time_sonar_lonlatdepth",
}


NON_OK_STATUSES = {
    "non_xyz_column_count",
    "invalid_lonlat_range",
    "negative_depth_unexpected",
    "zero_or_empty_file",
    "unreadable",
    "parse_error",
    "unknown",
    "bad_subzip",
}


LAYOUT_3COL = "lon_lat_depth_3col"


LAYOUT_6COL = "date_time_sonar_lon_lat_depth_6col"


LAYOUT_UNKNOWN = "unknown_or_non_bathymetry"


LON_MIN, LON_MAX = -180.0, 180.0


LON_ALT_MIN, LON_ALT_MAX = 0.0, 360.0


LAT_MIN, LAT_MAX = -90.0, 90.0


DEPTH_BOUND = 12000.0


FIRST_LINES_N = 5


def _lon_ok(v_min: float, v_max: float) -> bool:
    if LON_MIN <= v_min <= LON_MAX and LON_MIN <= v_max <= LON_MAX:
        return True
    if LON_ALT_MIN <= v_min <= LON_ALT_MAX and LON_ALT_MIN <= v_max <= LON_ALT_MAX:
        return True
    return False


def _lat_ok(v_min: float, v_max: float) -> bool:
    return LAT_MIN <= v_min <= LAT_MAX and LAT_MIN <= v_max <= LAT_MAX


def _depth_range_ok(v_min: float, v_max: float) -> bool:
    return v_min >= -DEPTH_BOUND and v_max <= DEPTH_BOUND


def _classify_depth_sign(v_min: float, v_max: float) -> str:
    if v_max < 0:
        return "negative"
    if v_min >= 0:
        return "positive"
    return "mixed"


def audit_dat_file(
    full_path: str,
    logger: logging.Logger,
) -> dict:
    """
    Returns dict with keys:
        line_count, col_count, is_ascii, has_header,
        lon_min, lon_max, lat_min, lat_max, depth_min, depth_max,
        depth_sign, status, notes, first_lines, used_for_points,
        data_layout, lon_col, lat_col, depth_col,
        date_col, time_col, sonar_idx_col
    """
    line_count = 0
    col_count = None
    is_ascii = True
    has_header = False
    lon_min = lon_max = None
    lat_min = lat_max = None
    depth_min = depth_max = None
    depth_sign = "positive"
    status = "unknown"
    data_layout = LAYOUT_UNKNOWN
    lon_col = lat_col = depth_col = None
    date_col = time_col = sonar_idx_col = None
    notes = []
    first_lines_buf = []

    try:
        with open(full_path, "r", encoding="utf-8", errors="replace") as f:
            first_line = f.readline()
            if not first_line:
                return _result(
                    0, 0, True, False, None, None, None, None, None, None,
                    "empty", "zero_or_empty_file", "empty file", [],
                )

            try:
                first_line.encode("ascii")
            except UnicodeEncodeError:
                is_ascii = False

            first_lines_buf.append(first_line.rstrip())

            parts = first_line.strip().split()
            if not parts:
                return _result(
                    0, 0, is_ascii, False, None, None, None, None, None, None,
                    "empty", "zero_or_empty_file", "blank first line", first_lines_buf,
                )

            try:
                float(parts[0])
            except ValueError:
                has_header = True
                line_count = 1
                second = f.readline()
                if second.strip():
                    first_lines_buf.append(second.rstrip())
                    parts = second.strip().split()
                    line_count = 2
                else:
                    return _result(
                        1, len(parts), is_ascii, True,
                        None, None, None, None, None, None,
                        "unknown", "parse_error", "header but no data", first_lines_buf,
                    )

            col_count = len(parts)

            if col_count < 3:
                for _ in range(FIRST_LINES_N - len(first_lines_buf)):
                    ln = f.readline()
                    if ln:
                        first_lines_buf.append(ln.rstrip())
                notes.append(f"col_count={col_count}, expected>=3")
                return _result(
                    line_count, col_count, is_ascii, has_header,
                    None, None, None, None, None, None,
                    "unknown", "non_xyz_column_count",
                    "; ".join(notes), first_lines_buf,
                )

            # Collect column values.
            # Always collect cols 0,1,2.  If 6+ cols, also collect cols 3,4,5.
            c1_vals, c2_vals, c3_vals = [], [], []
            c4_vals, c5_vals, c6_vals = [], [], []

            def _parse_cols(p):
                try:
                    c1_vals.append(float(p[0]))
                    c2_vals.append(float(p[1]))
                    c3_vals.append(float(p[2]))
                except (ValueError, IndexError):
                    return False
                if len(p) >= 6:
                    try:
                        c4_vals.append(float(p[3]))
                        c5_vals.append(float(p[4]))
                        c6_vals.append(float(p[5]))
                    except (ValueError, IndexError):
                        pass
                return True

            _parse_cols(parts)
            line_count = line_count if has_header else 1

            for raw_line in f:
                stripped = raw_line.strip()
                if not stripped:
                    continue
                line_count += 1
                if len(first_lines_buf) < FIRST_LINES_N:
                    first_lines_buf.append(stripped)
                p = stripped.split()
                _parse_cols(p)

            if not c1_vals:
                return _result(
                    line_count, col_count, is_ascii, has_header,
                    None, None, None, None, None, None,
                    "empty", "zero_or_empty_file", "no parseable numeric lines",
                    first_lines_buf,
                )

            c1_min, c1_max = min(c1_vals), max(c1_vals)
            c2_min, c2_max = min(c2_vals), max(c2_vals)
            c3_min, c3_max = min(c3_vals), max(c3_vals)

            if len(first_lines_buf) > FIRST_LINES_N:
                first_lines_buf = first_lines_buf[:FIRST_LINES_N]

            # --- Classification ---
            # Step 1: check if cols 0,1,2 are lon/lat/depth
            lon_ok_123 = _lon_ok(c1_min, c1_max)
            lat_ok_123 = _lat_ok(c2_min, c2_max)
            depth_ok_123 = _depth_range_ok(c3_min, c3_max)

            if lon_ok_123 and lat_ok_123 and depth_ok_123:
                # Cols 0,1,2 are lon/lat/depth
                lon_min, lon_max = c1_min, c1_max
                lat_min, lat_max = c2_min, c2_max
                depth_min, depth_max = c3_min, c3_max
                lon_col, lat_col, depth_col = 0, 1, 2
                data_layout = LAYOUT_3COL
                depth_sign = _classify_depth_sign(c3_min, c3_max)

                if depth_sign == "negative":
                    status = "negative_depth_unexpected"
                    notes.append(f"depth range [{c3_min:.2f},{c3_max:.2f}] all negative")
                else:
                    status = "ok_xyz_3col"
                    if col_count != 3:
                        notes.append(f"{col_count} columns, cols 0-2 are lon/lat/depth")

            elif col_count >= 6 and c4_vals:
                # Step 2: check if cols 3,4,5 are lon/lat/depth
                c4_min, c4_max = min(c4_vals), max(c4_vals)
                c5_min, c5_max = min(c5_vals), max(c5_vals)
                c6_min, c6_max = min(c6_vals), max(c6_vals)

                lon_ok_456 = _lon_ok(c4_min, c4_max)
                lat_ok_456 = _lat_ok(c5_min, c5_max)
                depth_ok_456 = _depth_range_ok(c6_min, c6_max)

                if lon_ok_456 and lat_ok_456 and depth_ok_456:
                    lon_min, lon_max = c4_min, c4_max
                    lat_min, lat_max = c5_min, c5_max
                    depth_min, depth_max = c6_min, c6_max
                    lon_col, lat_col, depth_col = 3, 4, 5
                    date_col, time_col, sonar_idx_col = 0, 1, 2
                    data_layout = LAYOUT_6COL
                    depth_sign = _classify_depth_sign(c6_min, c6_max)

                    if depth_sign == "negative":
                        status = "negative_depth_unexpected"
                        notes.append("6-col format but depth is negative")
                    else:
                        status = "ok_xyz_6col_time_sonar_lonlatdepth"
                else:
                    # Neither 0-2 nor 3-5 look like lon/lat/depth
                    lon_min, lon_max = c1_min, c1_max
                    lat_min, lat_max = c2_min, c2_max
                    depth_min, depth_max = c3_min, c3_max
                    depth_sign = _classify_depth_sign(c3_min, c3_max)
                    notes.append(
                        f"cols 0-2 range: [{c1_min:.2f},{c1_max:.2f}] "
                        f"[{c2_min:.2f},{c2_max:.2f}] [{c3_min:.2f},{c3_max:.2f}]; "
                        f"cols 3-5 range: [{c4_min:.2f},{c4_max:.2f}] "
                        f"[{c5_min:.2f},{c5_max:.2f}] [{c6_min:.2f},{c6_max:.2f}]"
                    )
                    status = "non_xyz_column_count"
                    notes.append(f"{col_count} columns; neither set matches lon/lat/depth")
            else:
                # Step 3: cols 0,1,2 fail and no 6-col fallback
                lon_min, lon_max = c1_min, c1_max
                lat_min, lat_max = c2_min, c2_max
                depth_min, depth_max = c3_min, c3_max
                depth_sign = _classify_depth_sign(c3_min, c3_max)
                notes.append(
                    f"col_range: c1=[{c1_min:.2f},{c1_max:.2f}] "
                    f"c2=[{c2_min:.2f},{c2_max:.2f}] "
                    f"c3=[{c3_min:.2f},{c3_max:.2f}]"
                )
                if not (lon_ok_123 and lat_ok_123):
                    status = "invalid_lonlat_range"
                    notes.append("col1/col2 outside lon/lat bounds")
                if not depth_ok_123:
                    status = "non_xyz_column_count"
                    notes.append("col3 outside expected depth bounds")

    except UnicodeDecodeError as e:
        logger.error(f"Encoding error reading {full_path}: {e}")
        return _result(
            0, 0, False, False, None, None, None, None, None, None,
            "error", "unreadable", str(e), [],
        )
    except Exception as e:
        logger.error(f"Failed to read {full_path}: {e}")
        return _result(
            0, 0, False, False, None, None, None, None, None, None,
            "error", "parse_error", str(e), [],
        )

    used = _compute_used_for_points(status, depth_sign)
    return {
        "line_count": line_count,
        "col_count": col_count or 0,
        "is_ascii": is_ascii,
        "has_header": has_header,
        "lon_min": lon_min, "lon_max": lon_max,
        "lat_min": lat_min, "lat_max": lat_max,
        "depth_min": depth_min, "depth_max": depth_max,
        "depth_sign": depth_sign,
        "status": status,
        "notes": "; ".join(notes) if notes else "",
        "first_lines": " | ".join(first_lines_buf),
        "used_for_points": used,
        "data_layout": data_layout,
        "lon_col": lon_col,
        "lat_col": lat_col,
        "depth_col": depth_col,
        "date_col": date_col,
        "time_col": time_col,
        "sonar_idx_col": sonar_idx_col,
    }


def _result(lc, cc, ascii_, hdr, lnmin, lnmax, ltmin, ltmax, dmin, dmax,
            dsign, status, notes, first_lines,
            data_layout=LAYOUT_UNKNOWN,
            lon_col=None, lat_col=None, depth_col=None,
            date_col=None, time_col=None, sonar_idx_col=None):
    used = _compute_used_for_points(status, dsign)
    return {
        "line_count": lc, "col_count": cc, "is_ascii": ascii_,
        "has_header": hdr,
        "lon_min": lnmin, "lon_max": lnmax,
        "lat_min": ltmin, "lat_max": ltmax,
        "depth_min": dmin, "depth_max": dmax,
        "depth_sign": dsign, "status": status,
        "notes": notes,
        "first_lines": " | ".join(first_lines) if first_lines else "",
        "used_for_points": used,
        "data_layout": data_layout,
        "lon_col": lon_col, "lat_col": lat_col, "depth_col": depth_col,
        "date_col": date_col, "time_col": time_col,
        "sonar_idx_col": sonar_idx_col,
    }


def _compute_used_for_points(status: str, depth_sign: str) -> bool:
    return status in OK_STATUSES and depth_sign == "positive"
