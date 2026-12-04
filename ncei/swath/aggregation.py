"""Aggregate selected soundings with the shared 1-arcmin implementation."""

from __future__ import annotations

from contextlib import ExitStack
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from _common.file_io import atomic_write_parquet
from _common.cells import compute_bins
from ncei.trackline.file_cells import _encode_cell_key, aggregate_points, attach_constant_cols

from . import cross_track

TARGET_PARTITION_ROWS = 40_000_000
AGG_SCHEMA = pa.schema([
    ("lon", pa.float64()), ("lat", pa.float64()), ("depth_m_positive_down", pa.float64()),
    ("point_check_pass_basic", pa.bool_()),
])
QUARTILE_COLUMNS = ["q25_depth_m", "q75_depth_m"]
PING_TIME_COLUMNS = ["ping_time_start_us", "ping_time_end_us"]
MBLIST_CRASH_FLAG = "has_mblist_crash"


def source_labels(formats: list[int], family: str = "ncei") -> tuple[str, str]:
    if not formats:
        return "", ""
    tag = "_".join(f"mb{fmt}" for fmt in formats)
    return f"{family}_{tag}", f"{tag}_only" if len(formats) == 1 else tag


def partition_inputs(shards: list[Path], work: Path, sign: int, n_parts: int) -> list[Path]:
    """Route entire cells to one partition while preserving within-cell source order."""
    paths = {}
    writers = {}
    geometry = not shards or cross_track.FRACTION in pq.read_schema(shards[0]).names
    schema = AGG_SCHEMA
    if geometry:
        schema = schema.append(pa.field(cross_track.FRACTION, pa.float64())).append(
            pa.field(cross_track.CENTRAL, pa.bool_()))
    geometry_columns = cross_track.SHARD_COLUMNS if geometry else []
    columns = ["lon", "lat", "depth_raw", *geometry_columns]
    with ExitStack() as stack:
        for shard in shards:
            for batch in pq.ParquetFile(shard).iter_batches(batch_size=500_000,
                                                          columns=columns):
                frame = batch.to_pandas()
                depth = frame.depth_raw.to_numpy() * sign
                keep = depth > 0
                depth, lon, lat = depth[keep], frame.lon.to_numpy()[keep], frame.lat.to_numpy()[keep]
                cross_track_values = [frame[column].to_numpy()[keep] for column in geometry_columns]
                if n_parts == 1:
                    groups = [(0, slice(None))]
                else:
                    lon_bin, lat_bin = compute_bins(lon, lat, cells_per_degree=60.0)
                    buckets = ((lon_bin * 73_856_093) ^ (lat_bin * 19_349_663)) % n_parts
                    order = np.argsort(buckets, kind="stable")
                    ids, starts = np.unique(buckets[order], return_index=True)
                    groups = [(int(key), order[start:end]) for key, start, end in
                              zip(ids, starts, np.r_[starts[1:], len(order)])]
                for key, idx in groups:
                    if key not in writers:
                        paths[key] = work / f"selected-{key}.parquet"
                        writers[key] = stack.enter_context(pq.ParquetWriter(paths[key], schema, compression="zstd"))
                    part_depth = depth[idx]
                    arrays = [
                        pa.array(lon[idx]), pa.array(lat[idx]), pa.array(part_depth),
                        pa.array(np.ones(len(part_depth), dtype=bool)),
                    ]
                    arrays.extend(pa.array(values[idx]) for values in cross_track_values)
                    writers[key].write_table(pa.Table.from_arrays(arrays, schema=schema))
            shard.unlink()
    if not paths:
        path = work / "selected-0.parquet"
        pq.write_table(pa.Table.from_batches([], schema=schema), path, compression="zstd")
        return [path]
    return list(paths.values())


