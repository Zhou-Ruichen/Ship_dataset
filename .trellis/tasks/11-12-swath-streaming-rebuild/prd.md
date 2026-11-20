# 多波束流式链路与全量 L2 重建

父任务：`11-12-ship-refactor`。负责人 S（codex gpt-6.1-sol）。

## 问题

现行 `ncei/swath/` 先把每个航次解成 staging 与两层 L1（`ncei/derived/mb_round2/` 94 个航次已占 1.8 TiB），选点规则按轮次叠加成 `basic`、`basic_native_good`、`basic_native_good_valid_ping_navigation` 三种策略和四个修订命令。data2 余 1.3 TiB，已下载约 2,050 个多波束航次（data2 约 6.5 TB、data1 约 5.7 TB 原文件），三层全量放不下。

## 已定规格

选点（唯一现行规则）：`point_check_pass_basic`、原生质量 `good`、`valid_ping_navigation`，再按精确 ping 身份排除已确认的无效源导航 ping。数值、单位、格网与聚合沿用 10-25 产品：深度 m、向下为正，1′ 格，全点中位数、唯一三元组中位数、重复比例，聚合函数复用 `ncei.trackline.file_cells.aggregate_track_file`（不搬动它）。

处理单元：逐原文件 `mblist` 解码 → 选点 → 只把格网聚合所需列写入航次临时表 `<output>/_tmp/<cruise>/`；航次全部文件完成后聚合为 L2，写航次完成标记，删除临时目录。不写 staging 与 L1。

失败：某个受支持格式文件解码失败，记入逐文件清单，该航次不生成 L2、状态 `failed`，批次继续下一个航次。不支持的格式记入清单，航次用其余文件生成 L2，并在航次汇总中给出不支持文件数。

产出（`ncei/derived/swath_rebuild_20261112/`）：
- `cells_1min/<cruise>.parquet`：航次格 L2，列与 10-25 `file_cells_1min` 相同。
- `files.parquet`：逐源文件清单，含 filekey、源路径、格式、状态、原声束数，基础检查、原生质量 good/flagged/null/unknown、有效导航、排除 ping 各阶段计数及选入数。
- `cruises.parquet`：逐航次汇总与状态；源清单片段沿用 36 号的字段。
- `run_parameters.json`：输入根、选点规则、排除表路径与哈希、代码提交。

原文件根：`ncei/raw_round2/platforms_tree`（data2）与 `/mnt/data1/pub/ship/ncei/raw_round2/platforms_tree`（data1），可重复传入 `--raw-root`，两种目录布局（`<cruise>/`、`<ship>/<cruise>/`）都解析。航次清单取自 `ncei/manifests/round2_download_log.parquet` 中 `status=ok` 的平台树航次。filekey 与历史提取清单的定义保持一致，使排除表与旧产品可连接。

排除表：由 `processing_revision_20261025/swath/navigation_review/HNRO07RR/ping_navigation_review.parquet` 与 `navigation_review_hnro05rr/ping_navigation_review.parquet` 中 `source_navigation_invalid_confirmed` 的 19 个 ping 合成一个表，键为 filekey + 精确 ping 身份。HNRO14RR 的 v1∪v2 记录不进入默认选点；把它转换为同一种源键（借现有 staging 连接一次）保存在输出根，供敏感性变体使用。

## 包结构与命令

目标命令（`python -m ncei.swath <command>`）：
- `census`：逐航次格式与受支持状态。
- `run`：上面的流式重建，`--resume` 跳过有完成标记的航次，data2 余量低于 300 GB 时停在航次边界。
- `points`：按需为一个航次（可选文件列表、经纬度范围）生成 L1 点表，列与 10-25 `points_checked` 相同，供下游点级交付。
- `coverage`：读 L2，与严格层和六区域比较（现 37 号）。

模块按处理步骤分：源文件发现与 filekey、单文件解码（含导航匹配与 MB84 `.prj`）、选点、聚合、批次编排、CLI。批次编排不含科学计算；科学函数不读写目录。

`batch`、`extract`、`file-cells`、`manifest`、`quality-revision`、`navigation-revision`、`navigation-case-review` 及仅为它们存在的代码删除，记入 `docs/code_archive.md`。它们写出的产品留在磁盘不动。`ncei/analysis/seamount_candidate_delivery.py` 若导入被删函数，改为从新模块导入。

## 对照（新链路完成的条件）

1. NT05-06（MB84，38 文件）：L2 与 `processing_revision_20261025/swath/first_batch/NT05-06/file_cells_1min/` 逐行逐列相同；逐文件选入数与该批提取清单相同。
2. HNRO05RR：不加排除表与 `navigation_affected_extension/HNRO05RR/file_cells_1min/` 相同；加排除表与 `navigation_review_hnro05rr/HNRO05RR/file_cells_1min/` 相同。
3. HNRO07RR 加排除表：与 `navigation_review/HNRO07RR/file_cells_1min/hnro07rr__mb41.parquet` 相同（18,268 格）。
4. `points`：对 NT05-06 生成的点表与 10-25 `points_checked` 相同。
5. 试运行：RR0913 与两个 Tier B 航次（不同格式）、一个 data1 上的 Tier C 航次，报告计数、耗时、临时目录峰值。
6. 对照全部在 scratch 输出根进行；`python -m unittest discover _common/tests` 通过。

