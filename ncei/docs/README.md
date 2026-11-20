# NCEI 文档索引

处理命令以各包指南为准：[`ncei/trackline/README.md`](../trackline/README.md)、
[`ncei/swath/README.md`](../swath/README.md) 和
[`ncei/download/README.md`](../download/README.md)。交付层、轮次和下游接入规则见
[`docs/数据产品规范与下游接入.md`](../../docs/数据产品规范与下游接入.md)。

本目录的 53 个跟踪文件分为现行说明与历史阶段报告。历史报告保留生成时的路径、
脚本名、数字和运行状态，不随后续运行改写；归档代码按
[`docs/code_archive.md`](../../docs/code_archive.md) 恢复。下表日期取报告头部，
未写日期的文件取首次入库日期。

## 现行说明

| 文件 | 用途 |
|---|---|
| `README.md` | 本目录索引，区分现行说明与冻结的运行报告。 |
| [`trackline_source_manifest_schema.md`](trackline_source_manifest_schema.md) | L3 航线来源清单的逐列语义、键和枚举约定。 |

## 历史阶段报告与参考资料

### Step 01–04：来源清单与标准化

| Step | 日期 | 文件 | 用途 |
|---|---|---|---|
| 01 | 2026-05-19 | [`trackline_source_manifest_report.md`](trackline_source_manifest_report.md) | 来源清单生成、仪器分类和深度符号审计记录。 |
| 02 | 2026-05-19 | [`singlebeam_standardization_report.md`](singlebeam_standardization_report.md) | NetCDF 单波束点表标准化运行与字段核对。 |
| 03 | 2026-05-19 | [`xyz_standardization_report.md`](xyz_standardization_report.md) | XYZ 来源标准化及单波束/多波束分流结果。 |
| 04 | 2026-05-19 | [`mrar_cleaning_report.md`](mrar_cleaning_report.md) | M.rar 清理、深度符号转换和陆域掩膜产品记录。 |

### Step 03A–07B：点质检、格网与验证格

| Step | 日期 | 文件 | 用途 |
|---|---|---|---|
| 03A | 2026-05-20 | [`step03_point_quality_check_report.md`](step03_point_quality_check_report.md) | `points_checked` 与入口清单的生成记录。 |
| 03B | 2026-05-20 | [`step03b_supplementary_checks_report.md`](step03b_supplementary_checks_report.md) | 补充点质检、来源交集和分歧审计。 |
| 04 | 2026-05-20 | [`step04_aggregation_design_audit.md`](step04_aggregation_design_audit.md) | 1′ 聚合设计、字段定义和去重口径审计。 |
| 04A | 2026-05-20 | [`step04a_file_cells_1min_report.md`](step04a_file_cells_1min_report.md) | 逐航线/文件 1′ 格聚合运行结果。 |
| 04B | 2026-05-20 | [`step04b_cells_1min_merge_report.md`](step04b_cells_1min_merge_report.md) | 单波束、多波束和 MRAR 分支格合并结果。 |
| 05A | 2026-05-21 | [`step05a_source_specific_overlap_bias_report.md`](step05a_source_specific_overlap_bias_report.md) | 分支内逐来源重叠残差与偏差汇总。 |
| 05B | 2026-05-21 | [`step05b_cross_branch_overlap_audit_report.md`](step05b_cross_branch_overlap_audit_report.md) | 分支间共址格深度差和重叠覆盖审计。 |
| 06A | 2026-05-21 | [`step06a_quality_policy_calibration_report.md`](step06a_quality_policy_calibration_report.md) | 候选质量规则的校准审计，不是规则执行结果。 |
| 06B | 2026-05-21 | [`step06b_cell_quality_flags_report.md`](step06b_cell_quality_flags_report.md) | 冻结质量规则的格级执行结果与统计。 |
| 06B | 2026-05-22 | [`step06b_quality_policy_rule_review.md`](step06b_quality_policy_rule_review.md) | 候选质量规则执行前的逐条审核。 |
| 06B | 2026-05-22 | [`step06b_semantic_lock_report.md`](step06b_semantic_lock_report.md) | 质量规则语义冻结及审核修订记录。 |
| 07A | 2026-05-22 | [`step07a_validation_cell_preflight_report.md`](step07a_validation_cell_preflight_report.md) | 验证格输入预检、产品设计与候选格数。 |
| 07B | 2026-05-21 | [`step07b_validation_cells_report.md`](step07b_validation_cells_report.md) | 五类验证格产品及来源优先级的生成记录。 |

### Step 08：全球地形产品验证 v1.0

