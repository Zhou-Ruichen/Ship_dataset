# Rebuild downloaded multibeam cruises

Run from the repository root. The streaming chain decodes one source file at a
time, resolves source versions, applies sounding and navigation checks, and
writes 1-arcmin cells for both the cruise and its individual source files.
Raw sources and the 20261112 product remain read-only.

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
cruise, with a positive worker count. `--concurrent-cruises N` (default 1) processes up to N cruises at
once, each with its own pool of `--workers` processes; per-file cells and cell
partitions of large cruises are also aggregated in the pool. Outputs do not
depend on either setting (RR0913 and 2003_Amundsen identical at 1×32 and 2×16).
`--scratch-root DIR` puts the transient decompressed source and MB-System
listings of each file under `DIR/<cruise>/` (for example `/dev/shm/swath`)
instead of the output `_tmp/`; selected-sounding shards stay in `_tmp/`.
This removes most write traffic on the output disk and does not change
outputs (RR0913 identical). A batch stops before its next cruise when data2 has less
than 300 GB free.

The default raw roots are `ncei/raw_round2/platforms_tree` and
`/mnt/data1/pub/ship/ncei/raw_round2/platforms_tree`. Replace them with repeatable
`--raw-root PATH` arguments. Both `<cruise>/` and `<ship>/<cruise>/` layouts are
resolved. Historical extraction manifests supply existing filekeys and
ordinals. New keys use the SHA-256 prefix of the path relative to the platform tree.
A file present in both roots is read once, preferring the first root.

To combine archives, repeat `--archive NAME LEDGER ROOT`. When supplied, the
listed archives define the inputs. NCEI can use multiple roots with one
ledger. Explicit NCEI IDs stay unchanged. MGDS uses `mgds:<survey>` and
PANGAEA uses `pangaea:<DOI suffix>`.

```bash
python -m ncei.swath run \
  --archive ncei ncei/manifests/round2_download_log.parquet ncei/raw_round2/platforms_tree \
  --archive mgds /mnt/data3/ship_raw/mgds_20261205/mgds_download_log.jsonl /mnt/data3/ship_raw/mgds \
  --archive pangaea /mnt/data3/ship_raw/pangaea_slow_20261204/pangaea_download_log.jsonl /mnt/data3/ship_raw/pangaea \
  --cruises RR0913 mgds:VANC07MV pangaea:939822 --workers 8 \
  --output-root /mnt/data3/ship_work/swath_multi_archive/example
```

MGDS reads the latest record per `data_uid` from its JSONL log. PANGAEA reads
the latest record per DOI and binary download URL, including logs from the
pilot. Both readers require `status=ok`, a completed file under the archive
root, and matching byte size and SHA-256. A running download can contribute
its completed files. Keep a log snapshot when comparing repeat runs, and use
`--rerun-cruises` to rebuild a completed cruise after more files arrive.
MGDS `.mbNN.gz` uses its suffix's format number. PANGAEA `.sda` and `.s7k`
appear in `census` as unsupported. `files.parquet` retains the archive label,
SHA-256, source URL, ship and sonar where known, and the MGDS file licence.

## Source formats and quality

