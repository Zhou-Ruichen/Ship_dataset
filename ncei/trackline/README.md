# Process NCEI tracklines

To inspect the singlebeam workload before writing products, run from the
repository root:

```bash
python -m ncei.trackline standardize-nc --estimate-only
python -m ncei.trackline --help
python -m ncei.trackline file-cells --help
```

The package covers NetCDF singlebeam, XYZ singlebeam and multibeam, regional
MRAR, and static MGD77T. Run each row from the repository root with
`python -m ncei.trackline <command>`. Run `--help` after a command to see its
inputs and options.

| Command | Reads | Writes |
| --- | --- | --- |
| `manifest` | `ncei/tracklines_nc/`, `ncei/tracklines_xyz/` | `ncei/manifests/trackline_source_manifest.parquet` with source and instrument class. |
| `standardize-nc`, `standardize-xyz` | Source manifest and NetCDF or XYZ files | Per-track L1 `points_raw/` and standardization manifests. |
| `clean-mrar` | The three quadrant text files under `ncei/archive/zhoushuai_processed_M/` | Standardized bathymetry points, land mask, and cleaning audit. |
| `point-qc` | Source and L1 manifests, raw points, and MRAR cleaning audit | `bathymetry_entry_manifest.parquet` and `points_checked/` with basic quality flags. |
| `supplementary-qc` | Entry and L1 manifests, checked and raw points | Supplementary entry manifest and `intersect_divergence_audit.parquet`. |
| `file-cells` | Supplementary manifest, divergence audit, and checked points | `file_cells_1min/` and a manifest of per-track one-minute cells. |
| `merge-cells` | File-cell manifest and its Parquet files | Branch `cells_1min/` datasets, partitioned by `lat_band_10deg`. |
| `quality-policy` | File and branch cells and manifests, packaged rules and frozen calibration | Within-branch residuals and cross-branch comparisons under `overlap_bias_1min/` and `cross_branch_overlap_1min/`, then cell flags and summaries under `quality_flags_1min/`. |
| `validation-cells` | Branch cells, cell quality flags, and JAMSTEC primary validation cells | Strict, expanded, supplementary, and regional cell products plus their catalog in `validation_cells_1min/`. |
| `regional-quality` | Six frozen region role tables, strict MB and SB cells, and raw SB points | Regional track bias and controls, crossover evidence, then track dispositions and reject-arm controls. |
| `global-bias` | Source manifest, strict MB, SB file cells | `sb_track_bias_global/`, `singlebeam/file_cells_1min_adjusted/`, and coverage figures. |
| `global-crossover` | Source manifest, raw SB points, regional crossover audit | `global_sb_crossover_audit/` with tile events and global summaries. |
| `global-disposition` | Adjusted cells, global bias and crossover evidence, regional hard QC | `sb_track_quality_global/`, `singlebeam/file_cells_1min_final_r2/`, and final regional controls. |
| `global-grid` | Strict MB cells and final SB cells | `global_grid_1min_r2/`, partitioned by `lat_band_10deg`. |
| `mgd77t-points` | Static `.m77t/.h77t` and optional retained classifications | Source-preserving point tables, per-file and merged cells, and source manifests under the explicit output root. |
| `mgd77t-crossovers` | MGD77T point products | Six-region crossovers and summaries for both point selection policies. |
| `mgd77t-netcdf` | One complete source or an inventory CSV, with legacy NetCDF for alignment where supplied | Source-preserving NetCDF, optional single-source row mapping, or batch mappings and comparisons. |
| `source-corrections` | Delivered trackline, legacy FAA and swath products, formal headers, and swath evidence | Source correction states and evidence under `source_corrections/`. |

Trackline branch products are under `ncei/derived/{singlebeam,multibeam,regional_mrar}/`;
the branch label for `multibeam/` is `multibeam_ncei`. Numeric aliases remain
for unchanged stages (for example, `25` is `global-bias`). Run-label stages
retain their `sample`/`test100`/`full` choices and `--confirm-full` where
supported. Sample mode adds suffixes to manifests and selected product
directories. Standardization, point checks and per-file aggregation still
write to their established per-track directories.