def aggregate_cells(points: pd.DataFrame, cruise: str, formats: list[int], archive: str = "ncei") -> pd.DataFrame:
    cells = aggregate_points(points)
    source_type, completeness = source_labels(formats, archive)
    result = attach_constant_cols(cells, track_id=cruise.lower(), source_type=source_type,
                                  source_completeness=completeness, instrument_class_pred="multibeam",
                                  branch=f"multibeam_{archive}", manual_review_flag=False)
    lon_bin, lat_bin = compute_bins(points.lon.to_numpy(), points.lat.to_numpy(), cells_per_degree=60.0)
    keys = _encode_cell_key(lon_bin, lat_bin)
    cell_keys = _encode_cell_key(cells.lon_bin.to_numpy(), cells.lat_bin.to_numpy())
    statistics = {name: pd.Series(dtype=float) for name in QUARTILE_COLUMNS}
    if len(points):
        quantiles = points.depth_m_positive_down.groupby(keys, sort=False).quantile([0.25, 0.75]).unstack()
        statistics = dict(zip(QUARTILE_COLUMNS, quantiles.reindex(cell_keys).to_numpy().T))
    if cross_track.FRACTION in points:
        statistics.update(cross_track.cell_statistics(points, keys, cell_keys))
    return result.assign(**statistics)


def aggregate_file(shard: Path, output: Path, cruise: str, filekey: str, mb_format: int, sign: int,
                   has_mblist_crash: bool = False, archive: str = "ncei") -> int:
    """Write one source file's 1-arcmin cells with the cells' first and last ping times."""
    points = pd.read_parquet(shard)
    points["depth_m_positive_down"] = points.pop("depth_raw") * sign
    points = points[points.depth_m_positive_down > 0]
    cells = aggregate_cells(points, cruise, [mb_format], archive).assign(filekey=filekey)
    lon_bin, lat_bin = compute_bins(points.lon.to_numpy(), points.lat.to_numpy(), cells_per_degree=60.0)
    times = points.epoch_us.groupby(_encode_cell_key(lon_bin, lat_bin), sort=False).agg(["min", "max"])
    times = times.reindex(_encode_cell_key(cells.lon_bin.to_numpy(dtype=np.int64),
                                         cells.lat_bin.to_numpy(dtype=np.int64)))
    cells[PING_TIME_COLUMNS] = times.to_numpy()
    if has_mblist_crash:
        cells[MBLIST_CRASH_FLAG] = True
    atomic_write_parquet(cells, output / f"{filekey}.parquet")
    return len(cells)


def aggregate_partition(path: Path, destination: Path, cruise: str, formats: list[int],
                        has_mblist_crash: bool, archive: str) -> tuple[int, int]:
    """Aggregate one partition of complete cells and remove its point file."""
    with pq.ParquetFile(path) as parquet:
        columns = ["lon", "lat", "depth_m_positive_down"]
        columns.extend(column for column in cross_track.SHARD_COLUMNS if column in parquet.schema_arrow.names)
        batches = parquet.iter_batches(batch_size=500_000, columns=columns)
        points = (pd.concat([batch.to_pandas() for batch in batches], ignore_index=True)
                  if parquet.metadata.num_rows else parquet.read(columns=columns).to_pandas())
    result = aggregate_cells(points, cruise, formats, archive)
    if has_mblist_crash:
        result[MBLIST_CRASH_FLAG] = True
    atomic_write_parquet(result, destination)
    path.unlink()
    return len(result), int(result.n_points_pass.sum())


def aggregate_cruise(shards: list[Path], work: Path, output: Path, cruise: str,
                     formats: list[int], sign: int, n_selected: int, *, dispatch=map,
                     has_mblist_crash: bool = False, archive: str = "ncei") -> dict:
    """Apply the canonical aggregation to disjoint groups of complete cells.

    Partitions hold whole cells, so `dispatch` may aggregate them in parallel.
    """
    n_parts = max(1, (n_selected + TARGET_PARTITION_ROWS - 1) // TARGET_PARTITION_ROWS)
    inputs = partition_inputs(shards, work, sign, n_parts)
    cell_paths = [output if len(inputs) == 1 else work / f"cells-{i}.parquet" for i in range(len(inputs))]
    totals = list(dispatch(aggregate_partition, inputs, cell_paths,
                           [cruise] * len(inputs), [formats] * len(inputs), [has_mblist_crash] * len(inputs),
                           [archive] * len(inputs)))
    n_cells = sum(cells for cells, _ in totals)
    n_points = sum(points for _, points in totals)
    if len(cell_paths) > 1:
        frames = [pd.read_parquet(path) for path in cell_paths]
        atomic_write_parquet(pd.concat(frames, ignore_index=True).sort_values("cell_id"), output)
    return {"n_cells": n_cells, "n_selected": n_points}
