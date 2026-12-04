"""Compare isolated samples exactly, excluding execution metadata."""

import argparse
import csv
import json
import re

import netCDF4
import numpy as np
import polars as pl
import pyarrow as pa
import pyarrow.parquet as pq
from polars.testing import assert_frame_equal

from check_samples import OUTPUT, REPO, SOURCE


SUFFIXES = {".parquet", ".tsv", ".csv", ".json", ".nc", ".dat"}
EXECUTION_FIELDS = {"elapsed_s", "elapsed_seconds", "runtime_s", "runtime_seconds",
                    "wall_seconds", "worker_peak_rss_mib", "generated_at", "date_created",
                    "created_at", "generated_at_utc"}


def products(root):
    return {
        path.relative_to(root): path
        for path in root.rglob("*")
        if path.suffix in SUFFIXES and path.is_file() and not path.is_symlink()
        and "inputs" not in path.relative_to(root).parts and path.name != "comparison_results.tsv"
    }


def normalize(text, stage):
    return (text.replace(str(REPO), str(SOURCE))
            .replace("../ship/ncei/derived/declutter_check_20261120/", "ncei/derived/declutter_check_20261120/")
            .replace(f"declutter_check_20261120/{stage}/", "declutter_check_20261120/SAMPLE/")
            .replace(f"declutter_check_20261120/{stage}\\", "declutter_check_20261120/SAMPLE\\"))


def table(path, stage):
    if path.suffix == ".parquet":
        schema = pq.read_schema(path)
        frame = pl.read_parquet(path)
    elif path.stat().st_size < 8 and not path.read_bytes().strip():
        schema, frame = None, pl.DataFrame()
    else:
        schema = None
        frame = pl.read_csv(path, separator="\t" if path.suffix == ".tsv" else ",",
                            infer_schema_length=None)
    text_fields = [column for column, dtype in frame.schema.items() if dtype == pl.String]
    frame = frame.with_columns(
        pl.col(column).str.replace_all(str(REPO), str(SOURCE), literal=True)
        .str.replace_all("../ship/ncei/derived/declutter_check_20261120/",
                         "ncei/derived/declutter_check_20261120/", literal=True)
        .str.replace_all(f"declutter_check_20261120/{stage}/",
                         "declutter_check_20261120/SAMPLE/", literal=True)
        for column in text_fields
    )
    if path.stem == "affected_cells_by_candidate":
        frame = frame.sort(["candidate_type", "candidate_id"])
    return schema, frame.drop(EXECUTION_FIELDS.intersection(frame.columns))


def metadata(value, stage):
    if isinstance(value, dict):
        return {key: metadata(
            re.sub(r"^\d{4}-\d{2}-\d{2}T\S+ ", "", item) if key == "history" and isinstance(item, str) else item,
            stage,
        ) for key, item in value.items()
                if key not in EXECUTION_FIELDS}
    if isinstance(value, list):
        return [metadata(item, stage) for item in value]
    if isinstance(value, str):
        return normalize(value, stage)
    return value


def netcdf(left, right, stage):
    with netCDF4.Dataset(left) as expected, netCDF4.Dataset(right) as actual:
        assert {key: len(value) for key, value in expected.dimensions.items()} == {
            key: len(value) for key, value in actual.dimensions.items()
        }
        assert list(expected.variables) == list(actual.variables)
        for name, variable in expected.variables.items():
            observed = actual.variables[name]
            assert (variable.dtype, variable.dimensions) == (observed.dtype, observed.dimensions), name
            np.testing.assert_equal(metadata(dict(variable.__dict__), "baseline"),
                                    metadata(dict(observed.__dict__), stage), err_msg=name)
            np.testing.assert_array_equal(np.ma.getmaskarray(variable[:]), np.ma.getmaskarray(observed[:]))
            np.testing.assert_array_equal(np.ma.compressed(variable[:]), np.ma.compressed(observed[:]))
        np.testing.assert_equal(metadata(dict(expected.__dict__), "baseline"),
                                metadata(dict(actual.__dict__), stage))
        return "", len(actual.variables)


def compare(left, right, stage):
    if left.suffix == ".dat":
        assert left.read_bytes() == right.read_bytes()
        return "", ""
    if left.suffix == ".json":
        assert metadata(json.loads(left.read_text()), "baseline") == metadata(json.loads(right.read_text()), stage)
        return "", ""
    if left.suffix == ".nc":
        return netcdf(left, right, stage)
    expected_schema, expected = table(left, "baseline")
    actual_schema, actual = table(right, stage)
    if expected_schema is not None:
        assert expected_schema.equals(actual_schema), (expected_schema, actual_schema)
    assert_frame_equal(expected, actual, check_exact=True)
    return actual.shape


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("stage")
    parser.add_argument("chain", choices=("trackline", "jamstec"))
    parser.add_argument("--prefix", action="append", default=[])
    args = parser.parse_args()
    left = products(OUTPUT / "baseline" / args.chain)
    right = products(OUTPUT / args.stage / args.chain)
    paths = left.keys() | right.keys()
    if args.prefix:
        paths = {path for path in paths if any(str(path).startswith(prefix) for prefix in args.prefix)}
    results = OUTPUT / args.stage / f"comparison_{args.chain}.tsv"
    differences = 0
    with results.open("w") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(("product", "rows", "columns", "difference"))
        for path in sorted(paths):
            try:
                rows, columns = compare(left[path], right[path], args.stage)
                writer.writerow((path, rows, columns, ""))
            except (AssertionError, KeyError, ValueError, pl.exceptions.PolarsError, pa.ArrowException) as error:
                writer.writerow((path, "", "", str(error)))
                differences += 1
    print(f"{args.chain}: {len(paths)} products, {differences} different; {results}")
    return bool(differences)


if __name__ == "__main__":
    raise SystemExit(main())