`quality-policy --run-label full --confirm-full` runs the two overlap stages
and applies the 16 rules in `config/quality_policy_enforced_rules.tsv`.
`--calibration-dir` selects the frozen calibration tables (default:
`ncei/derived/quality_policy_calibration_1min/`). Sample and test100 runs
write suffixed overlap outputs and still use the complete cross-branch table
for the policy sidecar. Run `validation-cells` separately; it reads the
published sidecar and merged branches. `global-grid` refuses an existing round.

## Build the r3 global grid with swath multibeam

From a fixed-commit worktree, build a new strict multibeam table with
`validation-cells --swath-qc-root <file-tvu-qc> --swath-cruises <pre-qc-cruises.parquet>
--data-root <checkout-with-data> --strict-output-root <new-validation-cells-dir>`.
Overlapping JAMSTEC primary cells retain their depths, tiers and weights; the
swath depths and cruise counts remain available for comparison. Outside those
cells, the swath grid supplies the median across cruise medians, with the
file-QC A/B/C tiers and weights. Legacy XYZ strict cells only fill remaining
gaps and are excluded if the same cruise was decoded in swath.

For singlebeam, link the new strict file to the worktree's unversioned strict MB
input. Keep the original SB file cells and points read-only; reaggregate any
file affected by the pole/antimeridian bin fix from its checked points in the
worktree. Run `regional-quality --overwrite --reuse-crossovers` with the frozen
training membership and existing crossover geometry, then `global-bias
--skip-coverage` for the new strict MB reference. The global crossover events
and NC time checks are independent of MB depth and can be linked read-only.
Before `global-disposition`, archive the worktree's raw and adjusted SB cell
directories, `sb_track_bias_global`, `sb_track_quality_1min`, and
`sb_track_bias_1min` under `ncei/derived/` in the primary checkout, each with
the `_r3` suffix. Raw SB file cells go under `singlebeam/file_cells_1min_r3`;
adjusted cells go under `singlebeam/file_cells_1min_adjusted_r3`. Copy the
frozen `prospective_nested_ggm_selection.yaml` into `sb_track_bias_1min_r3`. Run
`global-disposition --final-output-root <new-absolute-dir-ending-in-_r3>` to
write final SB cells, `sb_track_quality_global_r3`, and the final regional
controls. The primary checkout is the default `--data-root`.
Tracks that exceed the crossover threshold are rejected before evaluating
`flag_large_unapplied_bias`. The flag denotes a large unapplied bias on a
track that did not exceed the crossover threshold.

```bash
python -m ncei.trackline global-grid --round _r3 \
  --strict-mb <new-strict-table.parquet> --final-sb <new-file-cells-dir-ending-in-_r3> \
  --output-root <new-global-grid-dir-ending-in-_r3>
```

The grid uses positive, finite SB depths (and valid coordinates) after
track disposition. Accepted-track rows that fail the last cell checks are
recorded under `_diagnostics/rejected_sb_cells.parquet`, before aggregation.
Strict MB takes precedence and SB fills the rest. `vertical_datum_unharmonized`
marks depths ≤200 m and swath contributions with unknown or undocumented
tidal datum or missing processing metadata. No tide or sound-speed adjustment is added.
Both commands record the execution commit and SHA-256 of their inputs and
outputs. Use product paths in the primary checkout or another durable data
root, not paths stored only in a linked worktree.

## Build r4 with separable swath sources

Use the survey-group table from the same swath decode run. r4 file QC compares
all decoded versions, with one reference vote per other survey. Each output
view applies its archive and license filters to retained file cells before
selecting one version per survey and cell. The adopted version takes priority;
when its cell is unavailable, the first eligible cruise in sorted order supplies
that survey's depth. QC keeps file-level `archive` and `license` in `unit_actions.parquet`.

