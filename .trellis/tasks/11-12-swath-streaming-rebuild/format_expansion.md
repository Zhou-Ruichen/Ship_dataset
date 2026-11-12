# 格式支持扩充与定向重跑

2026-11-12。在主工作树修改，MB-System 仍为 5.8.3beta16 / 1d9a52ce。运行中的固定 worktree、systemd 单元和全量输出根未改动。数值选点仍使用同一 basic 检查、U0 good 成员、ping 导航及排除表。

## 改动范围

- 修改 `ncei/swath/sources.py`、`census.py`、`decode.py`、`pipeline.py`、`cli.py`、`README.md`。
- 新增 `_common/tests/test_swath_formats.py`，五份真实源前缀及来源说明位于 `_common/tests/fixtures/swath/`（约 528 KiB）。
- 新增本报告；评估输出留在 `ncei/derived/swath_format_assessment/`。未提交 git。

`.kmall(.gz)`、`.gsf(.gz)`、`.rec(.gz)` 分别识别为 MB261、MB121、MB41。MB261/94/183/59/43 新增受支持。`.d<digits>.gz` 和 `.xyz.gz` 不新增识别。MB56、162/163、201/51 的不支持原因进入 census。SB2100RW 记录头优先于 `.mb43`，历史 key/ordinal 保留；census 和 files 增加 `format_correction`。

`run --rerun-cruises ID [ID ...]` 或 `run --rerun-cruises LIST_FILE` 接受 ID 或逗号/空白分隔的清单文件，隐含 `--resume`，逐航次删除完成标记、旧 checkpoint 和 L2 后重建。其他航次的产品和 checkpoint 保留。每次调用在 `run_invocations.jsonl` 记录重跑航次及当前提交。

## 质量映射