`.kmall`, `.gsf` and `.rec` select MB261, MB121 and MB41, respectively, with or
without `.gz`. A SeaBeam file labeled MB43 whose decoded header contains an
[SB2100RW record label](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbf_sb2100rw.h#L95)
uses MB41. This matches [MB-System's .rec format](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mb_format.c#L1706-L1725);
an explicit `.mb43` suffix alone forces 43 in `mbformat`. Historical filekeys
and ordinals remain unchanged.

Every U3 listing includes the numeric MBIO flag `F`. For MB43, MB56, MB59,
MB94, MB183 and MB261 the flag also classifies the non-good rows below.
Finite-depth U0 membership defines `good`. Among the remaining U3 rows,
`F == 1` is `null`; a set low bit and a reason bit in `0xFC` are `flagged`;
otherwise the state is `unknown`. This follows the pinned version's
[MBIO flag tests](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mb_status.h#L428-L459).
The source-to-flag rules below use MB-System 5.8.3beta16-1d9a52ce+48093946+readfix.

| Format | Source fields read by MB-System |
| --- | --- |
| MB43 | The [binary reader](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbr_sb2100bi.c#L1152-L1169) reads a quality character. [SeaBeam extraction](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbsys_sb2100.c#L208-L221) maps space or newline to 0, `0` to 1, and `Q`/`E`/`F` to sonar/manual/filter flags. |
| MB56 | The [EM300RAW reader](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbr_em300raw.c#L2239-L2246) sets null for zero raw depth and good otherwise. It stores the sonar quality byte separately. [Simrad extraction](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbsys_simrad2.c#L2518-L2529) leaves unoccupied beam slots null. |
| MB59 | The [processing-format reader](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbr_em710mba.c#L3645-L3662) reads the stored signed MBIO flag byte. A non-null flag stays flagged even when depth is NaN. |
| MB94 | The [XSE reader](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbsys_xse.c#L605-L619) maps quality 1 to good, the other values below 8 to sonar flags, 10 to manual, 20 to filter, and 8 and the remaining values to null. |
| MB183 | The [HSDS2 processing-format reader](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbr_hsds2lam.c#L286-L295) reads the stored `pr_beamflag` bytes; [extraction](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbsys_atlas.c#L406-L417) exposes them as MBIO flags. |
| MB121 | `GSF_IGNORE_PING` flags the otherwise usable soundings as manual edits. The source ping and navigation remain available for version matching; its soundings do not appear in U0. |
| MB261 | The KMALL reader uses stored flags only when an MB-System `#XMB` datagram is present and `beamflag_enabled == 1`. Otherwise, detection type ≥2 is null, type 1 or quality factor above 50 is sonar flagged, and other detections are good. |

Records without bathymetry retain their source navigation and emit no U3
or U0 soundings. The [readfix report](../../.trellis/tasks/11-20-swath-standard-qc/mbsystem_patch.md)
describes the local MB-System changes and their source-file checks.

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
  --output-root /mnt/data2/00-Data/ship/ncei/derived/swath_rebuild_example \
  --workers 32
```

`--data-root` supplies the MB-System environment at
`ncei/derived/mbsystem_environments/5.8.3beta16-1d9a52ce+48093946+readfix/`, historical
extraction keys, and review records. `--ledger`, `--exclude-pings`, repeatable
`--raw-root`, and `--output-root` can each point outside the code checkout.
Pass `--mbsystem-environment PATH` to select a different build for `run` or
`points`. The path contains `bin/gzip` and `build/mbsystem/src/utilities/`.
`run_parameters.json` records the environment path and version. To resume a
run started with a different environment, pass its original path explicitly;
use a new output root to change environments.
`run`, `points`, and `census` require an explicit output root outside the
20261112 product. `coverage` accepts `--strict-path` and `--regions-yaml`
for its two references and only prints the results when reading the 20261112
product directly.

## Source versions

- Prefer filenames with processing suffixes (`p`, `pp`, `.ed`, `.ed.ed`)
  over explicit processed GSF, MB57/MB59 without edit suffixes, and raw
  files, in that order. More edit suffixes take priority; at the same edit
  level MB43 takes precedence over MB41. A trailing `p` after a numeric
  timestamp, `ShipName`, `.all` or `.rec` is an edit marker. Elsewhere it
  needs a same-directory filename without the suffix.
- Within one directory, removing the compression and format suffixes, edit
  suffixes, and `_raw`/`processed_`/`_processed` markers identifies the same
  line. The preferred version replaces all pings in its closed source
  time interval padded by `--version-interval-margin-seconds` (default
  1 s on each end, based on the 203–312 ms CC_BlockA00 timing differences).
  From the lower version retain pings outside this interval.
  For example, EW0202 pairs `00020319074010.mb183` and `00020319074010p.mb183`; AMAT02RR has
  `stem_raw.all.mb56`, `stem.mb57`, `stemp.mb57`, and NBP0001 has
  `NBP0001.d055.22.mb41` and `NBP0001.d055.22.ed.mb43`.
- `level_00/<cruise>_RAW_<sonar>` and
  `level_01/<cruise>_PROCESSED_<sonar>_{OET,INKFISH}` identify the
  same sonar when the prefix, sonar model and any other qualifiers agree.
  NA176 pairs EM302 `.all` with OET `.gsf`; DG2301_Leg4 pairs EM124
  `.kmall` with INKFISH `.gsf`; EX EM304 `.kmall` and OER `.gsf` use
  the archived line number and start time within that sonar identity,
  independent of the `_EM304` suffix or the cruise tag in the filename.
  A model-specific directory such as `em120`
  or `reson8101` also identifies the sonar for the files within that
  directory. Compare different line names only within these established
  identities, using one-to-one UTC ping matches within 1 ms, preferring
  exact times. Unrelated directories or sonar identities never merge on
  timestamp alone.
- A same-line conversion without an explicit processing label is lower
  priority than the sonar file unless there is processing evidence. Evidence
  includes manual/filter MBIO flag kinds absent from the raw file, GSF
  `TIDE_COMPENSATED=YES`, `DEPTH_CALCULATION=CORRECTED`, `RAY_TRACING=YES`,
  nonzero non-null tide correctors, or GSF ignore-ping bits. For example,
  CC_BlockA00 `stem.gsf.mb121` has documented tide compensation and takes
  precedence over `stem.XTF.mb84` within its interval. This does not assume
  a common tidal datum or change source timestamps.

`files.parquet` records the version role and source/adopted/replaced ping
counts. `version_pairs` on the lower-ranked file records the preferred
filekey, preferred interval, and the minimum, median and maximum signed
offset (nearest preferred time minus lower-version time, µs). `cruises.parquet`
has `n_adopted_pings_<role>` totals before sounding and navigation filtering.
Cross-format time overlaps remain diagnostic fields and do not block L2.
Use `--no-version-selection` to compare results without replacement.

## Selection and aggregation

The current selection requires `point_check_pass_basic`, native quality
`good`, and `valid_ping_navigation`. It excludes the 19 source pings confirmed
invalid in the HNRO07RR and HNRO05RR navigation reviews. Exact exclusion keys
are `filekey`, `ping_navigation_record_index`, `epoch_us`, and
`native_ping_counter`. Use `--exclude-pings TABLE.parquet` to provide a table
with these four columns; TSV input uses the same keys. `--no-exclusions` reproduces the numerical navigation
selection for comparison.

Source navigation is read using `mblist -P1 -L0 -U3 -OMNXYzH` without `-MA`.
Beam listings use `-MA -U3 -OMN#XYzHFDG` and `-MA -U0 -OMN#XYzH`.
Match U3 groups to navigation in source record order using UTC microseconds,
the native ping counter, and the reset of the beam index. The good U3 flag
slots identify the corresponding U0 rows in that same order. Repeated
navigation keys are discarded only when the two beam listings and navigation
are identical. Signed `nan` values are read; a nonfinite depth in U0 rejects
that sounding rather than the file. MB84 reads `NavUnits` from the XTF header:
longitude and latitude in degrees need no `.prj`; projected coordinates in
metres require the original uncompressed filename's `.prj`. A missing
projection leaves the file `failed` with zero cells.
For degree-coordinate XTF, the file manifest compares the number of complete
type-2 bathymetry packets with the number of listed pings. A short listing
is `decoded_partial`; its diagnostics appear in `files.parquet`. Its soundings
do not enter file or cruise cells, and its incomplete coverage cannot replace
readable pings from another version.
For degree-coordinate XTF, a negative listed source time is retained as
`invalid_source_time` for record alignment only. It is excluded from version
coverage and gridding, and the file is marked `decoded_partial`.

Beam longitude is normalized to `[-180, 180)`. The basic checks accept finite
longitude and latitude, latitude in `[-90, 90]`, and positive depth up to
11,500 m. Cruise-wide depth sign follows the 10-25 convention: at least 95%
negative finite depths, including zeros in the denominator, flips the sign;
otherwise it is unchanged. Numerical source navigation rejects nonfinite and
out-of-range coordinates, exactly `(0, 0)`, and latitude exactly −90°
(placeholder fixes in MB15 RC2614 and RC2711). For consecutive valid fixes
with a positive time difference, calculate great-circle distance divided
by elapsed time. Reject the ending ping for speed above
`--max-navigation-speed-kmh` (default `100`; `0` disables rejection). Over 30 cruises, 40, 60 and 100 km/h removed the same soundings from cells with leave-one-out residuals above 1 km, while 40–100 km/h segments were mostly short-interval jitter (RR0913 median displacement 1.82 m); see `.trellis/tasks/11-20-swath-standard-qc/param_study.md`. This
check uses source record order and does not bridge invalid or non-increasing
navigation. An isolated displaced fix can reject both that fix and the
return-to-track fix. The file manifest records the number of measured
segments, rejected pings, speed P25/P50/P75/P95/P99, and maximum in km/h.

The r4 processing profile also enables local navigation continuity. For each
numerically valid fix, take the componentwise median of unit Cartesian
positions within 120 seconds on either side, normalize it back to the
sphere, and measure its great-circle distance from the fix. At least three
valid fixes are required. Reject a distance above the configured 100 km
position tolerance plus travel at `--max-navigation-speed-kmh` during the
120-second half-window (103.333 km at the default speed). This bridges
invalid fixes and removes short displaced clusters whose internal speeds
are small. It assumes a local majority of valid positions. Cartesian
positions handle the date line and high latitudes without latitude or
format-specific branches.

`--navigation-window-seconds 0` keeps r3 navigation selection; it is the
default without a processing profile. `--max-navigation-speed-kmh 0`
disables both navigation checks. The manifest keeps adjacent-speed
statistics separate from `n_navigation_continuity_rejected_pings`;
`n_invalid_navigation_pings_after_speed` counts the union of both checks
and numerically invalid fixes.

In the absence of an already applied edit version, apply an adjacent
same-name `.esf` if the `.par` file enables it (`EDITSAVEMODE 1`). The
source's terminal `.mbNN` archive label can be omitted from sidecar names,
as with KN145L4's `sb199411191020.rec.mb41.gz` and `.rec.par`/`.rec.esf`.
ESF edits match source time, beam number and repeated-time ping
multiplicity. Both flagging and restoration of finite soundings are counted
on adopted pings. Use `--no-archive-esf` to omit archived edits.

`mbclean` is off by default. Add `--mbclean-arg=OPTION` for each option
(for example, `--mbclean-arg=-B10/500` in a test). It only runs on raw
files with adopted pings. The input is linked or decompressed in a temporary
directory, with a copy of the enabled archived ESF when present. The final
ESF is applied to the native flags. No input-directory files are created.

Temporary parquet shards retain candidate longitude, latitude, and raw depth
for both possible depth signs, and UTC ping time if writing file cells. Once all files complete, use the depths from
adopted pings to determine the cruise depth sign. Both products use
`ncei.trackline.file_cells.aggregate_points` for the original 23 columns
and add linearly interpolated `q25_depth_m` and `q75_depth_m`. Large cruises
are partitioned by complete cells so each cell keeps its sounding order.
Use `--no-file-cells` to omit per-file grid output. Temporary files live
under `<output-root>/_tmp/<cruise>/` and are removed after the checkpoint.
Formats with adopted pings contribute to L2 source labels such as
`ncei_mb41_mb58` and `mb41_mb58`.
Unsupported files remain listed and the supported files can produce L2.
For any supported format, an `mblist` exit of −11 or −6 sets file status
`mblist_crash`; the return code and diagnostics are written to
`mblist_returncode` and `error_detail` in `files.parquet`. No soundings or
version coverage from that file are used. The cruise can complete if other
files contribute soundings, with `n_mblist_crash` reported in `cruises.parquet`.
A cruise with crashes and no contributing soundings stays `failed`.
Other supported-file decoding failures still block L2. Use
`--no-isolate-mblist-crashes` for the former cruise-failure policy; the
invocation records which policy was used. A cruise with no sources or
only unsupported sources has status `no_usable_files`.

NCEI checks successful file download records against both byte size and
SHA-256 before decoding. The archive retains historical filekeys for matched
files. A corrupt gzip stream with a matching successful record has
status `source_gzip_corrupt`; the other files can produce L2. A failed
integrity check sets `download_mismatch`, blocks the cruise and enters
`download_mismatches.parquet` for redownload.

File cells and cruise cells include cross-track statistics for the same selected
soundings. `mblist D` gives `acrosstrack_m` in metres. `G` gives
`geometric_acrosstrack_angle_deg`, the arctangent of cross-track distance over
depth below the transducer. Normalize cross-track distance by the ping's
port or starboard half-width from U3 slots with finite depth and distance.
`cross_track_fraction` is signed. A sounding at the outer edge of either
half-width has absolute fraction 1.

- `min_abs_cross_track_fraction` gives the minimum known absolute fraction
  in the cell. `n_points_abs_u_gt0p75` and `median_depth_abs_u_gt0p75_m`
  count and summarize soundings with strict `|u| > 0.75`. A cell is covered
  only by such soundings when that count equals `n_points_pass`.
- `n_points_central15` and `median_depth_central15_m` count and summarize
  soundings with a finite geometric cross-track angle within ±15°.
  A sector without soundings has count zero and a null median. Soundings
  with missing geometry still contribute according to the existing selection.

## Reviewed file rules

Supply `--file-dispositions TABLE.tsv` with `cruise`, `filekey`, `disposition`
and `reason`, or `--format-overrides TABLE.tsv` with `cruise`, `filekey`,
`mb_format` and `reason`. Both tables use the identity in `files.parquet`.
A disposition beginning with `excluded` keeps the file's status and reason
in the manifest and leaves it out of decoding and version selection. A
format override sets the MB-System format before any version scans and is
recorded in `format_override_reason`. The same tables apply to `census` and
`points` when supplied.

```bash
python -m ncei.swath run --cruises RC04 NBP1208 --workers 8 \
  --file-dispositions ncei/swath/config/r4_file_dispositions.tsv \
  --format-overrides ncei/swath/config/r4_format_overrides.tsv \
  --output-root /mnt/data3/ship_work/swath_multi_archive/r4_rules
```

The r4 tables record 12 RC04 and one CE05_04 decode-consistency exclusions,
the REM-02MV `swath_boxavg` exclusion, two reviewed cross-track file
exclusions, and 122 NBP1208 MB56 overrides. Each run records the rule paths
and SHA-256 in `run_parameters.json`. Resume requires the original rule
inputs. Start a new output root when changing a table.

Use the complete r4 profile from an isolated code worktree:

```bash
taskset -c 0-15 python -m ncei.swath run \
  --data-root /mnt/data2/00-Data/ship \
  --processing-config ncei/swath/config/r4_processing.json \
  --cruises EW0301 EW0302 EW0307 EW0408 EW0409 --workers 8 \
  --scratch-root /mnt/data3/ship_work/r4_config_qc_verify/_scratch \
  --output-root /mnt/data3/ship_work/r4_swath
```

Profile paths resolve relative to the JSON file. Explicit command-line
options override profile values; `--no-exclusions` also overrides its ping
table. Without the profile, existing r3 flags and default selection remain
available. The profile selects the file/format tables, the 26 exact ping
exclusions (frozen 19 plus seven reviewed pings), the eight standard beam
edits, and the local navigation parameters.

`--beam-edits INDEX.tsv` can load the standard edits independently. Its
columns are `cruise`, `filekey`, `par`, `esf`, `sha256`, and `reason`; the
controlled r4 index adds byte and edit counts. PAR and ESF paths resolve
relative to the index. The PAR must enable its named ESF with
`EDITSAVEMODE 1`. The loader checks ESF SHA-256 before decoding. The eight
ESF files total 1,611,568 bytes and remain ordinary MB-System binary edit
files; each PAR is plain text. Reviewed edits apply after source-version
selection and cleaning, including to adopted processed files, and are
recorded in `reviewed_esf_path`. Archived sidecars retain their existing
`--no-archive-esf` control; indexed reviewed edits are explicit processing
inputs. The archive edit count columns include the indexed edits.

Frozen review-source locations and the sensitivity beam layout live in
`config/frozen_review_sources.json`. They retain the existing r3 output
names and the 19-ping default.

## Products

| Path below the output root | Contents |
| --- | --- |
| `cells_1min/<cruise>.parquet` | Cruise cells: original 23 columns, quartiles and cross-track statistics |
| `file_cells_1min/<cruise>/<filekey>.parquet` | Cells for each file with selected soundings, including quartiles, cross-track statistics, `filekey`, and `ping_time_start_us` / `ping_time_end_us` (UTC microseconds of the first and last contributing pings) |
| `files.parquet` | Source keys, paths, formats, status, raw bytes, beam/quality/selection counts, version and speed diagnostics, ping-time bounds and intervals in UTC integer microseconds |
| `cruises.parquet` | Cruise status, counts, format intervals and overlaps, MB-System version and environment path, elapsed seconds, the former stage-36 source fields |
| `download_mismatches.parquet` | Files needing redownload, with source URLs, expected and observed sizes and SHA-256 |
| `run_parameters.json` | Archive inputs, selection rule, rule-table paths and SHA-256, quality parameters, MB-System environment, code commit |
| `run_invocations.jsonl` | Append-only invocation times, cruise and forced-rerun lists, ledger paths, workers, resume settings and code commit |
| `excluded_pings.parquet` | The default 19 confirmed-invalid source ping identities |
| `hnro14rr_sensitivity_beams.parquet` | 11,816 diagnosed beam identities, excluded from the default selection rules |
| `census.parquet` | Cruise/format file counts, bytes, supported status, unsupported reason and format correction |
| `coverage_vs_strict_primary.parquet` | Global and six-region unique-cell coverage against the strict layer |
| `_completed/<cruise>` | Completed cruise marker used by `--resume` |

File and cruise cells from a cruise with an isolated decoder crash carry
`has_mblist_crash=True`. This is cruise-level provenance, not a per-cell
estimate of missing coverage. An absent flag in older grid files is read
as false by `qc`.

`cruises.parquet` includes `formats`, per-format file and beam counts in
`format_counts`, each format's merged `intervals_us`, and pairwise
`format_overlaps`. `format_overlap_us` sums pairwise overlap durations.
A shared endpoint counts as overlap even when the duration is zero.
`n_pass_basic`, `n_selected_basic_native_good`,
`n_selected_before_exclusions` and `n_excluded_selected_beams` describe basic,
native, numerical-navigation and exact ping checks. New count columns then
record version replacement, removal/restoration by archived ESF and mbclean,
and speed rejection, in that order. `n_selected` is the final count.
`n_excluded_beams` includes all soundings on the reviewed invalid pings.

`--resume` requires matching input roots, selection, rule and exclusion tables,
quality settings, aggregation parameters and MB-System environment.
Each invocation can extend the cruise list;
completed cruises are skipped and an incomplete cruise is rebuilt from its raw files. Interrupted
manifest updates are recovered from `_checkpoints/`. Workers may change on
resume. Existing L2 files are replaced only while rebuilding an incomplete
cruise in that run's output directory.

`run_parameters.json` also records the HNRO14RR sensitivity-table path and
SHA-256. The invocation record retains each requested cruise list separately.

Use a new output root when changing the MB-System environment or quality
settings. The 20261112 run remains at its original location.

Use `run --rerun-cruises ID [ID ...]` or `run --rerun-cruises PATH` to rebuild
only the given cruises in an existing output root. A list file contains
whitespace- or comma-separated cruise IDs. This option implies `--resume`
and takes the place of `--cruises`. Before rebuilding each named cruise it
removes that cruise's completion marker, old checkpoint and L2; other cruise
products and checkpoints are retained. Use the same input roots, exclusions,
and aggregation parameters as the original run.

## Cross-archive survey groups

```bash
python -m ncei.swath survey-groups \
  --input-root ncei/derived/swath_rebuild_20261120 --input-root path/to/increment \
  --ncei-ledger ncei/manifests/round2_download_log.parquet \
  --survey-metadata path/to/survey_metadata.tsv --output path/to/survey_groups.parquet
```

`survey-groups` joins files and cruise manifests. Matching SHA-256 and size,
or the same ship and sonar with overlapping UTC ping intervals, connect
cruises from different archives. The table records the archive, cruise,
group ID, evidence, linked cruises, and adoption decision. It adopts one
version with usable cells per group using the swath file version priorities.
For equal priority, it keeps the cruise with more cells, then the first
cruise ID in lexical order. The group table selects whole cruise versions
for joint coverage and QC. Earlier archive products remain available by
cruise ID. A later input root supplies the inventory when a cruise ID appears
in several roots. NCEI surveys in a single-archive run each keep their own group.

`--ncei-ledger` recovers the ship and recorded digest for old NCEI manifests
when the file path and byte size match. `--survey-metadata` supplies `cruise`,
`ship`, and optional `sonar` or documented `version_role` for source metadata
missing from the manifests. Matching by time requires a known ship and sonar.
New file manifests split ping intervals at gaps of at least one day. For
legacy manifests with only a first and last time, temporal matching uses file
spans up to seven days. The longer spans include misplaced timestamps that
would connect different surveys of the same vessel. Exact content matches
use the recorded size and digest regardless of the time span.

## Cross-cruise quality control

For an incremental run, repeat `--external-cruise-cells` to add frozen reference rows
without changing their actions or including them in the output grids. Supply
one row per outside cruise and cell, with columns `cruise_id`, `cell` (the
internal encoded cell key), `depth_m` (median file-cell depth), and `sigma_m`
(median file-cell IQR divided by 1.349). These rows and the other active target
cruises each receive one vote per cell. With `--survey-groups`, active and
external cells use the adopted cruise for each group, and the whole target
group is left out. Include the active and external cruise IDs in the group
table.

The normalized reference contract accepts JAMSTEC, MGDS, PANGAEA and
NCEI together. Use unique, archive-qualified IDs such as `jamstec:survey`
and `mgds:survey`. The loader assigns cruise codes across all reference
tables together and rejects duplicate `(cell, cruise_id)` rows across
tables. A file contributing several cells still supplies one vote per
survey per cell. Different archive versions of one survey must share a
survey group; only the adopted version supplies a reference.

JAMSTEC cruise grids can be normalized by encoding their `lon_bin`,
`lat_bin` with `_common.cells.encode_cell_key`, using positive-down depth
as `depth_m`, and cell IQR / 1.349 as `sigma_m` (zero if unavailable).
Preserve the cruise identity. If only a combined JAMSTEC grid is available,
treat that grid as one reference group, never one group per file or grid
cell. This normalized JAMSTEC reference participates directly in TVU
alongside the other external surveys:

```bash
taskset -c 0-15 python -m ncei.swath qc \
  --input-root /mnt/data3/ship_work/r4_swath \
  --qc-output-root /mnt/data3/ship_work/r4_joint_tvu \
  --data-root /mnt/data2/00-Data/ship --unit file --rule tvu \
  --external-cruise-cells /mnt/data3/ship_work/references/jamstec.parquet \
  --external-cruise-cells /mnt/data3/ship_work/references/mgds.parquet \
  --external-cruise-cells /mnt/data3/ship_work/references/pangaea.parquet
```

The default requires two other independent survey groups. When a comparison
deliberately uses only one independent reference, select
`--min-other-groups 1`. A supplied JAMSTEC aggregate grid counts as one
group. The separate JAMSTEC evidence columns keep their r3 review policy;
only normalized references enter the joint TVU vote. TVU has no cruise-name
or depth-ratio special cases.

Run on a completed swath rebuild with file cells. Select the rule to apply;
each run evaluates both rules on the same evidence at each round.

```bash
python -m ncei.swath qc --input-root path/to/swath_run \
  --qc-output-root path/to/swath_qc --unit file --rule tvu \
  --survey-groups path/to/survey_groups.parquet
```

File mode can apply `--exclude-files` (TSV: `cruise`, `filekey`) and
`--exclude-file-cells` (Parquet: `cruise`, `filekey`, `cell_id`) before any
leave-one-cruise-out comparisons. The output `navigation_removed_cells.parquet`
records these removals separately from the depth QC, and `run_parameters.json`
records the exclusion input hashes.
`--exclude-cruise-files` accepts a TSV with `cruise`, `filekey` and `reason`,
including files with zero cells. The file list must match the source ledger
for each excluded cruise. `cruise_removed_cells.parquet` records the affected
cells, which never contribute to the leave-one-cruise-out reference.

The residual is the unit's positive-down median depth minus the reference
depth in the same 1′ cell. For each other NCEI cruise, take the equally
weighted median of its contributing file cells. The leave-one-survey-out
reference is the median of those survey values, requiring two other survey
groups by default. Without a survey group table, each cruise is one survey.
The JAMSTEC primary ship validation grid (`ship_depth_m`) is evaluated
separately. No global bathymetry model is read.

- `tvu` uses IHO S-44 Order 2 TVU at the reference depth. Flag a cell when
  `|r| > 2√2 × TVU`; a unit with at least 20 comparable cells and at least
  50% flagged is excluded. With at least 20 comparable cells, a median bias
  greater than TVU at the median reference depth triggers review. Review also
  covers clustered disagreement at 5% to below 50%, and bias against at least
  20 JAMSTEC cells when NCEI support is below 20. JAMSTEC evidence alone
  does not exclude cells or units.
- `jamstec` applies the JAMSTEC fixed thresholds to the NCEI leave-one-cruise-out
  evidence: at least 50 comparable cells for exclusion at `|median| ≥ 500 m`
  or review at `50 ≤ |median| < 500 m`. It marks high variance for
  `|median| < 50 m` with `RMSE ≥ 500 m`; it has no cell-level exclusion rule.
- Review retains the unit. A new whole-unit exclusion removes that unit from
  the next round's references. Stop when no additional units are excluded or
  the round limit is reached. For TVU, remove inconsistent cells of retained
  units using the last decision round. The final residual comparison is a
  new calculation on retained cells and does not trigger more exclusions.

`config/cross_cruise_qc.json` sets both policies and the tier definitions.
Use `--config`, `--min-other-groups`, or `--max-rounds` for a separate
comparison. The production default (user decision 2026-11-20) is the TVU rule
with reference-capped cell spread: `tvu.use_cell_iqr` and
`tvu.cap_own_sigma_at_reference` are `true`. Set `use_cell_iqr` to `false`
for the TVU-only rule. With cell spread, the cell difference is compared against
`k × sqrt(2 × TVU(d)² + σ_own² + σ_ref²)`, with
`k = tvu.spread_difference_multiplier` (default `2`) and `σ = IQR / 1.349`.
The reference spread is the median of the other cruise spreads, excluding
the target cruise. In file mode each reference cruise spread is the median
of its active file spreads; in cruise mode use the stored cruise-cell IQR.
Missing IQRs, including in the JAMSTEC reference, contribute zero. The
systematic-bias limit is `sqrt(TVU(median reference depth)² + median(σ_own² + σ_ref²))`
over the comparable cells. The evidence tables record the spreads and
effective limits. The JAMSTEC fixed-threshold action is unchanged.

With `tvu.cap_own_sigma_at_reference` set to `true`, both limits use
`min(σ_own, σ_ref)`, so a unit's own blunders cannot widen its tolerance
(KIWI07RR: 198 cells with |r| > 1 km pass without the cap; see
`.trellis/tasks/11-20-swath-standard-qc/cross_cruise_qc.md`). If the reference spread is
unavailable or zero, both spread terms are zero. The evidence table keeps
the uncapped input spreads and records the effective cell variance.

In files with cell ping times, join overlapping inconsistent
ping intervals. A gap greater than 120 s, or an unflagged or unsupported
cell whose first ping falls between intervals, starts another segment.
Cruise products and file products without cell times use eight-connected
inconsistent cells as a spatial approximation. A segment of at least three
cells qualifies as clustered with the default configuration.

For an existing run without file cells, use `--unit cruise` for a preliminary
comparison. The cruise medians are used as stored. File counts and spreads
are unavailable, so the A and B requirements cannot be established; the
output assigns C and sets `tier_file_evidence_available=False`.

File QC writes one cross-track diagnostic row per file after the supplied
file and cell exclusions. In each cell, each other survey contributes one
vote equal to the median of its central file-cell medians. One other survey
is sufficient. The output records `median_outer_residual_m`,
`median_central15_residual_m`, `n_outer_cells` and `n_central15_cells`.
The diagnostics are written before the depth QC rounds. TVU and JAMSTEC
continue to use the original all-sounding cell depths. Frozen external
reference rows can supply `median_depth_central15_m` to participate in the
central reference.

| Path below `--qc-output-root` | Contents |
| --- | --- |
| `file_cross_track_diagnostics.parquet` | Outer and central residual medians and comparable-cell counts per file, when the input includes cross-track medians |
| `evidence/round_*.parquet` | Unit cells with a JAMSTEC match or at least one other NCEI cruise; unsupported residuals are null |
| `segments/round_*.parquet` | Inconsistent NCEI segments, ordering basis, grid bounds and cell ping bounds when available |
| `actions_by_round.parquet`, `unit_actions.parquet`, `rounds.parquet` | Both decisions with the measured predicates; final dispositions and retained counts; per-round counts |
| `removed_cells.parquet` | Excluded unit cells and cells individually removed by TVU |
| `cells_1min/<cruise>.parquet`, `combined_cells_1min.parquet` | Retained file medians merged equally per cruise and then equally across cruises; file-based coverage/spread, tiers and vertical datum flags |
| `residual_summary.parquet`, `run_parameters.json` | Before and after residual distributions, including a same-cell comparison; input paths, configuration and hash, code commit, and termination reason |

Grids flag depths ≤200 m and contributions with `TIDAL_DATUM=UNKNOWN` or
missing datum/processing metadata as having unharmonized vertical datum.
Gridding applies no vertical datum conversion.
QC propagates `has_mblist_crash` from the actual input grids to unit actions
and retained grids. A combined cell is flagged when any retained contributor
carries the flag. The flag does not change residual thresholds or tiers.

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
boolean applies basic, native, numerical-navigation and exact ping checks.
This is a decoded sounding diagnostic, not the source-version and ESF-filtered
selection used by `run`. File and geographic restrictions
limit the delivered rows; cruise-wide depth sign and original point ordinals
are retained. `--files` accepts filekeys, filenames, historical relative paths,
or absolute source paths. Bounds are west, south, east, north and include both
endpoints. The command reads all supported files to preserve whole-cruise
point indices and depth-sign semantics. Rejected rows remain in the delivered
point table.

Historical revision commands and stage-number aliases were removed; their
products remain at their original locations. Removed code can
be retrieved using the commit recorded in `docs/code_archive.md`.