```bash
python -m ncei.swath qc --round _r4 --unit file --rule tvu \
  --input-root "$swath" --survey-groups "$groups" --data-root "$data" --qc-output-root "$qc"
python -m ncei.trackline validation-cells --round _r4 \
  --swath-qc-root "$qc" --data-root "$data" --strict-output-root "$strict"
python -m ncei.trackline global-bias --round _r4 --data-root "$data" \
  --strict-mb "$strict/strict_primary_multibeam_cells.parquet" --output-root "$sb"
python -m ncei.trackline global-disposition --round _r4 --data-root "$data" --output-root "$sb"
python -m ncei.trackline global-grid --round _r4 \
  --strict-mb "$strict/strict_primary_multibeam_cells.parquet" \
  --final-sb "$sb/file_cells_1min_final_r4" --output-root "$grid"
```

Use durable paths ending in `_r4` for `$strict`, `$sb` and `$grid`. `$data` is
the checkout with frozen raw r3 SB cells, global crossover and navigation
evidence, six-region QC and control inputs, and source-header corrections.
`global-disposition` writes its final regional controls under `$sb`.

The bias stage evaluates the additive disposition first. Arm B fits `SB = k × MB`
using one vote per 1° block, and applies `SB / k` when a known conversion matches
and residuals improve. The bias table, quality table and adjusted/final SB files
carry `scale_factor` (the divisor `k`), `scale_action` and `scale_reason`.
`correct_scale` replaces the additive correction. `reject_unmatched_scale` marks
the entire track `reject` in the final cells. `A_reject` retains the earlier rejection;
`keep_A` retains the additive disposition. The bias table also records the fitted
ratio, support counts and gross-error fraction before the scale correction.

The strict MB view applies JAMSTEC > eligible QC swath > validated legacy NCEI
XYZ. The legacy XYZ grid is available wherever the higher-priority inputs leave
a gap. `source_archives` and `source_licenses` are sorted, pipe-delimited contributor
sets for the primary depth. `has_mgds` and `has_cc_by_nc_sa` describe that depth.
`swath_source_archives` and `swath_source_licenses` also describe swath comparison
values where JAMSTEC wins. The strict table supplies `mb_file_sigma_m` from the
larger JAMSTEC/swath file-cell IQR divided by 1.349 for the SB scale screening.

The QC and strict MB directories contain the full table and sibling tables with
these suffixes. The global grid writes each filtered view under `_source_views/`
using the same name without its leading underscore. Read the latitude partitions
from the selected directory. Each view retains the same eligible final SB cells
and falls back to their median where strict MB is absent. Product manifests record
the execution commit and SHA-256 for the grid partitions and direct inputs.

| View | Swath observations used |
| --- | --- |
| `_without_mgds` | Archives other than MGDS, including PANGAEA with no license in the file ledger |
| `_without_cc_by_nc_sa` | All archives, excluding CC BY-NC-SA files |
| `_without_mgds_or_cc_by_nc_sa` | Both exclusions |
| `_open_swath` | Explicit public domain, CC0, CC BY or CC BY-SA |
| `_open_swath_without_mgds` | The same open swath licenses outside MGDS |

`open_swath` applies to the swath file ledger. JAMSTEC remains a separate input,
with `source_licenses=unknown` when its validation table carries no license.
The filtered views use the final SB cells supplied to `global-grid`. To compute
SB with a filtered MB reference, pass that strict MB sibling to `global-bias`
and use a separate SB processing root. Archive credit can be traced through
`unit_actions.parquet` and the swath `files.parquet` ledger.

`global-grid-audit --round _r4` accepts `--r3`, `--r4`, their `--r3-tracks` and
`--r4-tracks` quality tables, `--strict`, `--swath-qc`, `--ocean-reference` and
`--output`. It reports grid and disposition changes, scale actions and fallback
counts for the filtered views.

## Reuse the calculation functions

Modules have descriptive names and can be imported normally:

```python
from ncei.trackline.standardize_xyz import standardize_one_track
from ncei.trackline.point_qc import compute_flag_arrays
from ncei.trackline.file_cells import aggregate_track_file
```

`file_cells.py` supplies the same aggregator to `ncei.swath`. Selection defaults
to `basic`; `basic_native_good` also requires a recorded native `good` state.
Read per-track Parquet by the paths in its manifest. To read the r3 global
grid from the repository root, select only the latitude partition files:

