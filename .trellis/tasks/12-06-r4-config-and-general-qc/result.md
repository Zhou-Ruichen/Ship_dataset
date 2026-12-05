# r4 声明式配置与通用质控已完成

完成任务书四项工作。代码、配置、复现脚本和本报告位于独立 worktree `/mnt/data2/00-Data/ship_r4_config_qc_dev`，分支 `r4-config-and-general-qc`，基点 `9b13e13`；代码提交 `b9efa8b5ec4fa0ed2cbae3943a22e25cb316b94e`；本报告与复现记录在后续文档提交保存。未修改主仓、冻结 r2/r3 产物或原始数据，未执行 push。

## 声明式配置

`ncei/swath/config/r4_processing.json` 是完整入口，包含文件处置、格式覆盖、标准 ESF/PAR 编辑、精确 ping 排除和导航连续性参数。路径相对 JSON 或清单所在目录解析，显式命令行参数优先。原有 r3 参数和默认选择保留。

| 配置内容 | 核对结果 |
| --- | --- |
| D4 隔离文件 | RC04 12 件，CE05_04 1 件，身份、顺序号、相对路径、字节和原因与原始隔离表一致 |
| T2 整文件排除 | EW0307 `5b0b705376ed904d`，ordinal 2195，124,054 字节；EW0302 `fe8f00d1f4561770`，ordinal 361，354,804 字节；均登记 `excluded_cross_track_artifact` |
| 原有文件处置 | 保留 REM-02MV 的 `excluded_non_swath_product`，文件处置表合计 16 件 |
| 格式覆盖 | NBP1208 122 件，逐键与 D4 原始报文扫描匹配，全部为原生 Simrad D 测深报文并显式使用 MB56 |
| 声束编辑 | 8 组 ESF/PAR，ESF 总计 1,611,568 字节；文件内容与 T2 原件一致，索引记录 SHA-256、字节数和编辑数 |
| ping 排除 | 26 个精确键，冻结 19 加 T2 7；TSV 与原始 Parquet/TSV 键集一致 |

`file_rules.py` 解析索引，核对 PAR 启用状态和 ESF SHA-256，再把编辑路径附在源文件记录上。`pipeline.py` 在版本选择与清理之后应用显式编辑，保留标准 `read_esf` / `apply_edits` 机制，也支持已采用的处理版本。历史复核源与敏感性声束布局已移至 `frozen_review_sources.json`；默认 19 个 ping 与冻结键集逐项一致。

已提交代码的真实 CLI 重放位于 `/mnt/data3/ship_work/r4_config_qc_verify/profile_committed_run`，运行清单记录上述代码提交。重放使用隔离输入目录中的只读原始文件链接，保留原 filekey 和 ordinal。8 件编辑文件、2 件整文件排除均完成，随后完成 `--resume`。8 件文件输出 723,134 束、1,785 个解码文件格；逐格声束数和中位水深与 T2 缓存声束按标准编辑及精确 ping 键重算的结果一致。相对编辑前解码结果移除 100,848 束；其中原 r3 TVU 保留范围为 89,889 束。这两个计数对应不同处理阶段，逐文件见 `edit_replay.tsv`。

## 通用导航连续性

原速度规则只检查相邻且数值有效、时间递增的导航点，把超速段归给终点；无效点会截断比较，连续错位点内部速度较小时也会留下后续点。

新增 `navigation_continuity` 只读取时间、经纬度和数值有效状态。r4 以每个点前后各 120 s 的有效导航计算单位球面笛卡尔坐标分量中位数，再归一化为参照位置；至少需要 3 个有效点。距离超过 100 km 位置容差加窗口内按速度上限可达的距离时拒绝。在 100 km/h 设置下为 103.333 km。该规则跨过数值无效点，处理短时错位点簇；球面表示覆盖日期变更线和高纬。参数由配置声明，无航次、文件、格式分支。

`--navigation-window-seconds 0` 保留 r3 导航选择，也是未指定 profile 时的默认值；速度上限设为 0 时关闭两项导航检查。默认 r3 的续跑参数记录结构保持兼容。

D4 九件共 261,438 个源 ping。新规则在原速度筛查以外拒绝 33 个 ping，移除 29 个解码文件格、6,396 束。逐项与 D4 原 QC 移除清单交叉匹配，这 29 个格此前均被 TVU 保留。其余 1,055 个解码文件格的声束数和中位水深与冻结输入一致，没有新增格。

| 航次 | filekey | 新增拒绝 ping | 解码文件格 前 → 后 | 移除格 | 移除束 | 格纬度跨度 前 → 后（°） |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| AT11L30 | `1b189bb8fc36be2f` | 2 | 80 → 78 | 2 | 122 | 23.883 → 0.383 |
| AT11L30 | `6776404b8c0ac5cb` | 2 | 153 → 150 | 3 | 122 | 41.900 → 0.567 |
| AT11L30 | `829a69e7b4726062` | 4 | 353 → 349 | 4 | 240 | 51.733 → 0.350 |
| KN166L02 | `e1d144557c774664` | 1 | 31 → 28 | 3 | 123 | 20.117 → 0.200 |
| KN166L02 | `411f1fe3ff40e8bb` | 2 | 119 → 114 | 5 | 238 | 21.117 → 0.367 |
| KN166L12 | `95d7d76f5b803910` | 3 | 40 → 34 | 6 | 239 | 64.533 → 0.150 |
| KN166L12 | `f5f34ad82740d347` | 1 | 211 → 210 | 1 | 124 | 43.283 → 0.333 |
| NBP1408 | `a92bf0075f574e64` | 1 | 46 → 44 | 2 | 249 | 49.667 → 0.083 |
| SKQ201505S | `616822e5f4fd98a9` | 17 | 51 → 48 | 3 | 4,939 | 55.767 → 0.250 |

