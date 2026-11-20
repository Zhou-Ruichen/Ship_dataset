# Ship Bathymetry Dataset & Validation Pipeline

This repository turns shipborne soundings into source-tracked point tables,
one-arc-minute cells and validation products. It also downloads NCEI round-2
sources and evaluates frozen global bathymetry products. Code, configuration,
documentation and small text manifests are tracked; raw archives and derived
Parquet/NetCDF products remain on local storage.

Run package commands from the repository root. Each package has one entry point,
and `--help` does not start processing.

## Data lines

| Data line | Package and entry | Purpose | Guide |
|---|---|---|---|
| NCEI download | `python -m ncei.download <command>` | Inventory, diff, fetch, merge, verify and resume round-2 downloads; compute download-value rankings with `rank`. | [`ncei/download/README.md`](ncei/download/README.md) |
| NCEI trackline / MGD77T | `python -m ncei.trackline <command>` | Standardize NetCDF/XYZ/MRAR, build quality and validation cells, estimate track bias and crossovers, write final SB and global grids, preserve static MGD77T and legacy FAA sources. | [`ncei/trackline/README.md`](ncei/trackline/README.md) |
| NCEI swath multibeam | `python -m ncei.swath <command>` | Decode one source file at a time and write cruise-level L2; inspect format census and coverage; re-extract checked points on demand. | [`ncei/swath/README.md`](ncei/swath/README.md) |
| JAMSTEC multibeam | `python -m jamstec.multibeam <command>` | Extract JAMSTEC sources, standardize points, apply source-quality rules and build primary/sensitivity validation cells. | [`jamstec/multibeam/docs/PIPELINE_PROCESSING_GUIDE.md`](jamstec/multibeam/docs/PIPELINE_PROCESSING_GUIDE.md) |

The download commands are `inventory`, `diff`, `fetch`, `merge`, `verify`, `run`
and `rank`. The trackline commands are `manifest`, `standardize-nc`,
`standardize-xyz`, `clean-mrar`, `point-qc`, `supplementary-qc`, `file-cells`,
`merge-cells`, `quality-policy`, `validation-cells`, `regional-quality`,
`global-bias`, `global-crossover`, `global-disposition`, `global-grid`,
`mgd77t-points`, `mgd77t-crossovers`, `mgd77t-netcdf` and `source-corrections`.
The swath commands are `census`, `run`, `points` and `coverage`. The JAMSTEC
commands are `extract`, `manifest`, `curate`, `standardize`, `point-qc`,
`file-cells`, `merge-cells`, `quality` and `validation-cells`.

`_common/` contains shared atomic writers, logging, classification, MB-System
navigation parsing and scientific estimators, plus the common one-arc-minute
cell grid/aggregation and quality-control cores for overlap residuals, file
disposition and cell tiers; it is not a separate command-line package. See
[`_common/README.md`](_common/README.md).

## Main products and reading entry points

| Product | Location | Read it with / notes |
|---|---|---|
| JAMSTEC primary validation cells | `jamstec/multibeam/derived/validation_cells_1min/primary_ship_validation_cells_1min.parquet` | 2,394,115 one-minute cells; `ship_depth_m` is metres positive down. See the JAMSTEC guide above. |
| Strict multibeam validation cells | `ncei/derived/validation_cells_1min/strict_primary_multibeam_cells.parquet` | 2,398,774 cells; read `representative_depth_m`. Product version `ncei_validation_cells_v0.1.0`; use its qualified manifest and SHA-256 to fix the input. |
| Final singlebeam cells, round 2 | `ncei/derived/singlebeam/file_cells_1min_final_r2/` | Read `median_depth_m`; retain all rows in the product, then select `track_disposition != 'reject'` for use. |
| Citable checked singlebeam points | `ncei/derived/singlebeam/points_checked/` | Read with `ncei/manifests/bathymetry_entry_manifest.parquet`; fix the directory manifest SHA-256 when citing a version. |
| Global track disposition | `ncei/derived/sb_track_quality_global/track_quality.parquet` | One decision per singlebeam track, with evidence and threshold fields. |
| Global crossover audit | `ncei/derived/global_sb_crossover_audit/` | Geometric crossing differences and NC time checks; do not infer regional counts by cropping the global table across tile boundaries. |
| Merged global one-minute grid, r2 | `ncei/derived/global_grid_1min_r2/` | Hive-partitioned by `lat_band_10deg`; strict MB takes precedence and accepted final SB fills other cells. |
| Source-preserving static MGD77T revision | `ncei/derived/processing_revision_20261025/trackline/` | Read `points_checked/<track>__mgd77t.parquet`; primary selection is `point_selected_basic_source_quality`; depth is `depth_m_positive_down`. See that directory's README. |
| Revised legacy FAA NetCDF | `ncei/derived/processing_revision_20261025/{legacy_faa,legacy_faa_additional}/` | FAA is mGal; missing and real zero values remain distinct. Row mapping links old/source/new indices. See each root's README. |
| Source physical-correction states | `ncei/derived/processing_revision_20261025/source_corrections/` | Join trackline, FAA and swath state tables by their documented source keys; unknown states are not proof that a correction was absent. |
| Historical round-2 swath products | `ncei/derived/mb_round2/` and `ncei/derived/processing_revision_20261025/swath/` | Historical three-layer sets and navigation revisions remain available at their recorded paths. |
| Streaming swath rebuild | `ncei/derived/swath_rebuild_20261112/` | Full rebuild finished on 2026-11-18: 1,875 `completed` / 78 `failed` / 52 `format_overlap` / 254 `no_usable_files`. Selection is limited to sonar/archive flags and basic range/navigation checks; known source-version duplication and flag issues are recorded in [`spec_audit.md`](.trellis/tasks/11-12-swath-streaming-rebuild/spec_audit.md). A new standard-QC round is in progress, so downstream users should not treat this product as a delivery layer yet. See `ncei/swath/README.md` for the run root and resume contract. |