```python
from pathlib import Path
import pyarrow.dataset as ds

root = Path("ncei/derived/global_grid_1min_r3")
parts = sorted(root.glob("lat_band_10deg=*/part-*.parquet"))
grid = ds.dataset(parts, format="parquet", partitioning="hive", partition_base_dir=str(root))
depths = grid.to_table(columns=["cell_id", "depth_m"], filter=ds.field("lat_band_10deg") == 0)
```

Join the quality sidecar to branch cells on `(branch, cell_id)`. The
[data product guide](../../docs/数据产品规范与下游接入.md) lists schemas and
downstream reading conventions.

## Preserve MGD77T observations, quality and time

Convert a complete source file into a new, explicitly chosen product. Run from
the repository root; `--header` is the formal survey documentation, not the
`SURVEY_ID` column heading in the observation file:

```bash
/opt/miniforge3/envs/torch29/bin/python -m ncei.trackline mgd77t-netcdf \
  --input /path/survey.m77t \
  --header /path/survey.h77t \
  --output /new/root/survey.nc \
  --legacy-netcdf /old/root/survey.nc \
  --mapping-output /new/root/survey_rows.parquet
```

`--legacy-netcdf` and `--mapping-output` are optional. Existing outputs are
refused unless `--overwrite` is supplied. `--source-url` and `--header-url`
record upstream locations. All source observations survive, including the
first observation, headerless first rows and short records with omitted tail
fields. Empty numeric fields become NaN with a NaN `_FillValue`; nonempty
numeric fields, including real zeroes and source sentinel numbers, are copied
without clipping or additional physical corrections. Quality selection belongs
to the consumer, not this conversion.

The NetCDF dimension remains `time`. Core variables are `lon`, `lat`, `depth`
(m, positive down), `gobs`, `faa` (both mGal), `bat_ttime` (s), `eotvos` (mGal),
`timezone_correction_hours`, and the source magnetic variables. `POS_TYPE`,
`NAV_QUALCO`, `BAT_CPCO`, `BAT_TYPCO`, `BAT_QUALCO`, `MAG_RESSEN`,
`MAG_QUALCO` and `GRA_QUALCO` retain their source code values; missing codes are
masked integers. Codes are not combined with numeric validity or instrument
class. In particular, gravity quality is preserved even where FAA is missing.
Every one of the 26 source fields is also available as its exact string in
`source_fields`, preserving `DATE`, `TIME`, `TIMEZONE`, leading zeroes,
identifiers and unspecified states.

`time` is UTC only for valid source dates/times with a specified valid timezone.
The MGD77T timezone correction is added to the source time. Unspecified dates,
times or timezones never become 1970-01-01. A separate variable,
`time_assuming_unspecified_timezone_zero`, provides explicitly assumed UTC for
valid source times whose timezone was unspecified. It still leaves missing
source times missing. `time_status` identifies the policy per observation:

| Code | Meaning |
| --- | --- |
| 0 | Source date or time unspecified. |
| 1 | UTC from source date, time and specified timezone. |
| 2 | Valid source date/time, timezone unspecified; only the named assumption variable is populated. |
| 3 | Source date or time invalid. |
| 4 | Source timezone invalid. |

All 58 standard formal header fields and any additional named NOAA catalogue
fields are attributes of `source_header`; unspecified header values stay
empty. The parser accepts the 96-column catalogue export and preserves its
original `MG77T`/`MGD77T` format declaration. Compatibility global attributes such as
`Source_Institution` come only from that header. An omitted `--header` records
`source_header_status=not_supplied` and an empty institution rather than
inferring it from the observation file.

The embedded mapping and optional Parquet/CSV use `source_line_1based` for
physical source lines, and `source_observation_index_0based`,
`old_netcdf_row_0based`, `new_netcdf_row_0based` for zero-based row indices.
An observation absent from the old product has a null old index in Parquet/CSV
and a masked `-1` in NetCDF. All old coordinates are checked in source order
before an alignment is accepted; an ambiguous or non-contiguous alignment
raises an error. Do not apply an old position table directly to new row numbers.

