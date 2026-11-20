"""Parse JAMSTEC DAT files and write standardized point tables."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from ._paths import PROJECT_ROOT

ROOT_DIR = PROJECT_ROOT


RAW_DIR = ROOT_DIR / "raw" / "dat_by_subzip"


LAYOUT_3COL = "lon_lat_depth_3col"


LAYOUT_6COL = "date_time_sonar_lon_lat_depth_6col"


POINT_SCHEMA = pa.schema([
    ("file_id", pa.string()),
    ("point_index_in_file", pa.int64()),
    ("lon_raw", pa.float64()),
    ("lat_raw", pa.float64()),
    ("lon", pa.float64()),
    ("lat", pa.float64()),
    ("depth_m_positive_down", pa.float64()),
    ("elev_m", pa.float64()),
    ("date_raw", pa.string()),
    ("time_raw", pa.string()),
    ("sonar_idx", pa.int64()),
])


def _normalize_lon(lon_raw: np.ndarray) -> np.ndarray:
    """Convert longitude to [-180, 180)."""
    return ((lon_raw + 180.0) % 360.0) - 180.0


def parse_chunk(
    lines: list[str],
    file_id: str,
    data_layout: str,
    lon_col: int,
    lat_col: int,
    depth_col: int,
    date_col: Optional[int],
    time_col: Optional[int],
    sonar_idx_col: Optional[int],
    start_index: int,
) -> pd.DataFrame:
    """Parse a list of text lines into a DataFrame with POINT_SCHEMA columns."""
    n = len(lines)
    if n == 0:
        return pd.DataFrame(columns=[
            "file_id", "point_index_in_file",
            "lon_raw", "lat_raw", "lon", "lat",
            "depth_m_positive_down", "elev_m",
            "date_raw", "time_raw", "sonar_idx",
        ])

    # Pre-allocate arrays
    lon_raw = np.empty(n, dtype=np.float64)
    lat_raw = np.empty(n, dtype=np.float64)
    depth = np.empty(n, dtype=np.float64)
    date_raw = np.full(n, np.nan, dtype=object)
    time_raw = np.full(n, np.nan, dtype=object)
    sonar_idx = np.full(n, -1, dtype=np.int64)

    has_6col = (data_layout == LAYOUT_6COL)

    for i, line in enumerate(lines):
        parts = line.split()
        if len(parts) < 3:
            continue
        try:
            lon_raw[i] = float(parts[lon_col])
            lat_raw[i] = float(parts[lat_col])
            depth[i] = float(parts[depth_col])
            if has_6col:
                date_raw[i] = parts[date_col] if date_col is not None else None
                time_raw[i] = parts[time_col] if time_col is not None else None
                sonar_idx[i] = int(float(parts[sonar_idx_col])) if sonar_idx_col is not None else -1
        except (ValueError, IndexError):
            continue

    lon = _normalize_lon(lon_raw)
    elev = -depth

    df = pd.DataFrame({
        "file_id": file_id,
        "point_index_in_file": np.arange(start_index, start_index + n, dtype=np.int64),
        "lon_raw": lon_raw,
        "lat_raw": lat_raw,
        "lon": lon,
        "lat": lat_raw,
        "depth_m_positive_down": depth,
        "elev_m": elev,
        "date_raw": date_raw if has_6col else None,
        "time_raw": time_raw if has_6col else None,
        "sonar_idx": sonar_idx if has_6col else None,
    })

    return df


def process_file(
    row: pd.Series,
    output_dir: Path,
    chunk_size: int,
    overwrite: bool,
    dry_run: bool,
    logger: logging.Logger,
) -> dict:
    """Process one .dat file into Parquet point table.

    Returns manifest entry dict.
    """
    file_id = row["file_id"]
    relative_path = row["relative_path"]
    data_layout = row["data_layout"]
    line_count_expected = row["line_count"]

    lon_col = int(row["lon_col"])
    lat_col = int(row["lat_col"])
    depth_col = int(row["depth_col"])
    date_col = int(row["date_col"]) if pd.notna(row["date_col"]) else None
    time_col = int(row["time_col"]) if pd.notna(row["time_col"]) else None
    sonar_idx_col = int(row["sonar_idx_col"]) if pd.notna(row["sonar_idx_col"]) else None

    full_path = RAW_DIR / relative_path

    # Flatten file_id to a safe filename: replace :: and / with __, drop .dat extension
    safe_name = file_id.replace("::", "__").replace("/", "__")
    if safe_name.endswith(".dat"):
        safe_name = safe_name[:-4]
    out_filename = safe_name + ".parquet"
    out_path = output_dir / out_filename

    # Skip if exists and not overwrite
    if not overwrite and out_path.exists():
        logger.info(f"  Skip (exists): {out_filename}")
        return {
            "file_id": file_id,
            "input_relative_path": relative_path,
            "output_relative_path": str(out_path.relative_to(ROOT_DIR)),
            "data_layout": data_layout,
            "rows_expected_from_manifest": line_count_expected,
            "rows_written": -1,  # skipped
            "lon_raw_min": None, "lon_raw_max": None,
            "lon_min": None, "lon_max": None,
            "lat_min": None, "lat_max": None,
            "depth_min": None, "depth_max": None,
            "elev_min": None, "elev_max": None,
            "has_date_time_sonar": data_layout == LAYOUT_6COL,
            "status": "skipped_exists",
            "notes": "output file already exists",
        }

    if dry_run:
        logger.info(f"  [DRY RUN] Would process: {relative_path} ({line_count_expected} lines)")
        return {
            "file_id": file_id,
            "input_relative_path": relative_path,
            "output_relative_path": str(out_path.relative_to(ROOT_DIR)),
            "data_layout": data_layout,
            "rows_expected_from_manifest": line_count_expected,
            "rows_written": 0,
            "lon_raw_min": None, "lon_raw_max": None,
            "lon_min": None, "lon_max": None,
            "lat_min": None, "lat_max": None,
            "depth_min": None, "depth_max": None,
            "elev_min": None, "elev_max": None,
            "has_date_time_sonar": data_layout == LAYOUT_6COL,
            "status": "dry_run",
            "notes": "",
        }

    if not full_path.exists():
        return {
            "file_id": file_id,
            "input_relative_path": relative_path,
            "output_relative_path": "",
            "data_layout": data_layout,
            "rows_expected_from_manifest": line_count_expected,
            "rows_written": 0,
            "lon_raw_min": None, "lon_raw_max": None,
            "lon_min": None, "lon_max": None,
            "lat_min": None, "lat_max": None,
            "depth_min": None, "depth_max": None,
            "elev_min": None, "elev_max": None,
            "has_date_time_sonar": data_layout == LAYOUT_6COL,
            "status": "error",
            "notes": f"source file not found: {full_path}",
        }

    logger.info(f"  Processing: {relative_path} ({line_count_expected} lines, {data_layout})")

    # Track stats
    total_rows = 0
    all_lon_raw = []
    all_lon = []
    all_lat = []
    all_depth = []
    all_elev = []

    tmp_path = out_path.with_suffix(".parquet.tmp")
    output_dir.mkdir(parents=True, exist_ok=True)

    writer = None
    point_index = 0

    try:
        with open(full_path, "r", encoding="utf-8", errors="replace") as f:
            chunk_lines = []
            for line in f:
                line = line.strip()
                if not line:
                    continue
                chunk_lines.append(line)

                if len(chunk_lines) >= chunk_size:
                    df_chunk = parse_chunk(
                        chunk_lines, file_id, data_layout,
                        lon_col, lat_col, depth_col,
                        date_col, time_col, sonar_idx_col,
                        point_index,
                    )
                    chunk_lines = []

                    if len(df_chunk) > 0:
                        # Accumulate stats
                        all_lon_raw.extend([df_chunk["lon_raw"].min(), df_chunk["lon_raw"].max()])
                        all_lon.extend([df_chunk["lon"].min(), df_chunk["lon"].max()])
                        all_lat.extend([df_chunk["lat"].min(), df_chunk["lat"].max()])
                        all_depth.extend([df_chunk["depth_m_positive_down"].min(), df_chunk["depth_m_positive_down"].max()])
                        all_elev.extend([df_chunk["elev_m"].min(), df_chunk["elev_m"].max()])

                        table = pa.Table.from_pandas(df_chunk, schema=POINT_SCHEMA, preserve_index=False)
                        if writer is None:
                            writer = pq.ParquetWriter(str(tmp_path), POINT_SCHEMA)
                        writer.write_table(table)
                        total_rows += len(df_chunk)
                    point_index += len(chunk_lines) if len(chunk_lines) == 0 else chunk_size

            # Flush remaining lines
            if chunk_lines:
                df_chunk = parse_chunk(
                    chunk_lines, file_id, data_layout,
                    lon_col, lat_col, depth_col,
                    date_col, time_col, sonar_idx_col,
                    point_index,
                )
                if len(df_chunk) > 0:
                    all_lon_raw.extend([df_chunk["lon_raw"].min(), df_chunk["lon_raw"].max()])
                    all_lon.extend([df_chunk["lon"].min(), df_chunk["lon"].max()])
                    all_lat.extend([df_chunk["lat"].min(), df_chunk["lat"].max()])
                    all_depth.extend([df_chunk["depth_m_positive_down"].min(), df_chunk["depth_m_positive_down"].max()])
                    all_elev.extend([df_chunk["elev_m"].min(), df_chunk["elev_m"].max()])

                    table = pa.Table.from_pandas(df_chunk, schema=POINT_SCHEMA, preserve_index=False)
                    if writer is None:
                        writer = pq.ParquetWriter(str(tmp_path), POINT_SCHEMA)
                    writer.write_table(table)
                    total_rows += len(df_chunk)

        if writer is not None:
            writer.close()

        if total_rows == 0:
            # Empty result, remove tmp
            if tmp_path.exists():
                tmp_path.unlink()
            logger.warning(f"  No rows extracted from {relative_path}")
            return {
                "file_id": file_id,
                "input_relative_path": relative_path,
                "output_relative_path": "",
                "data_layout": data_layout,
                "rows_expected_from_manifest": line_count_expected,
                "rows_written": 0,
                "lon_raw_min": None, "lon_raw_max": None,
                "lon_min": None, "lon_max": None,
                "lat_min": None, "lat_max": None,
                "depth_min": None, "depth_max": None,
                "elev_min": None, "elev_max": None,
                "has_date_time_sonar": data_layout == LAYOUT_6COL,
                "status": "empty_output",
                "notes": "no rows extracted",
            }

        # Atomic rename
        os.replace(tmp_path, out_path)

        out_rel = str(out_path.relative_to(ROOT_DIR))

        logger.info(f"    -> {out_filename}: {total_rows:,} rows")

        return {
            "file_id": file_id,
            "input_relative_path": relative_path,
            "output_relative_path": out_rel,
            "data_layout": data_layout,
            "rows_expected_from_manifest": line_count_expected,
            "rows_written": total_rows,
            "lon_raw_min": min(all_lon_raw) if all_lon_raw else None,
            "lon_raw_max": max(all_lon_raw) if all_lon_raw else None,
            "lon_min": min(all_lon) if all_lon else None,
            "lon_max": max(all_lon) if all_lon else None,
            "lat_min": min(all_lat) if all_lat else None,
            "lat_max": max(all_lat) if all_lat else None,
            "depth_min": min(all_depth) if all_depth else None,
            "depth_max": max(all_depth) if all_depth else None,
            "elev_min": min(all_elev) if all_elev else None,
            "elev_max": max(all_elev) if all_elev else None,
            "has_date_time_sonar": data_layout == LAYOUT_6COL,
            "status": "ok",
            "notes": "",
        }

    except Exception as e:
        # Clean up tmp
        if tmp_path.exists():
            tmp_path.unlink()
        if writer is not None:
            try:
                writer.close()
            except Exception:
                pass
        logger.error(f"  ERROR processing {relative_path}: {e}")
        return {
            "file_id": file_id,
            "input_relative_path": relative_path,
            "output_relative_path": "",
            "data_layout": data_layout,
            "rows_expected_from_manifest": line_count_expected,
            "rows_written": total_rows,
            "lon_raw_min": None, "lon_raw_max": None,
            "lon_min": None, "lon_max": None,
            "lat_min": None, "lat_max": None,
            "depth_min": None, "depth_max": None,
            "elev_min": None, "elev_max": None,
            "has_date_time_sonar": data_layout == LAYOUT_6COL,
            "status": "error",
            "notes": str(e),
        }