The downstream schema, round and notification contract is
[`docs/数据产品规范与下游接入.md`](docs/数据产品规范与下游接入.md). Registered
consumers are listed in [`consumers.yaml`](consumers.yaml).

## Processing overview

### NCEI trackline

```text
NC/XYZ/MRAR sources
  -> manifest -> standardize -> point QC -> file cells -> merged branch cells
  -> quality-policy -> validation-cells

SB cells + strict MB
  -> regional-quality -> global-bias / global-crossover -> global-disposition
  -> final SB cells -> global-grid
```

Static MGD77T and FAA conversion use the same package but have explicit source
and output arguments. They do not silently replace earlier NetCDF or point
products. Source-correction tables are metadata products; they do not change
depth or FAA values.

### NCEI swath

`run` reads downloaded source files sequentially, applies basic/native-quality/
navigation selection and confirmed exact-ping exclusions, and writes the
23-column cruise-cell L2 contract. It does not write staging or L1 by default.
`points` recreates checked soundings for a selected cruise, file set or bounding
box. `census` and `coverage` produce their respective audit tables.

### JAMSTEC multibeam

```text
archive -> extract -> manifest -> curate -> standardize -> point-qc
  -> file-cells -> merge-cells
  -> quality (overlap -> extreme-bias audit -> file flags
              -> QC-filtered cells -> original/QC-filtered comparison)
  -> validation-cells
```

The cell estimate is the median over files of each file's cell median. The
`file_id` is the stable cross-stage key. Stage 06b assigns file-level flags;
stage 07 assigns cell-level A/B/C tiers. The comparison tables from 06d are
required inputs to 07.

## Frozen global model validation, v1.0

The Step 08 analysis code has been archived; reports, tables and figures remain.
The frozen reference commit is `b376f95` (2026-05-28).

- [`ncei/docs/step08_final_global_validation_report.md`](ncei/docs/step08_final_global_validation_report.md)
- [`ncei/docs/publication_ready_step08_summary.md`](ncei/docs/publication_ready_step08_summary.md)
- [`ncei/docs/model_ranking_uncertainty_report.md`](ncei/docs/model_ranking_uncertainty_report.md)
- [`ncei/docs/step08_gapfill_error_structure_report.md`](ncei/docs/step08_gapfill_error_structure_report.md)

For strict-primary RMSE (2,398,774 cells, five models), the frozen order is
**GEBCO_2024 < ETOPO_2022 < SRTM15_V2.7 < TOPO_25.1 < SDUST_2023**. GEBCO has
rank-1 bootstrap probability 0.905; the GEBCO–ETOPO RMSE difference is not
significant at 95%. Product roles and gap-fill qualifications remain those in
the frozen reports.

## Current repository layout

```text
ship/
├── ncei/
│   ├── download/             # ncei.download
│   ├── trackline/            # ncei.trackline
│   ├── swath/                # ncei.swath; streaming L2
│   ├── docs/                 # product guidance and historical reports
│   ├── manifests/            # source identities and small inventories
│   ├── derived/              # generated products, not tracked
│   └── raw_round2/           # downloaded sources, not tracked
├── jamstec/multibeam/        # jamstec.multibeam package, source records and products
├── _common/                  # shared helpers and tests
├── docs/                     # cross-line product rules and historical evidence
│   └── code_archive.md       # removed code and old-to-new path mapping
├── consumers.yaml            # downstream registry
└── .trellis/                 # project specifications and task records
```

Download work uses `python -m ncei.download`. The legacy `ncei/code/` scripts
are archived; see `docs/code_archive.md` for their last retained source commit.

Frozen `ncei/analysis/` and JAMSTEC analysis code are no longer working-tree
directories. Use [`docs/code_archive.md`](docs/code_archive.md) to recover source
from the recorded commit. Historical reports retain the command paths used at
the time.

## Reproducibility and new data

A fresh clone needs the external source archives and the Python dependencies
listed in the package guides. JAMSTEC source archives belong under
`jamstec/multibeam/archive/` or the equivalent retained packaging under
`jamstec/archive/`; the processing guide describes extraction. NCEI trackline
sources belong under `ncei/tracklines_nc/` or `ncei/tracklines_xyz/`. Round-2
swath sources are obtained and resumed through `ncei.download`.

New NCEI trackline records first enter the source manifest, then L1, L2 and L3.
Compare `(track_id, source_type)` with the existing manifest: a new pair is a new
source record; a matching pair retains its identity. Generate delivery products
in a new round directory instead of overwriting an earlier round.

The swath rebuild uses an independent code worktree and explicit data/output
roots so ongoing numerical production does not depend on later source edits.
See `ncei/swath/README.md` for the actual invocation pattern.

## Source attribution

Bathymetric soundings originate from JAMSTEC research vessels and NCEI trackline
archives. Directory names are storage locations, not source citations. Use the
evidence and attribution language in
[`docs/experiments/2026-05_dataset-source-attribution.md`](docs/experiments/2026-05_dataset-source-attribution.md).