```python
import netCDF4
import numpy as np
import polars as pl

with netCDF4.Dataset("/new/root/survey.nc") as ds:
    faa = np.ma.asarray(ds["faa"][:], dtype=float).filled(np.nan)
    gravity_quality = ds["GRA_QUALCO"][:]
    original_time = ds.groups["source_fields"]["TIME"][:]
    institution = ds.groups["source_header"].getncattr("INST_SRC")

mapping = pl.read_parquet("/new/root/survey_rows.parquet")
new_row = mapping.filter(pl.col("old_netcdf_row_0based") == 123)[
    "new_netcdf_row_0based"
].item()
```

Reuse the parser for large point tables without an XYZ intermediate:

```python
from ncei.trackline.mgd77t import iter_mgd77t, decode_time, read_header

for records in iter_mgd77t("/path/survey.m77t", chunk_size=100_000):
    depth = records.numeric("CORR_DEPTH")
    source_quality = records.raw["BAT_QUALCO"]
    physical_lines = records.source_line_1based
    source_indices = records.source_observation_index_0based
    time = decode_time(records)
```

`read_mgd77t(path)` reads a whole survey using the same parser.
`read_header(path, survey_id).fields` supplies formal header strings.
`decode_time(records)` returns `utc_seconds`,
`assuming_unspecified_timezone_zero_seconds` and `status`. The parser accepts
the extra trailing empty field found in static-tree files and retains the
original width in `source_field_count`.

Convert an explicit list of complete sources and their corresponding legacy
NetCDF files with:

```bash
python -m ncei.trackline mgd77t-netcdf \
  --inventory /path/source_inventory.csv --output-root /new/batch
```

The inventory uses `cruise_id`, `source_file`, `formal_header`,
`legacy_netcdf`, `source_observations`, and `legacy_observations`. The
batch writes `netcdf/<cruise_id>.nc`, `row_mapping/<cruise_id>.parquet`,
and source-field and cruise comparison tables. Use the same arguments
with `--verify-only` to check existing NetCDF files and mappings against
the source and refresh the comparison tables. The six-cruise example
inventory is in
`ncei/derived/processing_revision_20261025/legacy_faa_additional/source_inventory.csv`.

`source-corrections` structures the delivered sources' physical-correction
declarations (sound speed, attitude bias, draft, tide, vertical datum,
gravity formula/reference system) with per-file evidence pointers, without
changing any depth or FAA value:

```bash
python -m ncei.trackline source-corrections \
  --product-root ncei/derived/processing_revision_20261025
```

It reads the existing trackline/legacy-FAA/swath manifests and headers,
plus the gzip preambles of the delivered `.mb41.gz` swath files (decompressed
only up to the first `SB2100DR` record). Outputs are
tables under `source_corrections/`; see that directory's README for state
semantics and join keys.

## Preserve source quality in static MGD77T point tables

Read complete `.m77t/.h77t` sources directly into point tables and cells at
an explicit output root:

```bash
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 \
NUMEXPR_NUM_THREADS=1 POLARS_MAX_THREADS=1 \
/opt/miniforge3/envs/torch29/bin/python -m ncei.trackline mgd77t-points \
  --workers 2 --tracks ar1-06 \
  --source-root ncei/raw_round2/mgd77t_static \
  --output-root /new/root
```

Input files are discovered under `--source-root/*/*.m77t`, not a downstream
comparison table. Optional `--evidence-root` supplies historical numerical and
quality comparisons. Historical point products are compared when available;
their absence does not prevent conversion. `--no-legacy-comparison` disables
all reads of those products and their classification manifest:

```bash
/opt/miniforge3/envs/torch29/bin/python -m ncei.trackline mgd77t-points \
  --workers 1 --tracks ar1-06 --no-legacy-comparison \
  --source-root ncei/raw_round2/mgd77t_static \
  --output-root /new/independent-root
```