逐格坐标与原 TVU 保留状态见 `navigation_lost_cells.tsv`，完整逐文件比较见 `navigation_file_cells.tsv`。该比较复算生产 `process_file` 与文件格聚合，没有改写原 D4 的 QC 产物。

冻结回归样本来自 `swath_rebuild_20261120`，共 49 航次、56 文件、15 种格式、52,194 个源 ping、3,552 个原文件格。包含 17 件高纬文件、15 件时长 20–42.868 h 的文件，另保留一件带长跨度时间异常的原样本。新规则额外拒绝 0 个 ping，因此样本原选择与文件格保持不变。样本身份及结果分别见 `frozen_sample_cases.tsv`、`frozen_navigation_comparison.tsv`。单测另覆盖日期变更线、±89°、长时航线、无效导航间断和错位点簇。

## 多档案 TVU 与模块审计

原有 `depth_evidence` 已将外部规范化航次格送入通用留一调查比较；独立 JAMSTEC 网格列则沿用单独的 r3 复核策略。现支持重复 `--external-cruise-cells`，JAMSTEC、MGDS、PANGAEA 与 NCEI 可按同一表结构联合输入。所有表先合并，再检查 `(cell, cruise_id)` 唯一性并统一编码；相同调查的不同档案版本通过调查组及 adopted 状态只计一票，目标调查整体退出自身参照。

单测使用 JAMSTEC、MGDS、PANGAEA 三张参照表及 25 个 2× 水深目标格；合并同一调查的档案版本后保留两个独立参照组，通用 TVU 将目标文件判为 exclude。跨表重复身份也已检查。未加入 MV0909 或深度倍数特判。

参照表字段为 `cell`、`cruise_id`、`depth_m`、`sigma_m`。JAMSTEC 航次格或组合网格按 README 说明规范化后进入联合 TVU；组合网格计一个参照组。默认仍需两个其他独立调查组；只有一个独立参照时显式使用 `--min-other-groups 1`。本任务完成参照接口、文档和行为验证，没有生成新的全域 r4 QC 发布产物。

本轮模块分工保持在现有调用关系中：`file_rules` 管声明式输入，`quality` 管物理规则，`pipeline` 管选择与清单，`qc_products` 管参照读取，`qc_evidence` 保留通用比较。移除了 CLI 的单航次优先调度；生产导航与编辑路径无航次名或文件名条件。`ncei.trackline.file_cells` 仍提供原有聚合接口，未修改 trackline 数值处理。`ncei/swath/README.md` 已同步入口、阶段计数、续跑和多档案参照用法。

## 双环境检查与复现

所有较重命令均绑定 `taskset -c 0-15`。测试及解码的临时目录为 `/mnt/data3/ship_work/r4_config_qc_verify/_scratch`，未使用 `/dev/shm`。

| 环境 | 完整命令的解释器 | `_common/tests/` 结果 |
| --- | --- | --- |
| Miniforge | `/opt/miniforge3/bin/python` | 153 passed，5 skipped，40 subtests passed，9.13 s |
| torch29 | `/opt/miniforge3/envs/torch29/bin/python` | 154 passed，4 skipped，40 subtests passed，9.53 s |

两环境的 4 项跳过均为独立 worktree 未包含的只读 XYZ 数据文件：`ra304-15.xyz`、`00373.xyz`、`00574.xyz`、`00873.xyz`。Miniforge 另缺少 `polars`，相应 `test_sb_segment_qc.py` 在收集时跳过；torch29 已执行该项。没有测试失败。标准 MB-System 格式解码 fixture 已执行。

复现从 worktree 根运行：

```bash
bash .trellis/tasks/12-06-r4-config-and-general-qc/commands.sh
```

脚本保留输入核对、D4 导航提取、生产文件复算、冻结样本、真实 CLI 编辑重放及双环境 pytest 的完整参数。原始导航缓存、逐文件输出和日志位于 `/mnt/data3/ship_work/r4_config_qc_verify/`，轻量输入清单与结果表随本报告入库。导航脚本复用已完成文件的缓存；首次在空输出目录运行会从原始文件解码。

主要外部证据为 D4 的 `navigation_retained_span_followup.tsv`、`decode_file_isolations/`、`all_format_scan/zero_ping_files.parquet`，以及 T2 的 `proposed_file_exclusions.tsv`、`proposed_beam_edits.tsv`、`proposed_ping_exclusions.tsv` 和逐束 `soundings.parquet`。路径在 `commands.sh` 及输入清单中保存。

## 使用条件

局部导航规则依赖窗口内正确位置占多数，当前回归结论对应上述冻结样本。新增清单或调整参数应写入新的运行目录；续跑继续核对原有处理参数和声明式输入。标准编辑使用受控 ESF 内容，校验和仅用于任务书要求的清单与既有运行记录。
