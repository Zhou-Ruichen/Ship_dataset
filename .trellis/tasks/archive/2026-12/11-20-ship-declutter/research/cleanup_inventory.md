# 派生产物、文档与任务盘点（C0，只读）

## 结论

- data2 减负的主力是 `ncei/derived/mb_round2/`（1.8 TiB）：其中 94 航次的
  `points_raw`/`points_checked`（1.22 TiB）已被流式链取代，`_staging`
  （558 GiB）是旧链独有中间层。保守删除（保 staging 与根级 manifest）
  立即释放 **约 1.25 TiB**；三层全删释放约 1.79 TiB，代价是 43 号修订脚本
  须改走重提。建议先做保守方案，r3 全量重跑完成后再议 staging。
- 14-seamounts 交付本体是
  `mb_round2/_runs/20261021_quality_revision/`（17 GiB，含 candidate_points），
  14-seamounts 三个脚本与 consumers.yaml 在用，**必须保留**；`_runs` 其余
  556 MiB 为可复算对照。
- 其余 44 个 `ncei/derived/*` 与 27 个 `jamstec/multibeam/derived/*` 目录里，
  交付/在用（A）与冻结证据（B）合计约 200 GiB 保留；一次性试跑与样本
  （D）约 2.5 GiB 可删；JAMSTEC `points_raw`/`points_qc`（169 GiB）是
  现行链 L1，属可复现中间层（C），是否降级为 E 由用户定。
- 文档：根 README 第 50 行“Full rebuild is running”已过时（全量 2026-11-18
  结束）；`docs/多波束船测数据处理流程.md` 是 2026-05 的 JAMSTEC 单线历史
  报告，却顶着“多波束总流程”标题并把 JAMSTEC 数据称作“NCEI 多波束主数据集、
  JAMSTEC 尚未处理”，应降级为历史报告；现行总流程说明由
  `ncei/swath/README.md` + `jamstec/multibeam/docs/PIPELINE_PROCESSING_GUIDE.md`
  承担。`ncei/docs/` 53 文件中除 README 与 schema 外均为历史阶段报告（设计
  如此，保留作证据）。
- 任务：13 个活动任务中 5 个可立即归档（09-03-global-grid-r2、
  10-25-ship-processing-repair、10-21-mb-round2-quality-revision、
  10-21-repo-reorganization、11-12-swath-streaming-rebuild）；SCS C.2 系列
  与 10-30、11-12-ship-refactor 有未闭环依赖，不动。

可释放空间合计：保守 **~1.25 TiB**（D 类 2.5 GiB + E 类保守项），激进上限
**~1.79 TiB**（mb_round2 三层全删 + D 类），JAMSTEC L1 若用户判可复现再
+169 GiB。

---

任务：`.trellis/tasks/11-20-ship-declutter/`，2026-11-20。方法：逐目录 `du`、
`stat`，引用查 README / docs / ncei/docs / jamstec docs / .trellis/tasks（含
archive）/ consumers.yaml / 代码默认路径 / 下游四仓库（11、12、13、14、15）
的 scripts、src、configs。未对 `ncei/raw_round2/` 做全量 du。

## 1. ncei/derived/*（45 个一级目录）

大小单位 MiB（du -sm，2026-11-20 量得）；时间目录为 mtime。