| Step | 日期 | 文件 | 用途 |
|---|---|---|---|
| 08 | 2026-05-26 | [`step08_preflight_report_smoke.md`](step08_preflight_report_smoke.md) | 冒烟运行的输入、schema 和配置预检。 |
| 08 | 2026-05-26 | [`step08_smoke_validation_report_smoke.md`](step08_smoke_validation_report_smoke.md) | 小样本模型验证运行及安全检查。 |
| 08 | 2026-05-26 | [`step08_preflight_report_full_strict_primary.md`](step08_preflight_report_full_strict_primary.md) | strict-primary 全量运行的输入与配置预检。 |
| 08 | 2026-05-26 | [`strict_primary_global_validation_report.md`](strict_primary_global_validation_report.md) | strict-primary 全量模型验证指标和检查。 |
| 08 | 2026-05-26 | [`strict_primary_global_validation_report_full_strict_primary.md`](strict_primary_global_validation_report_full_strict_primary.md) | 同一次 strict-primary 全量运行按运行名保存的报告副本。 |
| 08 | 2026-05-27 | [`strict_primary_full_validation_audit_report.md`](strict_primary_full_validation_audit_report.md) | strict-primary 全量结果的独立计数与日志核对。 |
| 08 | 2026-05-26 | [`step08_preflight_report_full_expanded_primary.md`](step08_preflight_report_full_expanded_primary.md) | expanded-primary 全量运行的输入与配置预检。 |
| 08 | 2026-05-26 | [`expanded_primary_global_validation_report_full_expanded_primary.md`](expanded_primary_global_validation_report_full_expanded_primary.md) | expanded-primary 全量模型验证指标和检查。 |
| 08 | 2026-05-26 | [`expanded_primary_global_validation_report.md`](expanded_primary_global_validation_report.md) | strict 与 expanded 的覆盖和误差对照。 |
| 08 | 2026-05-27 | [`stage4_expanded_primary_validation_audit_report.md`](stage4_expanded_primary_validation_audit_report.md) | expanded-primary 全量结果及严格层对照审计。 |
| 08 | 2026-05-27 | [`step08_non_primary_diagnostics_report_stage5_non_primary.md`](step08_non_primary_diagnostics_report_stage5_non_primary.md) | 补充单波束与区域 MRAR 的非主层覆盖诊断。 |
| 08 | 2026-05-27 | [`step08_final_global_validation_report.md`](step08_final_global_validation_report.md) | 跨阶段最终报告、模型排序与产品使用口径。 |
| 08 | 2026-05-27 | [`product_completion_table.tsv`](product_completion_table.tsv) | strict-primary 全量运行的产品状态和完整性汇总表。 |
| 08 | 2026-05-27 | [`product_anomaly_summary.tsv`](product_anomaly_summary.tsv) | 五个全球产品的误差分层与异常摘要表。 |
| 08 | 2026-05-27 | [`strict_primary_weighted_vs_unweighted_summary.tsv`](strict_primary_weighted_vs_unweighted_summary.tsv) | strict-primary 加权与未加权误差指标对照表。 |
| 08 | 2026-05-27 | [`model_ranking_uncertainty_report.md`](model_ranking_uncertainty_report.md) | 模型排序的成对聚块 bootstrap 区间与稳定性。 |
| 08 | 2026-05-27 | [`step08_gapfill_error_structure_report.md`](step08_gapfill_error_structure_report.md) | 单波束补格误差的层级、深度和区域归因。 |
| 08 | 2026-05-27 | [`publication_ready_step08_summary.md`](publication_ready_step08_summary.md) | 对外摘要、交叉核对和图表索引。 |

### Step 09–17：单波束全球产品与 round-2 决策

| Step | 日期 | 文件 | 用途 |
|---|---|---|---|
| 09 | 2026-09-02 | [`step09_sb_track_bias_report.md`](step09_sb_track_bias_report.md) | 六区域航线偏差及三组对照实验。 |
| 09 | 2026-09-02 | [`step09_true_crossover_audit_report.md`](step09_true_crossover_audit_report.md) | 六区域真实单波束交叉差计算与核对。 |
| 10 | 2026-09-02 | [`step10_global_sb_products_report.md`](step10_global_sb_products_report.md) | 全球航线偏差、改正规格和交叉差产品记录。 |
| 10 | 2026-09-02 | [`step10_sb_track_quality_report.md`](step10_sb_track_quality_report.md) | 航线处置、拒收臂和改正对照结果。 |
| 10 | 2026-09-02 | [`step10_global_sb_final_product_report.md`](step10_global_sb_final_product_report.md) | 全球单波束最终 r2 产品及处置应用记录。 |
| 10 | 2026-09-03 | [`step10_sb_interpolation_holdout_report.md`](step10_sb_interpolation_holdout_report.md) | GMT 插值留出试验与单波束增量价值对照。 |
| 10 | 2026-09-03 | [`step10_sb_network_bias_report.md`](step10_sb_network_bias_report.md) | 交叉网常数偏移对照；含 2026-09-13 下游平差增补。 |
| 10 | 2026-09-03 | [`step10_screening_methods_survey.md`](step10_screening_methods_survey.md) | 船测筛选方法、质量标准和当时链路的差距调研。 |
| 11 | 2026-09-03 | [`step11_archive_gap_report.md`](step11_archive_gap_report.md) | NCEI 归档缺口与后续获取范围盘点。 |
| 12 | 2026-09-03 | [`step12_channel_inventory.md`](step12_channel_inventory.md) | 全球船测水深下载渠道及访问结果盘点。 |
| 13 | 2026-09 | [`step13_mbbdb_crosswalk.md`](step13_mbbdb_crosswalk.md) | NCEI MBBDB 目录与本地航次的增量对照。 |
| 14 | 2026-09-03 | [`step14_next_step_decision_memo.md`](step14_next_step_decision_memo.md) | round-2 获取、处理和质量边界的决策记录。 |
| 15 | 2026-09 | [`step15_mb_round2_processing.md`](step15_mb_round2_processing.md) | 首批 24 个 round-2 航次的三层处理记录。 |
| 16 | 2026-09 | [`step16_mbbdb_value_ranking.md`](step16_mbbdb_value_ranking.md) | MBBDB 增量航次下载价值排序与首批清单。 |
| 17 | 2026-09 | [`step17_tier_a_processing.md`](step17_tier_a_processing.md) | A 档 178 航次处理骨架及当时运行状态；现行全量链见 swath 指南。 |

### 外部参考

| 日期 | 文件 | 用途 |
|---|---|---|
| 2026-05-11（入库） | [`On the accuracy evaluation and correction of global single-beam depths.pdf`](<On the accuracy evaluation and correction of global single-beam depths.pdf>) | 全球单波束深度精度评估与改正参考论文，非本仓运行报告。 |
