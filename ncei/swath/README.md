# Rebuild downloaded multibeam cruises

Run from the repository root. The streaming chain decodes one source file at a
time, applies the current sounding selection, and retains the 1-arcmin cruise
cells. Raw sources and existing products remain read-only.

```bash
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
export NUMEXPR_NUM_THREADS=1 POLARS_MAX_THREADS=1
python -m ncei.swath census --output-root ncei/derived/swath_rebuild_check/example
python -m ncei.swath run --cruises RR0913 --workers 8 \
  --output-root ncei/derived/swath_rebuild_check/example
python -m ncei.swath run --cruises RR0913 --workers 8 --resume \
  --output-root ncei/derived/swath_rebuild_check/example
python -m ncei.swath coverage --output-root ncei/derived/swath_rebuild_check/example
```

Omit `--cruises` to process every platform-tree cruise with `status=ok` in
`ncei/manifests/round2_download_log.parquet`. Explicit cruise IDs retain their
supplied order; otherwise RR0913 is processed first when present. `--workers` controls concurrent source-file decoders within a
cruise, with a positive worker count. A batch stops before its next cruise when data2 has less
than 300 GB free.

The default raw roots are `ncei/raw_round2/platforms_tree` and
`/mnt/data1/pub/ship/ncei/raw_round2/platforms_tree`. Replace them with repeatable
`--raw-root PATH` arguments. Both `<cruise>/` and `<ship>/<cruise>/` layouts are
resolved. Historical extraction manifests supply existing filekeys and
ordinals. New keys use the SHA-256 prefix of the path relative to the platform tree.
A file present in both roots is read once, preferring the first root.

## Source formats and quality

