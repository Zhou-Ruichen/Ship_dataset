# `_common/` — shared utilities for the ship pipelines

Single shared-lib package at the repo root, imported by both `jamstec/` and
`ncei/` production scripts. The leading underscore keeps it distinct from
the dataset dirs and signals "private internal lib, not a published
package". No `pyproject.toml` install is needed; package entry points run from the
repository root and use ordinary imports.

## Modules

| Module | Purpose |
|---|---|
| `file_io.py` | Atomic writers shared by the production pipelines (`atomic_write_parquet`, `atomic_write_text`, `atomic_write_tsv`, `write_errors_tsv`): build at a `.tmp` sibling, then rename. |
| `script_utils.py` | `setup_logging` (dual sink: DEBUG file + console) and `markdown_table` / `ensure_columns` report helpers for stage scripts. |
| `mbsystem.py` | Exact source-ping navigation parsing for streaming swath decoding (`ncei/swath/decode.py`, `points.py`): integer UTC microseconds, native ping identity and navigation validity. |
| `r2_classifier.py` | Pure R2 sb/mb classifier (threshold + spatial spread) routing NCEI tracklines; `classify(lon, lat) -> R2Result`. |
| `io_helpers.py` | Streaming lon/lat readers for NCEI `.nc` and `.xyz` trackline files, used by the R2 classifier's real-data tests. |
| `singlebeam_bias.py` | Shared estimators for constant singlebeam track bias. |
| `cells.py` | 1-arcmin cell binning (`compute_bins`, `cell_id_from_bins`, `cell_centers`, packed `encode_cell_key`), latitude bands, and per-file/track point aggregation (`aggregate_points`, `attach_constant_cols`) used by trackline, JAMSTEC and swath. Line-specific column names and single-point std (NaN or 0) are parameters. |
| `cell_merge.py` | `merge_cells`: file-balanced median of file/track cell medians with between-file spread, used by JAMSTEC 04b/06c and the trackline branch merge. |
| `overlap_residuals.py` | Residuals to a cell reference and vectorized leave-one-group-out residuals (`leave_one_group_out_residuals`, e.g. other cruises with `min_other_groups=2`); `mad_raw` (no factor) and `nmad` (1.4826 × MAD) are kept separate. |
| `file_disposition.py` | Execution of evidence-table rules into file or track actions (`DispositionRule`, `apply_rules`, `apply_priority_action`); thresholds stay with the caller. |
| `cell_tiers.py` | `classify_tiers`: JAMSTEC A/B/C validation-cell tiers and weights. |
| `io_manifest.py` | `sha256_file` and `write_product_manifest` for product manifests and download checks. |

## Tests

`_common/tests/` runs with `python -m unittest` or `pytest` from the repo
root:

- `test_r2_classifier.py` — classifier unit tests + real-fixture tests
  (skip cleanly when `ncei/tracklines_xyz/` is absent).
- `test_file_io.py`, `test_script_utils.py` — shared-helper unit tests.
- `test_ncei_download.py` — downloader package tests (inventory/diff/
  fetch/merge/verify, log schema compatibility with 41).
- `test_mb_round2_quality.py` — streaming swath source identity, selection
  and cruise-aggregation tests.
- `test_jamstec_pipeline.py` — JAMSTEC command help, source-shard naming and
  reviewed exception-rule tests.
- `test_cells.py`, `test_cell_merge.py`, `test_overlap_residuals.py`,
  `test_disposition_tiers.py` — shared cell, merge, residual, disposition and
  tier core; the fixtures fix each line's column names and statistics.
- `test_swath_formats.py`, `test_swath_standard_qc.py` — swath format
  recognition, version selection, archive edits, navigation checks and file
  cells.

```bash
python -m unittest discover _common/tests
pytest _common/tests/
```

## Usage in consumer scripts

```python
from _common.r2_classifier import classify, R2Result
from ncei.trackline.file_cells import aggregate_track_file
```

`ncei.trackline.file_cells.aggregate_track_file` remains the public entry used
by `ncei/swath` and external repositories; it delegates to `_common/cells.py`.

Run package commands from the repository root through
`python -m ncei.trackline`, `python -m ncei.swath`, `python -m ncei.download`,
or `python -m jamstec.multibeam`.

## References

- `.trellis/spec/backend/pipeline-design-decisions.md` (R2 classifier
  decision, shared-helper consolidation).
- `docs/code_archive.md` (removed code and old-to-new path mappings).