| 目录 | MiB | 最后修改 | 引用（谁在用） | 可复现性 | 分类 |
|---|---:|---|---|---|---|
| `mb_round2/` | 1,837,275 | 2026-10-21 | 见 §1.1 专项 | 见 §1.1 | 拆分见 §1.1 |
| `processing_revision_20261025/` | 36,952 | 2026-10-25 | README 产品表；11-swot（legacy_faa/_additional netcdf）；`ncei/swath/exclusions.py` 默认路径 `swath/navigation_review*`；10-25 任务 result | `python -m ncei.trackline mgd77t-*`、`legacy_faa` 系列命令；swath 部分由 `python -m ncei.swath run`（输出根显式） | A（trackline/legacy_faa/source_corrections）+ B（swath/，见 §1.2） |
| `singlebeam/` | 12,016 | 2026-09-03 | 11-swot、12-ggm、15-swot 实读；README、规范、consumers.yaml | `python -m ncei.trackline` 各命令 | A |
| `swath_rebuild_20261112/` | 1,968 | 2026-11-18 | 现行多波束 L2（11-20-swath-standard-qc 的输入）；README | `python -m ncei.swath run --resume`（run_parameters.json 有完整参数） | A（现行，将被新一轮取代后降 B） |
| `multibeam/` | 2,255 | 2026-05-21 | 11-swot 审核（file_cells_1min）；规范 §1.1（L1 表） | `python -m ncei.trackline standardize-xyz` 等 | A |
| `regional_mrar/` | 2,003 | 2026-05-21 | 15-swot 实读 `file_cells_1min/mrar_0-180E-0-85N.txt.parquet`；规范敏感层 | `python -m ncei.trackline clean-mrar` | A |
| `global_grid_1min_r2/` | 223 | 2026-09-03 | README 产品表；冻结 r2 网格 | 见 09-03 任务 result（脚本已归档，提交 `1900142` 可复算） | B（冻结交付） |
| `validation_cells_1min/` | 841 | 2026-09-13 | 11/12/13/14 四下游实读；consumers.yaml 五条登记 | `python -m ncei.trackline validation-cells` | A |
| `global_sb_crossover_audit/` | 485 | 2026-09-03 | 11-swot 实读 crossovers.parquet；consumers.yaml | `python -m ncei.trackline global-crossover` | A |
| `scs_v2_sealed_confirmation/` | 63,937 | 2026-08-06 | code_archive 明示"kept"；SCS 审计链冻结证据 | 归档代码 `bc4cd36` | B（冻结证据，保留） |
| `sb_round2_static/` | 9,020 | 2026-09-05 | `ncei/trackline/mgd77t_points.py` 默认输出路径（现行代码在用） | `python -m ncei.trackline mgd77t-points` | A（现行代码默认层） |
| `mbsystem_environments/` | 2,068 | 2026-11-13 | `ncei/swath` 全量运行依赖（run_parameters.json 记录 `5.8.3beta16-1d9a52ce+48093946`） | 可按 mbsystem_fix.md 重建 | A（运行环境，非数据） |
| `trackline_refactor_check/` | 1,455 | 2026-11-12 | 仅 11-12-ship-refactor/research/trackline_refactor_check.md | 重构对照一次性产物 | D |
| `model_validation_1min_full_expanded_primary/` | 890 | 2026-05-27 | step08 冻结报告引用 | 归档代码 `b376f95` | B |
| `model_validation_1min_full_strict_primary/` | 781 | 2026-05-27 | step08 冻结报告引用 | 同上 | B |
| `mbsystem_fix_check/` | 373 | 2026-11-13 | 11-12 任务 mbsystem_fix.md 的证据 | 一次性核对 | D |
| `scs_ship_qc_v2_preflight/` | 383 | 2026-08-06 | 2026-08 SCS 链（已归档）报告 | 归档代码 | B/C（SCS 链中间层，量小） |
| `sb_track_bias_global/` ~ `true_crossover_audit/`（10 个 sb_*/quality/crossover/holdout 小目录） | 合计 ~15 | 2026-05~09 | step09/10 报告、README 产品表（track_quality） | `python -m ncei.trackline` 对应命令 | A/B（量小，不动） |
| `quality_flags_1min/` + sample | 224 | 2026-05-22 | step06b 报告；现行链中间层 | `quality-policy` | C |
| `overlap_bias_1min/` + sample、`cross_branch_overlap_1min/` + sample | ~139 | 2026-05 | step05 报告；中间层 | `quality-policy` | C |
| `mbbdb_value_ranking/` | 2 | 2026-11-12 | step16 报告、10-30 下载任务队列依据（order_tier_*.tsv） | `python -m ncei.download rank` | A（下载队列依据） |
| `swath_format_assessment/` | 11 | 2026-11-13 | 11-12 任务 format_assessment.md | 一次性诊断 | D |
| `swath_rebuild_check/` | 607 | 2026-11-20 | 11-12/11-20 任务的对照与排除表来源（reference_final/excluded_pings.parquet 是全量运行排除表）；standard_qc_20261120 是 11-20 任务现行工作目录 | trial_* 可删；reference_final 保留 | D + A（reference_final、standard_qc_20261120） |
| `validation_cells_1min_sample/`、`quality_policy_calibration_1min*`、`model_validation_1min_smoke/stage5/stage6/step08_pub`、`cells 样本目录` | 各 1–4 | 2026-05 | step 报告的样本对照 | 重算即得 | D |
| `aggregation_design_audit/` | 1 | 2026-05-22 | step04 设计审计报告（TSV 表被报告逐表引用） | 归档代码 | B（量小） |