Retained instrument predictions come from the local previous fragment
manifest, or an explicit `--classification-manifest`. Without a retained
prediction, classification is `unclassified`: its points and per-file cells
are written, not silently included in a singlebeam or multibeam merge.
Depth-sign diagnosis uses the existing unfiltered XYZ conversion/sign rules,
independent of external evidence. Zero basic selection is reported as
`no_selected_depth`; that status does not claim every original depth is missing.

The point tables retain every source observation, including short records without a depth
column. Both point tables include all 26 exact `<FIELD>_raw` strings, original time
components and timezone states, numeric quality/observation codes, formal
`BATH_INSTR` and the retained prediction. `points_raw/` is the source-preserving
L1, `points_checked/` adds point checks, `file_cells_1min/` contains L2
per-file one-minute aggregates, and `source_manifest.parquet` is the L3 source
inventory. `source_headers.parquet` and each point
file's schema metadata retain all named formal header fields.

`source_type=ncei_xyz` and `source_completeness=xyz_only` are historical
aggregation/registry compatibility labels. They do not describe missing
MGD77T metadata in this mode. `source_format=MGD77T`, original fields, formal
headers, time and quality columns identify the actual complete source.

`source_observation_index_0based` and `point_table_row_0based` are distinct
from physical `source_line_1based`. A verified old point correspondence uses
`legacy_point_index_in_track`, null for records omitted by the old XYZ
converter. With no historical comparison, the old index stays null rather
than claiming an established correspondence.

The primary mask is `point_selected_basic_source_quality`, equal to the
existing `point_check_pass_basic` and `source_quality_usable`. The latter
requires both `NAV_QUALCO` and `BAT_QUALCO` not to be 3/4/5/6. Codes 1/2 and
unspecified codes remain; unspecified states have separate flags/counts.
`source_quality_excluded_from_basic` is the actual removed union, not the
sum of navigation and bathymetry frequencies. Time, `POS_TYPE`, `BAT_TYPCO`
and `BAT_CPCO` introduce no further thresholds.

`depth_m_positive_down` is in metres. `source_corr_depth_m` and
`CORR_DEPTH_raw` retain source values/text; `depth_raw` applies the existing
absolute-value sentinel band of 99,999. Working depth retains existing sign
normalization and the 11,500 m upper clip. No physical correction is repeated.
The main `time` requires a specified valid timezone. The separately named
`time_assuming_unspecified_timezone_zero` is an explicit assumption.

`file_cells_1min/` uses `basic_source_quality`; `file_cells_1min_basic/`
preserves the basic-only comparison. Both reuse the existing full-point and
unique-triple medians and duplicate ratios; `merged_cells_1min/<policy>/`
uses the existing file-balanced median. Per-track completion/comparison
records are in `comparison/`; `--resume` reuses completed tracks.

## Compute source-indexed crossovers in the existing six regions

```bash
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 \
NUMEXPR_NUM_THREADS=1 POLARS_MAX_THREADS=1 \
/opt/miniforge3/envs/torch29/bin/python -m ncei.trackline mgd77t-crossovers \
  --source-points-root ncei/derived/processing_revision_20261025/trackline \
  --output-root ncei/derived/processing_revision_20261025/trackline/crossovers
```

This mode reads only retained singlebeam predictions and the six existing
region bounding boxes. It computes basic and source-quality comparisons with
`RegionTracks`, `grid_candidate_pairs`, `exact_intersections`,
`orient_and_filter` and `pair_and_track_stats` from the existing module.
Segments require original observation indices differing by exactly one and
retain the existing 0.25-degree spacing limit; filtered adjacent table rows
are not automatically connected. Every event includes both segments' source
files, original endpoint indices and physical lines. Missing time does not
remove geometry. Known UTC orders an event when available on both tracks;
otherwise track ID supplies an explicitly arbitrary orientation.

`region_summary.csv` distinguishes bounding-box candidates, clipped points,
segments and actual supported crossings. Empty crossings remain empty, not
an inferred zero cruise bias. No whole-cruise time-reversal rejection,
crossover correction or gravity-difference selection is applied.
