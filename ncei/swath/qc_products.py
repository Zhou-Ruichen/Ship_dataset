"""Read swath cell products and write file-balanced quality-controlled grids."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from _common.cell_merge import merge_cells
from _common.cell_tiers import classify_tiers
from _common.cells import cell_centers, cell_id_from_bins, decode_cell_key, encode_cell_key
from _common.file_io import atomic_write_parquet

from .aggregation import MBLIST_CRASH_FLAG, PING_TIME_COLUMNS
from .cross_track import CENTRAL_DEPTH, DEPTH_COLUMNS
from .source_layers import SOURCE_VIEWS, license_terms
from .sources import archive_of

DATUM_FIELDS = {
    "has_unknown_tidal_datum": "unknown",
    "has_missing_tidal_datum": "missing_tidal_datum",
    "has_missing_processing_metadata": "missing_processing_metadata",
}
GRID_FLAGS = (*DATUM_FIELDS, MBLIST_CRASH_FLAG)
JAMSTEC_REFERENCE = Path(
    "jamstec/multibeam/derived/validation_cells_1min/primary_ship_validation_cells_1min.parquet"
)


def cell_keys(frame: pd.DataFrame) -> np.ndarray:
    return encode_cell_key(frame.lon_bin.to_numpy(), frame.lat_bin.to_numpy()).astype("int32")


def read_jamstec(path: Path) -> pd.DataFrame:
    frame = pd.read_parquet(path, columns=["lon_bin", "lat_bin", "ship_depth_m"])
    if not (np.isfinite(frame.ship_depth_m) & frame.ship_depth_m.gt(0)).all():
        raise ValueError(f"Expected finite positive-down ship depths in {path}")
    return pd.DataFrame({"cell": cell_keys(frame), "jamstec_reference_m": frame.ship_depth_m})


def read_external_cruises(path: Path | list[Path], cruise_names: pd.Index, survey_groups: pd.DataFrame | None = None
                          ) -> pd.DataFrame:
    paths = [path] if isinstance(path, Path) else path
    parts = []
    for source in paths:
        with pq.ParquetFile(source) as parquet:
            columns = ["cell", "cruise_id", "depth_m", "sigma_m"]
            if CENTRAL_DEPTH in parquet.schema_arrow.names:
                columns.append(CENTRAL_DEPTH)
            parts.append(parquet.read(columns=columns).to_pandas())
    frame = pd.concat(parts, ignore_index=True)
    lon, lat = decode_cell_key(frame.cell.to_numpy())
    if not ((lon >= 0) & (lon < 21600) & (lat >= 0) & (lat < 10800)).all():
        raise ValueError(f"Invalid external cell bins in {path}")
    if (frame.cruise_id.isna().any() or frame.cruise_id.isin(cruise_names).any()
            or frame.duplicated(["cell", "cruise_id"]).any()):
        raise ValueError(f"External references must be unique per cell and outside the target cruises: {path}")
    if not (np.isfinite(frame.depth_m) & frame.depth_m.gt(0)
            & np.isfinite(frame.sigma_m) & frame.sigma_m.ge(0)).all():
        raise ValueError(f"Invalid external depths or spreads in {path}")
    if survey_groups is not None:
        membership = survey_groups.loc[frame.cruise_id.unique()]
        frame = frame.loc[frame.cruise_id.isin(membership.index[membership.adopted])]
    names = frame.pop("cruise_id")
    codes, _ = pd.factorize(names)
    result = frame.assign(cruise=codes.astype("int32") + len(cruise_names), cell=frame.cell.astype("int32"))
    if survey_groups is not None:
        result["survey_group"] = names.map(survey_groups.group_code).astype("int32")
    return result


def read_swath(root: Path, *, file_cells: bool, include_cell_iqr: bool = False,
               survey_groups: pd.DataFrame | None = None, include_alternates: bool = False
               ) -> tuple[pd.DataFrame, pd.DataFrame, pd.Index]:
    directory = root / ("file_cells_1min" if file_cells else "cells_1min")
    cruise_sources = sorted(directory.iterdir())
    cruise_names, units, cruises = [], [], []
    required = ["lon_bin", "lat_bin", "median_depth_m", "n_points_pass"]
    for source in cruise_sources:
        if file_cells:
            if not source.is_dir():
                continue
            paths = sorted(source.glob("*.parquet"))
        elif source.suffix == ".parquet" and source.is_file():
            paths = [source]
        else:
            continue
        cruise_name = source.name if file_cells else source.stem
        if survey_groups is not None and not include_alternates and not survey_groups.at[cruise_name, "adopted"]:
            continue
        parts = []
        cruise = len(cruise_names)
        for path in paths:
            with pq.ParquetFile(path) as parquet:
                if not parquet.metadata.num_rows:
                    continue
                schema = set(parquet.schema.names)
                time_cols = PING_TIME_COLUMNS if file_cells and set(PING_TIME_COLUMNS) <= schema else []
                spread_cols = ["iqr_depth_m"] if include_cell_iqr and "iqr_depth_m" in schema else []
                flags = [MBLIST_CRASH_FLAG] if MBLIST_CRASH_FLAG in schema else []
                diagnostic_cols = [name for name in DEPTH_COLUMNS if file_cells and name in schema]
                frame = parquet.read(columns=[*required, *time_cols, *spread_cols, *flags, *diagnostic_cols]).to_pandas()
            keys = cell_keys(frame)
            physical = np.isfinite(frame.median_depth_m) & frame.median_depth_m.gt(0) & frame.n_points_pass.gt(0)
            bins = frame.lon_bin.between(0, 21_599) & frame.lat_bin.between(0, 10_799)
            if not (physical & bins).all():
                raise ValueError(f"Invalid 1-arcmin bins, positive-down depths or sounding counts in {path}")
            if pd.Index(keys).has_duplicates:
                raise ValueError(f"Duplicate cells in {path}")
            unit = len(units)
            product = pd.DataFrame({
                "unit": np.int32(unit), "cruise": np.int32(cruise), "cell": keys,
                "depth_m": frame.median_depth_m, "n_points": frame.n_points_pass.astype("int64"),
            })
            if diagnostic_cols:
                product[diagnostic_cols] = frame[diagnostic_cols]
            if survey_groups is not None:
                product["survey_group"] = np.int32(survey_groups.at[cruise_name, "group_code"])
            if time_cols:
                product[time_cols] = frame[time_cols].astype("Int64")
                if product[time_cols[0]].gt(product[time_cols[1]]).any():
                    raise ValueError(f"Reversed ping interval in {path}")
            if include_cell_iqr:
                iqr = frame["iqr_depth_m"] if spread_cols else np.nan
                if spread_cols and not (iqr.isna() | (np.isfinite(iqr) & iqr.ge(0))).all():
                    raise ValueError(f"Expected finite nonnegative cell IQR in {path}")
                product["iqr_depth_m"] = iqr
            units.append((cruise_name, path.stem, str(path.relative_to(root)),
                          bool(flags and frame[MBLIST_CRASH_FLAG].any())))
            parts.append(product)
        if parts:
            cruises.append(pd.concat(parts, ignore_index=True))
            cruise_names.append(cruise_name)
    if not cruises:
        raise ValueError(f"No nonempty cell products in {directory}")
    metadata = pd.DataFrame(units, columns=["cruise_id", "unit_id", "source_cell_path", MBLIST_CRASH_FLAG])
    metadata.index.name = "unit"
    return pd.concat(cruises, ignore_index=True), metadata, pd.Index(cruise_names)


def tidal_datum(fields) -> tuple[str | None, str]:
    params = dict(str(item).upper().partition("=")[::2] for item in fields) if fields is not None else {}
    params = {key.strip(): value.strip() for key, value in params.items() if key.strip() and value.strip()}
    datum = params.get("TIDAL_DATUM")
    status = ("missing_processing_metadata" if not params else "missing_tidal_datum" if datum is None else
              "unknown" if datum == "UNKNOWN" else "documented")
    return datum, status


def apply_file_exclusions(cells: pd.DataFrame, units: pd.DataFrame, files: Path | None, file_cells: Path | None,
                          *, reason: str = "navigation_file", allow_empty: bool = False):
    keys = ["cruise", "filekey"]
    unit_lookup = units.rename(columns={"cruise_id": "cruise", "unit_id": "filekey"}).reset_index()
    file_mask = pd.Series(False, index=cells.index)
    cell_mask = file_mask.copy()
    if files is not None:
        listed = pd.read_csv(files, sep="\t", usecols=keys, dtype=str)
        matched = listed.merge(unit_lookup, on=keys, how="left", validate="one_to_one")
        if not allow_empty and matched.unit.isna().any():
            raise ValueError(f"Unmatched exclusion files in {files}")
        file_mask = cells.unit.isin(matched.unit)
    if file_cells is not None:
        listed = pd.read_parquet(file_cells, columns=[*keys, "cell_id"])
        matched = listed.merge(unit_lookup, on=keys, how="left", validate="many_to_one")
        if matched.unit.isna().any():
            raise ValueError(f"Unmatched file keys in {file_cells}")
        candidates = cells.loc[cells.unit.isin(matched.unit), ["unit", "cell"]]
        longitude, latitude = decode_cell_key(candidates.cell.to_numpy())
        candidates["cell_id"] = cell_id_from_bins(pd.Series(latitude), pd.Series(longitude)).to_numpy()
        hits = matched.merge(candidates[["unit", "cell_id"]].reset_index(names="row"),
                             on=["unit", "cell_id"], how="left", validate="one_to_one")
        if hits.row.isna().any() or file_mask.loc[hits.row].any():
            raise ValueError(f"Unmatched or redundant file-cell exclusions in {file_cells}")
        cell_mask.loc[hits.row] = True
    removed = name_units(cells.loc[file_mask | cell_mask, ["unit", "cruise", "cell", "depth_m", "n_points"]],
                         units, cell_id=True)
    removed["removal_reason"] = np.where(file_mask.loc[removed.index], reason, "navigation_file_cell")
    return cells.loc[~(file_mask | cell_mask)], removed


def cruise_file_exclusion_reason(root: Path, path: Path) -> str:
    listed = pd.read_csv(path, sep="\t", dtype=str)
    reasons = listed.reason.dropna().unique()
    if listed.empty or len(reasons) != 1 or listed.reason.isna().any():
        raise ValueError("Cruise exclusion TSV must list every file, with one nonempty reason code")
    keys = ["cruise", "filekey"]
    manifest = pd.read_parquet(root / "files.parquet", columns=keys,
                               filters=[("cruise", "in", listed.cruise.unique().tolist())])
    if len(listed) != len(manifest) or not listed[keys].sort_values(keys).reset_index(drop=True).equals(
        manifest[keys].astype(str).sort_values(keys).reset_index(drop=True)
    ):
        raise ValueError(f"Cruise exclusions must match the complete source file manifest for each cruise: {path}")
    return str(reasons[0])


def add_source_metadata(root: Path, units: pd.DataFrame, *, file_cells: bool) -> pd.DataFrame:
    manifest = root / "files.parquet"
    if not manifest.exists():
        return units.assign(tidal_datum=None, **{key: key == "has_missing_processing_metadata" for key in DATUM_FIELDS})
    schema = set(pq.read_schema(manifest).names)
    parameter_col = "gsf_processing_parameters"
    optional = [name for name in (parameter_col, *PING_TIME_COLUMNS) if name in schema]
    if not file_cells and parameter_col not in schema:
        return units.assign(tidal_datum=None, **{key: key == "has_missing_processing_metadata" for key in DATUM_FIELDS})
    columns = ["cruise", "filekey", *optional]
    filters = None
    if not file_cells:
        filters = [("n_selected", ">", 0)] if "n_selected" in schema else None
    fields = pd.read_parquet(manifest, columns=columns, filters=filters)
    fields[["tidal_datum", "datum_status"]] = (
        list(map(tidal_datum, fields[parameter_col].where(fields[parameter_col].notna(), None))) if parameter_col in fields
        else [(None, "missing_processing_metadata")] * len(fields)
    ) if len(fields) else pd.DataFrame(index=fields.index, columns=["tidal_datum", "datum_status"])
    for column, status in DATUM_FIELDS.items():
        fields[column] = fields.datum_status.eq(status)
    if file_cells:
        names = {column: f"file_{column}" for column in PING_TIME_COLUMNS}
        fields = fields.rename(columns={"cruise": "cruise_id", "filekey": "unit_id", **names})
        time_columns = [name for name in names.values() if name in fields]
        fields[time_columns] = fields[time_columns].astype("Int64")
        result = units.join(fields.set_index(["cruise_id", "unit_id"])[["tidal_datum", *DATUM_FIELDS, *time_columns]],
                            on=["cruise_id", "unit_id"], validate="one_to_one")
    else:
        grouped = fields.groupby("cruise", sort=False)
        details = grouped[list(DATUM_FIELDS)].any()
        details["tidal_datum"] = grouped.tidal_datum.agg(
            lambda values: ";".join(sorted(set(values.dropna()))) or None
        )
        result = units.join(details, on="cruise_id", validate="one_to_one")
    for column in DATUM_FIELDS:
        result[column] = result[column].eq(True) | (
            result[column].isna() & (column == "has_missing_processing_metadata")
        )
    return result


def add_archive_metadata(root: Path, units: pd.DataFrame) -> pd.DataFrame:
    """Join attribution from the original file ledger, including legacy NCEI files."""
    path = root / "files.parquet"
    schema = pq.read_schema(path).names if path.exists() else ()
    fields = [name for name in ("archive", "license") if name in schema]
    result = units.copy()
    if fields:
        manifest = pd.read_parquet(path, columns=["cruise", "filekey", *fields]).rename(
            columns={"cruise": "cruise_id", "filekey": "unit_id"}
        )
        result = result.join(manifest.set_index(["cruise_id", "unit_id"]), on=["cruise_id", "unit_id"],
                             validate="one_to_one")
    archive = result.cruise_id.map(archive_of)
    result["archive"] = (result.archive.fillna(archive) if "archive" in result else archive).str.lower()
    default_license = pd.Series(np.where(result.archive.eq("ncei"), "public_domain", "unknown"), index=units.index)
    result["license"] = result.license.fillna(default_license) if "license" in result else default_license
    return result


def select_survey_versions(cells: pd.DataFrame) -> pd.DataFrame:
    """Use one retained version per survey and cell, preferring the adopted cruise."""
    if "survey_group" not in cells:
        return cells
    versions = cells[["survey_group", "cruise", "adopted"]].drop_duplicates()
    groups = versions.loc[versions.survey_group.duplicated(keep=False), "survey_group"]
    if groups.empty:
        return cells
    shared = cells.survey_group.isin(groups)
    keys = ["cell", "survey_group", "cruise", "adopted"]
    choices = (cells.loc[shared, keys].drop_duplicates().sort_values(["adopted", "cruise"], ascending=[False, True])
               .drop_duplicates(["cell", "survey_group"]).drop(columns="adopted"))
    eligible = cells.loc[shared].merge(choices, on=keys[:-1], validate="many_to_one")
    return pd.concat([cells.loc[~shared], eligible], ignore_index=True)


def source_sets(cells: pd.DataFrame, column: str) -> pd.Series:
    """Return sorted, pipe-delimited contributor sets by cell."""
    pairs = cells[["cell", column]].drop_duplicates()
    shared = pairs.cell.duplicated(keep=False)
    single = pairs.loc[~shared].set_index("cell")[column]
    multiple = pairs.loc[shared].groupby("cell", sort=False)[column].agg(lambda values: "|".join(sorted(values)))
    return pd.concat([single, multiple])


def write_source_grids(retained: pd.DataFrame, full: pd.DataFrame, full_cruise: pd.DataFrame,
                       units: pd.DataFrame, output: Path, config: dict) -> int:
    target = output / "combined_cells_1min.parquet"
    for view in SOURCE_VIEWS:
        if view.suffix:
            mask = view.permits(units).to_numpy()[retained.unit]
            cells = select_survey_versions(retained.loc[mask])
            cruise = grid_statistics(cells, ["cruise", "cell"], file_cells=True)
        else:
            cells, cruise = full, full_cruise
        combined = grid_statistics(cells, ["cell"], file_cells=True)
        combined["median_depth_m"] = combined.cell.map(cruise.groupby("cell", sort=False).median_depth_m.median())
        sources = cells[["cell", "unit"]].drop_duplicates().assign(
            archive=lambda rows: units.archive.to_numpy()[rows.unit],
            license=lambda rows: units.license.to_numpy()[rows.unit],
        )
        combined = combined.assign(
            source_archives=combined.cell.map(source_sets(sources, "archive")),
            source_licenses=combined.cell.map(source_sets(sources, "license")),
            has_mgds=combined.cell.isin(sources.loc[sources.archive.eq("mgds"), "cell"]),
            has_cc_by_nc_sa=combined.cell.isin(sources.loc[
                license_terms(sources.license).str.contains("cc-by-nc-sa", regex=False), "cell"]),
        )
        grid = grid_attributes(combined, config, file_cells=True)
        atomic_write_parquet(grid, view.path(target))
    return full.cell.nunique()


def name_units(frame: pd.DataFrame, units: pd.DataFrame, *, cell_id: bool = False) -> pd.DataFrame:
    result = frame.drop(columns=["cruise", "unit"]).copy()
    for column in ("cruise_id", "unit_id"):
        result.insert(0, column, units[column].to_numpy()[frame.unit])
    if cell_id:
        longitude, latitude = decode_cell_key(result.pop("cell").to_numpy())
        result.insert(2, "cell_id", cell_id_from_bins(pd.Series(latitude), pd.Series(longitude)).to_numpy())
    return result


def grid_statistics(cells: pd.DataFrame, group_cols: list[str], *, file_cells: bool) -> pd.DataFrame:
    if len(group_cols) > 1 and not file_cells:
        return cells[group_cols + ["depth_m", "n_points", *GRID_FLAGS]].rename(
            columns={"depth_m": "median_depth_m", "n_points": "n_points_total"}
        ).assign(n_cruises=1)
    if cells.empty:
        spread = (["n_file_cells", "iqr_depth_between_file_cells_m", "range_depth_file_cell_m"] if file_cells else
                  ["iqr_depth_between_cruise_cells_m", "range_depth_cruise_cell_m"])
        return cells[group_cols + ["depth_m", "n_points", *GRID_FLAGS]].rename(
            columns={"depth_m": "median_depth_m", "n_points": "n_points_total"}
        ).assign(n_cruises=0, **dict.fromkeys(spread, np.nan))
    result = merge_cells(
        cells, value_col="depth_m", row_count="n_contributions", id_cols={"n_cruises": "cruise"},
        group_cols=group_cols, sort=False,
        extra_aggs={
            "n_points_total": ("n_points", "sum"),
            "min_m": ("depth_m", "min"), "max_m": ("depth_m", "max"),
            **{column: (column, "any") for column in GRID_FLAGS},
        },
    ).rename(columns={"median": "median_depth_m"})
    if file_cells:
        result["n_file_cells"] = result.n_contributions
        result["iqr_depth_between_file_cells_m"] = result.q75 - result.q25
        result["range_depth_file_cell_m"] = result.max_m - result.min_m
    else:
        result["iqr_depth_between_cruise_cells_m"] = result.q75 - result.q25
        result["range_depth_cruise_cell_m"] = result.max_m - result.min_m
    return result.drop(columns=["n_contributions", "mean", "std", "q25", "q75", "min_m", "max_m"])


def grid_attributes(frame: pd.DataFrame, config: dict, *, file_cells: bool) -> pd.DataFrame:
    longitude, latitude = decode_cell_key(frame.pop("cell").to_numpy())
    lon_center, lat_center = cell_centers(longitude, latitude, cells_per_degree=60)
    frame.insert(0, "lat_center", lat_center)
    frame.insert(0, "lon_center", lon_center)
    frame.insert(0, "lat_bin", latitude)
    frame.insert(0, "lon_bin", longitude)
    frame.insert(0, "cell_id", cell_id_from_bins(pd.Series(latitude), pd.Series(longitude)).to_numpy())
    frame["is_shallow"] = frame.median_depth_m.le(config["shallow_depth_m"])
    frame["vertical_datum_unharmonized"] = frame.is_shallow | frame[list(DATUM_FIELDS)].any(axis=1)
    if not file_cells:
        frame["n_file_cells"] = pd.Series(pd.NA, index=frame.index, dtype="Int64")
        frame["iqr_depth_between_file_cells_m"] = np.nan
        frame["range_depth_file_cell_m"] = np.nan
    frame["tier_file_evidence_available"] = file_cells
    tier = config["tiers"]
    return frame.join(classify_tiers(frame, a=tier["a"], b=tier["b"], weights=tier["weights"]))


def write_grids(cells: pd.DataFrame, units: pd.DataFrame, cruise_names: pd.Index, output: Path, config: dict,
                *, file_cells: bool, source_views: bool = False) -> tuple[int, int]:
    retained = cells[["unit", "cruise", "cell", "depth_m", "n_points"]].copy()
    for column in DATUM_FIELDS:
        retained[column] = units[column].to_numpy()[retained.unit]
    retained[MBLIST_CRASH_FLAG] = (
        units[MBLIST_CRASH_FLAG].to_numpy()[retained.unit] if MBLIST_CRASH_FLAG in units else False
    )
    if source_views and "group_id" in units:
        retained["survey_group"] = units.group_id.to_numpy()[retained.unit]
        retained["adopted"] = units.adopted.to_numpy()[retained.unit]
    full = select_survey_versions(retained) if source_views else retained
    cruise = grid_statistics(full, ["cruise", "cell"], file_cells=file_cells)
    for code, group in cruise.groupby("cruise", sort=False):
        grid = grid_attributes(group.drop(columns="cruise").reset_index(drop=True), config, file_cells=file_cells)
        atomic_write_parquet(grid.sort_values("cell_id"), output / "cells_1min" / f"{cruise_names[code]}.parquet")
    if source_views:
        return len(cruise), write_source_grids(retained, full, cruise, units, output, config)
    combined = grid_statistics(retained, ["cell"], file_cells=file_cells)
    if file_cells:
        cruise_median = cruise.groupby("cell", sort=False).median_depth_m.median()
        combined["median_depth_m"] = combined.cell.map(cruise_median)
    grid = grid_attributes(combined, config, file_cells=file_cells)
    atomic_write_parquet(grid, output / "combined_cells_1min.parquet")
    return len(cruise), len(grid)