注：`model_validation_1min_smoke/stage5_non_primary/stage6_final/step08_pub`
四个目录是 step08 冻结结果的组成部分（非样本）：stage6_final 含最终政策建议
表。已并入 B 类，见 §2。

### 1.1 mb_round2/（1.8 TiB）专项

结构（du 实测）：`*/_staging` 合计 570,764 MiB（94 航次）、`*/points_raw`
623,843 MiB（94 航次）、`*/points_checked` 624,192 MiB（94 航次）、
`*/file_cells_1min` 50 MiB（56 航次）、`*/_work` 215 MiB、`_runs/` 17,927 MiB、
`dir_listings/` 263 MiB、根级 manifest/log ~17 MiB；121 个小航次目录只有
extraction_manifest（无 staging/L1）。

引用情况：

- 11-swot `cross_region_bathymymetry.py:169` 遍历
  `mb_round2/*/file_cells_1min/*.parquet`（审核用；consumers.yaml 登记为
  `mb_round2`，round: latest）。
- 14-seamounts 三个脚本读 `_runs/20261021_quality_revision/`（候选交付）。
- `ncei/swath/sources.py:20` `HISTORICAL = ncei/derived/mb_round2`：`run`
  命令用它读历史提取清单的 filekey/格式（census/run 的输入键接续），并读
  `20261021_quality_revision` 的 HNRO14RR 敏感性表。
- 10-21 质量修订任务（result.md 已完成交付并经 14-seamounts 确认）以
  `_staging/` 与提取清单为只读输入。
- step15/step16 报告引用根级 completeness/formats/gzip_preflight manifest。

复现链（任务书要求给出命令）：

- 全量 L2：`python -m ncei.swath run --resume`（现行流式链，输出根
  `swath_rebuild_20261112/`，不经 staging/L1）。
- 按需 L1：`python -m ncei.swath points --cruise <id>`（重提 checked 点）。
- 修订批：`python ncei/code/43_mb_round2_quality_revision.py`（命令在
  10-21 result.md；输入为 `_staging/` + 提取清单）。

分区结论：

| 子集 | MiB | 分类 | 处置建议 |
|---|---:|---|---|---|
| `_runs/20261021_quality_revision/`（含 candidate_points 1,068、without_located_records 126） | 17,373 | B（14-seamounts 已确认的交付 + 已报告数字） | 保留（冻结证据 + 在用） |
| `_runs/` 其余四个（first_batch、l2_l3_first_batch、source_audit、hnro14rr_diagnosis） | 556 | C（可由 staging 复算） | 待用户定（量小，可留） |
| `*/_staging`（94 航次） | 570,764 | E（流式链取代；修订批 43 号脚本仍以其为输入，但该批已交付冻结） | 待用户定（删除收益最大；删除前须确认 43 号脚本不再重跑，或改为重提） |
| `*/points_raw` + `*/points_checked`（94 航次） | 1,248,035 | E（流式链 L2 已替代其聚合用途；`points` 命令可按航次重提） | 待用户定（同上，与 staging 二选一即可保住复现链） |
| `*/file_cells_1min`（56 航次） | 50 | A（11-swot 实读） | 保留 |
| `*/_work`、`dir_listings/`、根级 manifest/log、121 个空航次目录 | ~500 | C/D（manifest 是 step15/16 与 swath 键接续的依据；_work 是中间解压） | manifest 保留；_work 可删 |

