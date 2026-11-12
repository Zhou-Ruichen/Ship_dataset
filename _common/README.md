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

```bash
python -m unittest discover _common/tests
pytest _common/tests/
```

## Usage in consumer scripts

```python
from _common.r2_classifier import classify, R2Result
from ncei.trackline.file_cells import aggregate_track_file
```

Run package commands from the repository root through
`python -m ncei.trackline`, `python -m ncei.swath`, `python -m ncei.download`,
or `python -m jamstec.multibeam`. Only the legacy download scripts still in
`ncei/code/` remain outside these packages; see `AGENTS.md`.

## References

- `.trellis/spec/backend/pipeline-design-decisions.md` (R2 classifier
  decision, shared-helper consolidation).
- `docs/code_archive.md` (removed code and old-to-new path mappings).