## 全量运行（主代理验收对照后启动）

全部已下载平台树航次，RR0913 先跑。先跑 `census`，不支持格式的处理方式由主代理决定。workers 由主代理按当时主机负载给定。

## 约束

- 允许改动：`ncei/swath/`、`_common/mbsystem.py`、`_common/tests/` 中 swath 相关测试、`ncei/analysis/seamount_candidate_delivery.py` 的导入行、`docs/code_archive.md`、`ncei/swath/README.md`、本任务目录。
- 不改：`ncei/trackline/`（只读，复用聚合函数）、`ncei/download/`、`ncei/code/`、台账、原文件、`ncei/derived/` 下现有产品。
- 不提交；完成后回报主代理。

## 状态

- 2026-11-12：任务创建，S 派出为 paseo agent ef6b00e2（codex gpt-6.1-sol，full-access）。
- 2026-11-12 主代理决定：L2 只写正式 23 列，选点规则记在 run_parameters.json，10-25 个案表多出的 selection_policy、navigation_case_review_affected 只报告结构差异。同一航次多种受支持格式：按格式求 ping 时间区间并集，无交叠则合并，source_type/source_completeness 用排序格式串（如 `ncei_mb56_mb57`），cruises.parquet 记 formats 与各格式计数；有交叠则不生成 L2、状态 `format_overlap`，逐航次由主代理决定（可能是同一 ping 的原始与处理两版）。旧 census 中 NBP0603、TN253（mb56/mb57）与 HLY1102（mb56/mb58）三例，S 先用现有 staging 算交叠。files.parquet 增加每文件 ping 时间起止。
- 2026-11-12 S 对照：四组 L2 23 列逐值差异 0（NT05-06 86 格；HNRO05RR 无排除 278、加排除 251；HNRO07RR 加排除 18,268），NT05-06 逐文件选入 38/38 相同。RR0913（2.23 GB 解码）：25,528,176 声束、23,801,097 选入、17,181 格；8/16/32 workers 吞吐约 6.9/16.8/23.0 MB/s，32 workers RSS 峰 9.0 GB、临时 2.2 GB。台账 12.17 TB 中受支持后缀原文件 8.96 TB（MB58 8.38 TB）。主代理定全量 32 workers、航次依次执行，估约 4.5 天。
- 2026-11-12：S 完成流式实现、规定对照、四航次试运行和 RR0913 的 16/32 workers 测速。记录见 `result.md`；待主代理决定全量并发与不支持格式处置。
- 2026-11-12 主代理验收 S 的核对（`result.md`），重跑 `_common/tests` 59 项通过；提交 `f1f82a4`。全量从工作树 `/mnt/data2/00-Data/ship_swath_rebuild_f1f82a4` 运行（trackline 为 1900142 版本），输出 `ncei/derived/swath_rebuild_20261112/`，32 workers，systemd 用户单元 `swath-rebuild`；排除 `worker=zeropool-gapfill` 航次，下载结束后 --resume 补跑。不支持格式待 census 后定。
- 2026-11-12 格式评估（`format_assessment.md`）后主代理决定：后缀识别 `.kmall`→MB261（679.4 GB/40 航次）、`.gsf`→MB121、`.rec`→MB41；加入 MB261、MB94、MB183、MB59、MB43，各写原生质量映射依据；保持不支持 MB56（MB-System 5.8.3beta16 double free，554 GB/139 航次）、MB162/163（缺 ping 时间）、MB201/MB51（输出标志与源质量值不等价）。新增 `run --rerun-cruises`；当前全量结束后用新提交重跑受影响航次。failed 航次诊断由 S 一并完成。
- 2026-11-12 用户要求修复 MB56。派 M = paseo agent ff216ace（codex gpt-6.1-sol，full-access）：复现并定位 MB-System 5.8.3beta16 读 MB56/MB57 的 double free，优先采用上游修复，否则最小补丁；新环境建在 `ncei/derived/mbsystem_environments/`，现用 sealed 环境不动；核对 MB56/MB57 样本完整解码，以及 MB58/41/84/121/21/15 新旧环境 mblist 输出逐字节对照。结果 `mbsystem_fix.md`。集成由 S 负责。NBP0603 的 MB57 样本同样崩溃，现受支持的 MB57（73.8 GB/55 航次）在当前全量中可能有失败文件。
- 2026-11-12 M 定位到 mb_close→mb_deall_ioarrays→mb_freed 处中止，上游修复为提交 48093946（issue #1631，含于 5.8.3beta29）；随后 M 两次被 gpt-6.1-sol 安全过滤中断。改派 M2 = paseo agent 13013666（pi k3.1-pro）：主候选 1d9a52ce + cherry-pick 48093946，失败再用 beta29，回归逐字节对照。S 的决定：误标 .mb43 的 SB2100 文件按记录头纠正为 MB41；gzip 损坏源按台账 sha256/bytes 一致判为 `source_gzip_corrupt` 并从航次中剔除，不一致记 `download_mismatch` 待重下；18-cruise 改为 no_usable_files。Amundsen 3 个失败源为 gzip 损坏。
- 2026-11-13 S 格式扩充提交 `e690ad2`：MB261/94/183/59/43 加入，`.kmall/.gsf/.rec` 识别，134 个误标 .mb43 文件按记录头读为 MB41；177 航次、1,065.2 GB 受影响，加 3 个 failed 修正航次共 180 个待定向重跑；`_common/tests` 77 项通过。Amundsen 3 个 gzip 损坏源与台账 sha256/bytes 一致，记 `source_gzip_corrupt`。
- 2026-11-13 M2 完成：新环境 `ncei/derived/mbsystem_environments/5.8.3beta16-1d9a52ce+48093946/`（1d9a52ce + 上游 48093946 四个源文件），MB56 五个文件与 MB57 样本完整解码，MB58/41/84/121/21/15 新旧输出 18/18 逐字节相同（`mbsystem_fix.md`）。主代理决定切换到新环境并加入 MB56，交 S 集成；定向重跑清单加入 MB56/MB57 航次。
- 2026-11-13 S 的 MB-System 切换与 MB56 支持提交 `aec71cc`（`mbsystem_switch.md`，`_common/tests` 79 项通过）；定向清单 366 航次、受支持 1,818.7 GB（`ncei/derived/swath_format_assessment/affected_cruises_mbsystem_fix.txt`）。
- 2026-11-13 03:31 CST 用户同意后切换全量运行：旧运行（`80965c7`）完成 RR0913 与 2009_Amundsen（6,004,664,208 声束、5,799,255,100 选入、70,250 格、16,787 s）后停止；新工作树 `/mnt/data2/00-Data/ship_swath_rebuild_aec71cc`（`aec71cc`，AT15-51 冒烟运行与旧环境试运行计数相同），同一单元 `swath-rebuild`、同一输出根与 2,073 航次清单，`--resume --workers 32`。只有带完成标记的两个航次被跳过，此前 failed/no_usable_files 的航次在新代码下重做，因此不再需要单独的 366 航次定向重跑；RR0913 与 2009_Amundsen 不在该清单内。`run_parameters.json` 的 `code_commit` 仍是首次启动的 `80965c7`，`mbsystem_changes` 记录了环境更换；本次调用起代码为 `aec71cc`。启动命令须在 bash 下执行（`mapfile`）。续跑：result.md "全量运行"一节的 `launch_swath --resume --cruises ...`，工作目录换成新工作树。旧工作树 `ship_swath_rebuild_f1f82a4` 待删除。
- 2026-11-14 零估计池下载循环结束（剩 1 文件，连续 3 轮不减）；台账 platforms_tree ok 航次 2,259。2026-11-17 19:07 UTC 交接代理 05060d36（pi glm-5.3）按原单元 `--resume --workers 32`（`aec71cc`，不带清单）续跑：跳过 1,720 个完成航次，重做其余并补跑新增航次。2026-11-18 22:53 CST 运行结束，单元已退出。
- 2026-11-18 全量结果（`cruises.parquet`）：completed 1,875（24,760,619 航次格、1.47e11 选入声束、ok 原文件 10.60 TB），failed 78（966.995 GB；908 文件 35.411 GB 失败），format_overlap 52（758.573 GB），no_usable_files 254；source_gzip_corrupt 25 文件，download_mismatch 0。`coverage` 未对全量运行。旧工作树 `ship_swath_rebuild_f1f82a4` 仍在。
- 2026-11-20 主代理核对（`result.md`“全量产品核对”）与 A = paseo agent fe6e21f8（codex gpt-6.2-astra）规格审查（`spec_audit.md`）。已完成 L2 中确认三处规格问题：同格式原始/`p` 处理版同时计入（约 5,200–5,560 对，EW0202、AMAT02RR、KM0207、KR2001 等约 25 航次；EW0202 合并与只用 p 版的共格差中位 −45.9 m）；GSF `GSF_IGNORE_PING` 未生效（DA0301 1,350 束误收）；原始 KMALL 按填充字节读扩展旗标（DG2301_Leg4 4,608 束中 11 束改变）。失败可恢复项：MB94/41 `-nan` 解析（33 航次）、MB84 度制 XTF 误要求 `.prj`（CC_BlockA00）、导航键重复（16 航次）、空测深记录（MB41/121）；MB121 内存破坏 21 航次/503.8 GB 无上游修复证据。format_overlap 四种组合各有同 ping 实例，处理版优先。L2 只施加声呐/归档旗标与范围检查，跨航次质控、严格层与 r3 网格未做。待用户决定：修复范围与重跑、L2 之后的跨航次质控方法。
- 2026-11-20：修复与标准质控转入子任务 `11-20-swath-standard-qc`。