14-seamounts 交付与其他部分的区分：交付本体是
`_runs/20261021_quality_revision/candidate_points/`（含 README、
candidates、点表、90 km 格表、交付校验 JSON），由 14-seamounts 的
`measure_candidate_ship_morphology.py` 等三个脚本直读；其余航次级
staging/L1 与 `_runs` 其他子目录不属交付，只是当时的中间层与对照。

### 1.2 processing_revision_20261025/swath/（16.6 GiB）

`navigation_affected_extension/` 11,231 MiB 与 `first_batch/` 5,235 MiB 是
10-25 任务的两批 L2/对照产物，README 明示"historical ... remain available
at their recorded paths"；`navigation_review*`（~30 MiB）是现行
`ncei/swath/exclusions.py` 的默认排除表输入（A）。大批量部分分类 B
（冻结交付，已报告数字），下游未实读（四仓库 grep 无 20261025/swath 路径）。

## 2. jamstec/multibeam/derived/*（27 个一级目录）

| 目录 | MiB | 最后修改 | 引用 | 可复现性 | 分类 |
|---|---:|---|---|---|---|
| `points_raw/` | 86,000 | 2026-04-29 | 现行链 L1（PIPELINE_PROCESSING_GUIDE 阶段表）；`curate/standardize` 产物 | `python -m jamstec.multibeam standardize` | C（现行链中间层） |
| `points_qc/` | 87,000 | 2026-04-29 | 现行链 L1 质检层；10-21 交付曾读 QC 字段 | `python -m jamstec.multibeam point-qc` | C |
| `file_cells_1min/` | 1 | 2026-04-29 | 11-swot 审核实读 + manifests 三表 | `file-cells` | A |
| `cells_1min/` | 1 | 2026-04-30 | 合并层 | `merge-cells` | C |
| `cells_1min_qcfiltered/` | 1 | 2026-04-30 | 15-swot 实读 cells.parquet；10-21 修订批输入 | `quality` | A |
| `validation_cells_1min/` | 1 | 2026-04-30 | 11-swot 实读 primary_ship_validation_cells（README 产品表第一条） | `validation-cells` | A |
| `qcfiltered_comparison_1min/` | 1 | 2026-04-30 | 处理指南（06d 输入 07） | `quality` | C |
| `overlap_bias_1min/` + sample | 97 | 2026-04-30 | 报告 overlap_bias_report_1min_sample.md | `quality` | C |
| `extreme_bias_investigation_1min/` + sample | 1 | 2026-04-30 | 对应报告 | `quality` | C |
| `model_validation_1min/` | 1 | 2026-05-20 | code_archive 与多波束流程文档引用（Step 08 JAMSTEC 侧） | 归档代码 `1900142` | B |
| `ship_supervised_residual_T1/` | 1 | 2026-05-01 | 多波束流程文档 Step 10；README 曾引报告路径 | 归档代码 | B |
| `swot_t1_batch_validation/`、`model_validation_T1_error_analysis/` | 各 1 | 2026-04/05 | docs/experiments/2026-05_swot_t1_residual_baseline.md | 归档代码 | B |
| `points_raw_lon360/` | 1 | 2026-04-29 | 仅多波束流程文档提及（历史变体） | standardize 变体 | E |
| `points_raw_sample/`、`points_raw_sample_curated/`、`points_qc_sample/`、`file_cells_1min_sample/`、`cells_1min_sample/` 及全部 `*_test100/`（8 个） | 各 1–2 | 2026-04/05 | 对应 *_sample/*_test100 报告 | 重算即得 | D |
| `refactor_check/` | 1 | 2026-11-12 | jamstec_refactor_check.md 对照 | 一次性 | D |

`points_raw/` 与 `points_qc/` 合计 ~169 GiB 是 JAMSTEC 侧最大体量；分类 C
而非 E：现行链的 L1 定义仍是逐文件点表，`file_id` 跨阶段键在 L1 内；若
认为 L2+manifests 已够用且 `standardize/point-qc` 可随时重跑（原始 DAT 在
`raw/dat_by_subzip/`，126.6 GiB，另有 archive 25 GiB），它们可降为 E。这属
用户决策（重跑一次全量 JAMSTEC 标准化的成本 vs 169 GiB 空间）。

## 3. 分类合计与可释放空间

| 类 | 定义 | 目录数 | 体量合计 | 可释放 |
|---|---|---:|---:|---|
| A 交付/在用 | | ~20 | ~115 GiB | 0 |
| B 冻结证据 | step08 系、SCS 密封链、20261025、mb_round2 交付 | ~12 | ~85 GiB | 0 |
| C 可复现中间层 | JAMSTEC L1、quality_flags、mb_round2 staging(若保留复现) | ~10 | ~170 GiB + 558 GiB(staging) | 见 D/E 决策 |
| D 一次性/样本 | trial_*、refactor_check、smoke/sample/test100、swath_format_assessment、mbsystem_fix_check | ~30 | ~2.5 GiB | ~2.5 GiB |
| E 已被取代 | mb_round2 94 航次 points_raw/points_checked（1,248 GiB）、_staging（571 GiB）、points_raw_lon360、_work | | ~1,819 GiB | 0–1,819 GiB（用户定） |

最大单项是 E 类 mb_round2 三层（1.82 TiB）。保守方案（保留 staging 供 43
号脚本与 filekey 接续、删 points_raw/points_checked）释放 ~1.22 TiB；激进
方案（三层全删，filekey 接续改由提取清单 manifest 承担，43 号脚本若需重跑
改走重提）释放 ~1.79 TiB。D 类合计仅 ~2.5 GiB，删除收益可忽略但可降低目录
噪音。B 类一律保留（项目规则：冻结交付不删）。

建议默认方案：D 全删 + E 中删 `*/points_raw`、`*/points_checked`、
`points_raw_lon360`、`*/_work`，保留 `_staging` 与根级 manifest 至
11-20-swath-standard-qc 的 r3 全量重跑完成后再议 → 立即释放约 1.25 TiB。
（标记"待用户定"的项不自行执行。）

## 4. 文档现状

`docs/`（5 文件 + experiments 3）：

| 文件 | 判定 | 与现状矛盾处 |
|---|---|---|
| `数据产品规范与下游接入.md` | 现行规范 | 无（2026-09-13 增补版与产品现状一致） |
| `单波束数据质量处理与下游实验结论.md` | 现行结论页 | 引用的 `file_cells_1min_adjusted/` 在 §1 表内未单列（存在于 singlebeam/ 下，829 MiB），不矛盾 |
| `多波束船测数据处理流程.md` | **历史报告（2026-05-05 生成），开头已加现行入口横幅但正文仍是 JAMSTEC 单线叙事** | §1.1 把 `jamstec/multibeam/` 称为"NCEI 多波束主数据集"、"JAMSTEC 尚未处理"（实为 JAMSTEC 数据，早已处理并交付）；全文以 JAMSTEC 链为"多波束总流程"，未含 NCEI round-2 流式链（ncei/swath）；Step 08–11 引用已归档脚本路径 |
| `code_archive.md` | 现行索引 | 无 |
| `experiments/2026-05_*` 3 篇 | 历史实验记录（设计如此） | 无 |
| 根 `README.md` | 现行产品清单 | 第 50 行 "Streaming swath rebuild … Full rebuild is running"——全量已于 2026-11-18 结束（11-12 任务 result），状态过时；且未反映 11-20-swath-standard-qc 将建新一轮输出根 |

`ncei/docs/`（53 个跟踪文件）：`README.md`、`trackline_source_manifest_schema.md`
为现行；step01–step17 各报告 + step08 系 + mrar/xyz/singlebeam_standardization
等均为**历史阶段报告**（各头部日期 2026-04~11，数字冻结，保留作证据；与现
状不矛盾，报告性质如此）。唯一需改的是 `README.md` 若仍称"Full rebuild
running"类状态（已查无此句；状态过时只在根 README）。

`jamstec/multibeam/docs/`（27 文件）：`PIPELINE_PROCESSING_GUIDE.md`、
`README.md`、`point_schema_v1.md`、`dat_manifest.tsv`、`sha256_remote.txt`
为现行；`*_report_*.md`（cells/file_cells/qc/overlap/format_audit）为逐阶段
历史报告；`bad_subzips*`、`subzip_cruise_normalization_2026-09.md`、
`航次清单_协作者审核.md` 为一次性审计记录；`model_validation_config_guide.md`
服务已归档的 Step 08。

建议文档结构（每条数据线一份现行说明 + 历史报告索引）：

1. `README.md`（根）：改第 50 行状态行为"全量已完成 2026-11-18，1,875
   completed；新一轮质控重跑见 11-20-swath-standard-qc"。
2. `docs/多波束船测数据处理流程.md` 改名或降级为历史报告（如
   `ncei/docs/2026-05_jamstec-multibeam-history.md`），其"总流程"角色由
   `ncei/swath/README.md`（NCEI 多波束）+ `jamstec/multibeam/docs/PIPELINE_PROCESSING_GUIDE.md`
   （JAMSTEC）两份现行说明承担；根 README 数据线表已指向这两份。
3. `ncei/docs/`、`jamstec/multibeam/docs/` 各在 README 加一段"历史报告索引"
   （按 step 分组一行一句），现行说明只留每线一份。

## 5. .trellis/tasks 13 个活动任务

| 任务 | status | 最后状态 | 建议 |
|---|---|---|---|
| `09-03-global-grid-r2` | completed | result.md 完整（产品+manifest 交付） | **移入 archive/** |
| `10-25-ship-processing-repair` | completed | result.md + 五个分项 result 完整 | **移入 archive/** |
| `08-06-scs-v2-stage-c0-source-internal-planning` | in_progress | prd 验收项全 [x]，C.0 校验完成（后续阶段另有任务） | 可归档（被 C.2 系列取代） |
| `08-08-scs-v2-stage-c2-zero-candidate-correction` | in_progress | prd 尾部列"后续阶段"未做项，主体已交付 | 待用户确认后归档 |
| `08-09-scs-v2-stage-c2-1-correction` | in_progress | C.2.1 完成与否取决于 C.2.2 审阅记录（见 C.2.3 "C.2.2 is not accepted"） | SCS 链整体状态需用户/负责人确认，暂不动 |
| `08-09-scs-v2-stage-c2-2-contract-closure` | in_progress | 同上（C.2.3 记录其未被接受） | 暂不动 |
| `08-09-scs-v2-stage-c2-3-zero-candidate-correction` | in_progress | 实现与自测完成，等独立复核 commit/readiness | 暂不动（有未闭环复核） |
| `09-03-ncei-archive-gap-inventory` | planning | step11 报告已交付；其后下载转入 10-30 任务 | 可归档（成果已被后续任务承接） |
| `10-21-mb-round2-quality-revision` | planning | result.md：交付完成、14-seamounts 已确认 | **移入 archive/** |
| `10-21-repo-reorganization` | planning | 末行"由 11-12-ship-refactor 接续" | **移入 archive/**（被接续任务取代） |
| `10-30-ncei-mb-tier-c-download` | in_progress | 2026-11-14 零估计池循环结束，"阶段 B 等循环结束"；`ncei/code/` 旧下载仍挂 41 号脚本 | 接近完成：循环已结束，待收尾切换 `python -m ncei.download` 后归档 |
| `11-12-ship-refactor` | planning | 重构主体完成并提交；剩"下载结束后 ncei/code/ 归档与切换（D）+ 推送待用户确认" | 保留至 ncei/code/ 归档完成 |
| `11-12-swath-streaming-rebuild` | planning | 全量完成（2026-11-18），规格审查完毕，修复转 11-20-swath-standard-qc | **移入 archive/**（后续由子任务承接） |
| `11-20-ship-declutter` | planning | 本任务（进行中） | 保留 |
| `11-20-swath-standard-qc` | planning | 进行中（E/P 并行，全量重跑未开始） | 保留 |

立即可归档 5 个：`09-03-global-grid-r2`、`10-25-ship-processing-repair`、
`10-21-mb-round2-quality-revision`、`10-21-repo-reorganization`、
`11-12-swath-streaming-rebuild`（归档前把 status 改 completed 或按项目惯例
原样移动）；`09-03-ncei-archive-gap-inventory` 与 08-06 C.0 建议随后；SCS
C.2 系列与 10-30、11-12-ship-refactor 有未闭环依赖，不动。