`.kmall`, `.gsf` and `.rec` select MB261, MB121 and MB41, respectively, with or
without `.gz`. A SeaBeam file labeled MB43 whose decoded header contains an
[SB2100RW record label](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbf_sb2100rw.h#L95)
uses MB41. This matches [MB-System's .rec format](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mb_format.c#L1706-L1725);
an explicit `.mb43` suffix alone forces 43 in `mbformat`. Historical filekeys
and ordinals remain unchanged.

MB43, MB56, MB59, MB94, MB183 and MB261 include the numeric MBIO flag `F` in the U3
listing. U0 membership still defines `good`. Among the remaining U3 rows,
`F == 1` is `null`; a set low bit and a reason bit in `0xFC` are `flagged`;
otherwise the state is `unknown`. This follows the pinned version's
[MBIO flag tests](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mb_status.h#L428-L459).
The source-to-flag rules below use MB-System 5.8.3beta16-1d9a52ce+48093946.

| Format | Source fields read by MB-System |
| --- | --- |
| MB43 | The [binary reader](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbr_sb2100bi.c#L1152-L1169) reads a quality character. [SeaBeam extraction](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbsys_sb2100.c#L208-L221) maps space or newline to 0, `0` to 1, and `Q`/`E`/`F` to sonar/manual/filter flags. |
| MB56 | The [EM300RAW reader](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbr_em300raw.c#L2239-L2246) sets null for zero raw depth and good otherwise. It stores the sonar quality byte separately. [Simrad extraction](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbsys_simrad2.c#L2518-L2529) leaves unoccupied beam slots null. |
| MB59 | The [processing-format reader](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbr_em710mba.c#L3645-L3662) reads the stored signed MBIO flag byte. A non-null flag stays flagged even when depth is NaN. |
| MB94 | The [XSE reader](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbsys_xse.c#L605-L619) maps quality 1 to good, the other values below 8 to sonar flags, 10 to manual, 20 to filter, and 8 and the remaining values to null. |
| MB183 | The [HSDS2 processing-format reader](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbr_hsds2lam.c#L286-L295) reads the stored `pr_beamflag` bytes; [extraction](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbsys_atlas.c#L406-L417) exposes them as MBIO flags. |
| MB261 | The [KMALL reader](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbr_kemkmall.c#L2289-L2297) uses the stored byte if `beamflag_enabled == 1`. [Otherwise](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbr_kemkmall.c#L2370-L2385), detection type ≥2 is null, type 1 or quality factor [above 50](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbsys_kmbes.h#L181) is sonar flagged, and other detections are good. |

MB162, MB163, MB201 and MB51 remain unsupported; their reasons are
recorded in `census.parquet`. `.xyz.gz` and numbered `.d<digits>.gz` files
remain unidentified.


For a separate code worktree, pass the existing data checkout and all external
inputs as absolute paths:

```bash
python -m ncei.swath run --data-root /mnt/data2/00-Data/ship \
  --ledger /mnt/data2/00-Data/ship/ncei/manifests/round2_download_log.parquet \
  --raw-root /mnt/data2/00-Data/ship/ncei/raw_round2/platforms_tree \
  --raw-root /mnt/data1/pub/ship/ncei/raw_round2/platforms_tree \
  --exclude-pings /mnt/data2/00-Data/ship/ncei/derived/swath_rebuild_check/reference_final/excluded_pings.parquet \
  --output-root /mnt/data2/00-Data/ship/ncei/derived/swath_rebuild_20261112 \
  --workers 32
```

`--data-root` supplies the MB-System environment at
`ncei/derived/mbsystem_environments/5.8.3beta16-1d9a52ce+48093946/`, historical
extraction keys, and review records. `--ledger`, `--exclude-pings`, repeatable
`--raw-root`, and `--output-root` can each point outside the code checkout.
`coverage` accepts `--strict-path` and `--regions-yaml` for its two references.

## Selection and aggregation

The current selection requires `point_check_pass_basic`, native quality
`good`, and `valid_ping_navigation`. It excludes the 19 source pings confirmed
invalid in the HNRO07RR and HNRO05RR navigation reviews. Exact exclusion keys
are `filekey`, `ping_navigation_record_index`, `epoch_us`, and
`native_ping_counter`. Use `--exclude-pings TABLE.parquet` to provide a table
with these four columns. `--no-exclusions` reproduces the numerical navigation
selection for comparison.

Source navigation is read using `mblist -P1 -L0 -U3 -OMNXYzH` without `-MA`.
Beam listings use `-MA -U3/-U0 -OMN#XYzH`. U0 membership defines native good
quality. Navigation joins use integer UTC microseconds and native ping
counter. Repeated counters at different times remain distinct. Missing keys,
duplicate identities, inconsistent order, and U0/U3 value disagreement fail
the source file. MB84 requires its original uncompressed filename's `.prj`.

Beam longitude is normalized to `[-180, 180)`. The basic checks accept finite
longitude and latitude, latitude in `[-90, 90]`, and positive depth up to
11,500 m. Cruise-wide depth sign follows the 10-25 convention: at least 95%
negative finite depths, including zeros in the denominator, flips the sign;
otherwise it is unchanged. Numerical source navigation rejects nonfinite,
out-of-range, and exactly `(0, 0)` coordinates. No radius or speed threshold
enters selection.

Temporary parquet shards retain candidate longitude, latitude, and raw depth
for both possible depth signs. Once all files complete, the cruise depth sign
is applied and `ncei.trackline.file_cells.aggregate_track_file` computes the
same 23 output columns as the 10-25 official product, including the median of
all selected soundings, the median of unique exact triples, and duplicate
ratio. Large cruises are partitioned by complete cells before invoking that
aggregator, so one cell's soundings and their order are preserved. Temporary files live under `<output-root>/_tmp/<cruise>/` and are removed
after the cruise checkpoint is written. No staging or L1 products are written
by `run`.

For multiple supported formats, each format's file ping-time intervals are
merged into a union and the unions are intersected pairwise. Temporal overlap
sets cruise status `format_overlap` and produces no L2. Non-overlapping formats
share one L2 with sorted labels such as `ncei_mb41_mb58` and `mb41_mb58`.
Unsupported files remain listed and the supported files can produce L2.
A supported decoding failure sets cruise status `failed`, produces no L2, and
the batch proceeds to the next cruise. Exceptions and their tracebacks are
retained in `files.parquet`. A cruise with no sources or only unsupported
sources has status `no_usable_files`.

When gzip reports corrupt compressed data, the file's SHA-256 and byte size
are compared with its successful platform-tree download record. If both
match, the file has status `source_gzip_corrupt` and the other files can
produce L2. A mismatch or missing download record sets `download_mismatch`,
blocks the cruise L2, and enters `download_mismatches.parquet` for redownload.
The original gzip error remains in `error_detail`. Cruise summaries record
`n_source_gzip_corrupt` and `n_download_mismatch`.

## Products

| Path below the output root | Contents |
| --- | --- |
| `cells_1min/<cruise>.parquet` | Official 23-column cruise-cell contract |
| `files.parquet` | Source keys, paths, formats, status, raw bytes, beam/quality/selection counts, ping-time bounds in UTC integer microseconds |
| `cruises.parquet` | Cruise status, counts, format intervals and overlaps, MB-System version and environment path, elapsed seconds, the former stage-36 source fields |
| `download_mismatches.parquet` | Files needing redownload, with source URLs, expected and observed sizes and SHA-256 |
| `run_parameters.json` | Raw roots, selection policy and rule, exclusion-table path and SHA-256, MB-System environment and change history, code commit |
| `run_invocations.jsonl` | Append-only invocation times, cruise and forced-rerun lists, ledger paths, workers, resume settings and code commit |
| `excluded_pings.parquet` | The default 19 confirmed-invalid source ping identities |
| `hnro14rr_sensitivity_beams.parquet` | 11,816 diagnosed beam identities, excluded from the default selection rules |
| `census.parquet` | Cruise/format file counts, bytes, supported status, unsupported reason and format correction |
| `coverage_vs_strict_primary.parquet` | Global and six-region unique-cell coverage against the strict layer |
| `_completed/<cruise>` | Completed cruise marker used by `--resume` |

`cruises.parquet` includes `formats`, per-format file and beam counts in
`format_counts`, each format's merged `intervals_us`, and pairwise
`format_overlaps`. `format_overlap_us` sums pairwise overlap durations.
A shared endpoint counts as overlap even when the duration is zero.
`n_pass_basic`, `n_selected_basic_native_good`,
`n_selected_before_exclusions`, `n_excluded_selected_beams`, and `n_selected`
record the successive selection counts. `n_excluded_beams` counts all beams
belonging to the listed invalid pings, including already rejected beams.

`--resume` requires matching input roots, selection, exclusion-table contents,
and aggregation parameters. Each invocation can extend the cruise list;
completed cruises are skipped and an incomplete cruise is rebuilt from its raw files. Interrupted
manifest updates are recovered from `_checkpoints/`. Workers may change on
resume. Existing L2 files are replaced only while rebuilding an incomplete
cruise in that run's output directory.

`run_parameters.json` also records the HNRO14RR sensitivity-table path and
SHA-256. The invocation record retains each requested cruise list separately.

The verified switch from the original MB-System environment to
`5.8.3beta16-1d9a52ce+48093946` is permitted on resume. MB56 and MB57
samples decode with the patch. The six comparison formats have 18 of 18
byte-identical listings, as recorded in the
[MB-System verification report](../../.trellis/tasks/11-12-swath-streaming-rebuild/mbsystem_fix.md).
`run_parameters.json` records this evidence and the previous environment.
When manifests are published, cruise rows written before the switch retain
the original environment; newly processed rows record the patched one.

Use `run --rerun-cruises ID [ID ...]` or `run --rerun-cruises PATH` to rebuild
only the given cruises in an existing output root. A list file contains
whitespace- or comma-separated cruise IDs. This option implies `--resume`
and takes the place of `--cruises`. Before rebuilding each named cruise it
removes that cruise's completion marker, old checkpoint and L2; other cruise
products and checkpoints are retained. Use the same input roots, exclusions,
and aggregation parameters as the original run.

## Recreate checked soundings on demand

```bash
python -m ncei.swath points --cruise NT05-06 \
  --output-root ncei/derived/swath_rebuild_check/points
python -m ncei.swath points --cruise HNRO07RR \
  --files 9cc351d9386a1a84 \
  --bbox -0.1 -0.1 0.1 0.1 \
  --output-root ncei/derived/swath_rebuild_check/local_points
```

`points_checked/<cruise>.parquet` retains all decoded soundings, their quality
and checks, using the 10-25 `points_checked` column contract. Its selection
boolean applies the current ping exclusions. File and geographic restrictions
limit the delivered rows; cruise-wide depth sign and original point ordinals
are retained. `--files` accepts filekeys, filenames, historical relative paths,
or absolute source paths. Bounds are west, south, east, north and include both
endpoints. The command reads all supported files to preserve whole-cruise
point indices and depth-sign semantics. Rejected rows remain in the delivered
point table.

Historical revision commands and stage-number aliases were removed; their
products remain at their original locations. Removed code can
be retrieved using the commit recorded in `docs/code_archive.md`.