MB43、MB59、MB94、MB183、MB261 的 U3 增读 MBIO 数字标志 F。U0 成员仍为 good；其余声束中 F=1 为 null，最低位与 `0xFC` 原因位都非零时为 flagged，其他为 unknown。依据固定版本的 [MBIO 标志宏](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mb_status.h#L428-L459)。NaN 深度不覆盖带原因的标志，basic 检查仍排除非有限深度；现有九种格式保持原读取行为。

| 格式 | MB-System 5.8.3beta16 的源质量映射 |
| --- | --- |
| MB43 | [读取质量字符](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbr_sb2100bi.c#L1152-L1169)，[空格/换行→0，字符 0→1，Q/E/F→声呐/人工/滤波标记](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbsys_sb2100.c#L208-L221)。 |
| MB59 | [读取处理文件存储的有符号 MBIO 标志字节](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbr_em710mba.c#L3645-L3662)。 |
| MB94 | [XSE quality=1→0；其余 <8→声呐标记；10→人工；20→滤波；8 或其他值→null](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbsys_xse.c#L605-L619)。 |
| MB183 | [读取文件存储的 pr_beamflag](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbr_hsds2lam.c#L286-L295)，[提取时直接输出](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbsys_atlas.c#L406-L417)。 |
| MB261 | [beamflag_enabled=1 时使用存储的 F](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbr_kemkmall.c#L2289-L2297)；[其他情况 detectionType≥2→null，type=1 或 qualityFactor>50→声呐标记，其余→0](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbr_kemkmall.c#L2370-L2385)，[50 的定义](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbsys_kmbes.h#L181)。 |



## 完整样本的更新后解码

`expanded_decode_samples.json` 记录以下 10 个文件的更新后解码；新格式 good 数均与测量的 U0 数一致。NBP0002 的源后缀为 MB43，按记录头纠正为 MB41。选入列为 basic + good + valid ping navigation，样本中没有个案排除 ping。

| 格式 | 航次 | 声束 | ping | 每 ping 声束:频数 | good | flagged | null | unknown | 选入 | 有限深度（m） |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| MB94 | RB0707 | 22,348 | 148 | 151:148 | 17,976 | 0 | 4,372 | 0 | 17,976 | 4146.39–4632.25 |
| MB94 | KN193-06 | 25,368 | 168 | 151:168 | 20,227 | 241 | 4,900 | 0 | 20,227 | 4289.62–4665.71 |
| MB183 | EW0405 | 12,180 | 87 | 140:87 | 12,007 | 0 | 173 | 0 | 12,007 | 525.48–898.31 |
| MB183 | EW0304 | 33,180 | 237 | 140:237 | 32,598 | 0 | 582 | 0 | 32,598 | 84.70–97.89 |
| MB43 | NBP9704B | 295,960 | 1960 | 151:1,960 | 202,934 | 26,844 | 66,182 | 0 | 202,934 | 121.19–516.39 |
| MB41 | NBP0002 | 164,925 | 2199 | 75:2,199 | 133,177 | 884 | 30,864 | 0 | 133,177 | 93.98–214.08 |
| MB59 | TN300 | 124,416 | 288 | 432:288 | 112,818 | 11,598 | 0 | 0 | 112,818 | 2072.33–2677.40 |
| MB59 | AT18-08 | 69,984 | 162 | 432:162 | 68,453 | 1,531 | 0 | 0 | 68,453 | 2560.29–2793.75 |
| MB261 | EX2104 | 36,000 | 45 | 800:45 | 34,604 | 152 | 1,229 | 15 | 34,604 | 4625.90–5063.79 |
| MB261 | EX2303 | 21,600 | 27 | 800:27 | 20,755 | 65 | 779 | 1 | 20,755 | 3848.30–4723.47 |

MB261 两个不同航次分别执行与评估相同的导航、U3、U0、F 四条 mblist 命令，均退出 0，每 ping 800 声束。具体命令及 stderr 在 `samples/mb261_*/`。原始 F=3 的 16 条声束按 MBIO 标志宏记为 unknown。完整频数如下，原记录为 `mb261_samples.json` 及 `samples/mb261_*/metrics.json`。

| 航次 | 原文件 MB | 声束 | ping | U0 | 首 UTC | 末 UTC | 有效导航/ping |
| --- | --- | --- | --- | --- | --- | --- | --- |
| EX2104 | 8.001 | 36,000 | 45 | 34,604 | 2021-07-13T02:42:55.037237+00:00 | 2021-07-13T02:51:35.908971+00:00 | 45/45 |
| EX2303 | 7.987 | 21,600 | 27 | 20,755 | 2023-06-20T01:23:34.880906+00:00 | 2023-06-20T01:29:31.900892+00:00 | 27/27 |

EX2104 的 F 值:频数：

-68:1, -66:1, -62:3, -50:1, -45:1, -44:1, -43:1, -41:1, -40:1, -39:1, -38:1, -33:2, -32:1, -31:2, -29:1, -28:2, -27:2, -26:1, -25:2, -24:1, -23:4, -22:3, -20:3, -19:4, -18:4, -17:4, -16:5, -15:2, -14:6, -13:6, -12:3, -11:3, -10:9, -9:7, -8:7, -7:7, -6:5, -5:15, -4:8, -3:15, -2:10, -1:24, 0:34,467, 1:1,229, 2:13, 3:15, 4:8, 5:4, 6:10, 7:7, 8:10, 9:2, 10:5, 11:6, 12:4, 13:3, 14:2, 15:4, 16:2, 17:6, 18:2, 19:6, 21:2, 22:2, 23:2, 26:1, 27:1, 31:1, 35:1, 37:1, 38:1, 61:1, 125:1。

EX2303 的 F 值:频数：

-58:11, -41:1, -37:1, -36:1, -33:1, -30:1, -26:1, -25:2, -22:1, -19:2, -18:2, -17:1, -16:11, -15:11, -13:12, -11:3, -10:2, -9:2, -8:1, -7:1, -6:6, -4:2, -3:3, -2:3, -1:4, 0:20,678, 1:779, 2:1, 3:1, 4:6, 5:5, 6:4, 7:4, 8:2, 9:3, 10:14, 11:2, 12:1, 14:1, 15:2, 16:1, 17:2, 18:2, 23:1, 26:1, 29:1, 41:1, 42:1, 44:1。

## failed 诊断与 gzip 完整性

checkpoint 诊断快照：2026-11-12T15:39:22.342514+00:00。该快照中 failed 航次只有 18-cruise、2005_Amundsen、2006_Amundsen。

18-cruise 没有候选源文件；原状态表达式把空源列表判为 failed，现改为 no_usable_files，测试已覆盖。

三个源文件的错误原文均为 `gzip: <原路径>: invalid compressed data--format violated`。失败发生在解压阶段，尚未执行 mblist。完整原 traceback、源路径、SHA-256 和台账字节数见 `failed_diagnosis.json`、`failed_files.parquet` 与 `failed_integrity.json`。

| 航次 | 格式 | 失败文件 | 本地字节 | 大小一致 | SHA-256 一致 | 新状态 |
| --- | --- | --- | --- | --- | --- | --- |
| 2005_Amundsen | MB58 | 0029_20050927_105941_Amundsen.all.gz | 23,711,000 | True | True | source_gzip_corrupt |
| 2005_Amundsen | MB58 | 0091_20050812_234250_Amundsen.all.gz | 9,342,053 | True | True | source_gzip_corrupt |
| 2006_Amundsen | MB58 | 0018_20060923_101931_Amundsen.all.gz | 20,930,097 | True | True | source_gzip_corrupt |

大小和 SHA-256 都一致的文件记 source_gzip_corrupt，不参与声束计数与 L2；航次其余文件可继续产出。cruises 记 n_source_gzip_corrupt。大小或哈希不一致，或没有匹配的成功下载记录，记 download_mismatch，阻止航次产出；cruises 记 n_download_mismatch，待重下列表为 download_mismatches.parquet。三个现有失败源均与台账一致，本次待重下列表为空。实际全航次重跑留待当前全量结束。

## 受影响航次

以现有全量 census 的 2,073 航次为范围。表中只统计因新增格式、后缀识别或 MB43 内容纠正而改变支持状态/解码格式的文件，容量为磁盘字节数 / 10⁹；各行航次数可重叠。未识别文件复用此前逐文件清单的格式判定，MB43 逐文件重新读取记录头。

| 更新后格式 | 受影响文件 | GB | 航次 |
| --- | --- | --- | --- |
| MB41 | 1,896 | 3.924 | 7 |
| MB43 | 5,656 | 11.621 | 17 |
| MB59 | 194 | 4.268 | 4 |
| MB94 | 39,053 | 246.385 | 72 |
| MB121 | 5,926 | 73.469 | 13 |
| MB183 | 95,928 | 46.156 | 38 |
| MB261 | 15,138 | 679.388 | 40 |

格式改动涉及 **177 航次、163,791 文件、1,065.211 GB**。其中按 SB2100RW 记录头纠正为 MB41 的有 **134 文件、4 航次、0.507 GB**。

| 记录头纠正为 MB41 的航次 | 文件数 | 字节数 |
| --- | --- | --- |
| NBP0002 | 117 | 416,848,327 |
| NBP0202 | 1 | 1,459,747 |
| NBP9705 | 1 | 1,300,405 |
| NBP9805 | 15 | 87,151,335 |

MB261 比原未识别的 `.kmall.gz` 清单增加 1 个 20,856 字节的无 gzip 文件：`RR2310/level_00/RR2310_RAW_EM124/0000_20231022_084342_ROGERREVELLE_EM124.kmall`。

逐文件在 `format_changed_files.parquet`，分航次统计在 `format_changed_by_cruise.tsv`，分原因统计在 `format_changed_by_reason.tsv`。新 census 位于评估目录的 `format_expansion_census.parquet`，未覆盖运行目录的 census。

新格式航次清单为 `format_only_cruises.txt`。加上空源状态修正与 gzip 源损坏的三个 failed 航次，去重后的 **180 航次**见 `affected_cruises.txt`。

## 验证与后续命令

`OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 POLARS_MAX_THREADS=1 /opt/miniforge3/envs/torch29/bin/python -m unittest discover -s _common/tests -v`：**77 项全部通过**。日志 `tests_format_expansion_final.log`。五份真实短样本均执行本环境 mblist；测试检查 ping 时间、声束/质量计数、深度、选点、格式纠正、空源状态、两种完整性结果的 L2 和待重下列表，以及重跑对其他航次的隔离。

主代理提交后，当前全量结束，再从该固定提交运行。保留现有数据根、台账、两个原文件根、排除表和输出根的绝对路径；添加 `--rerun-cruises /mnt/data2/00-Data/ship/ncei/derived/swath_format_assessment/affected_cruises.txt`，32 workers。该命令此处未执行。
