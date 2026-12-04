# Ship 两条处理链共享核心重构结果

分支 `declutter-20261120`，基准 `841843e`，实现截至 `b872c1b`。步骤 1–7 已完成。沿用 11 月 12 日小输入，NCEI trackline 19 个命令产生的 468 项文件、JAMSTEC 9 个命令产生的 85 项文件均与基准一致，包含 06a 对其他航次和其他文件的留一残差。89 个单元测试通过。生产目录只作为输入。

## 实现与对应证据

| 步骤 | 提交 | 改动与小输入对照 |
| --- | --- | --- |
| 1 | `10ccff6` | 删除两个无调用方函数、一次性 AUV Sentry 报告节、三个粗估入口；八处 Markdown 表格改用共享实现，保留各调用的行数上限和三位小数。`stratified_sample` 被 `build_rule_evidence` 调用，保留。Sentry 的筛选规则和抽查入口保留。 |
| 2 | `ca51e0d`、`794c5a9` | 共用格编号、文件格统计和常量列。保留双精度乘以倒数与除以格宽两种运算路径、格编号整数类型、深度与计数列名、单点格标准差 NaN/0、精确三元组重复统计与 JAMSTEC 统计列。trackline 三个文件格样本为 1,437 / 308 / 2,295,535 格，表结构和值一致。JAMSTEC 04a 的格表及清单同样一致。 |
| 3 | `b0f87d8` | JAMSTEC 04b、06c 和 trackline 08 共用 file-balanced median 及跨文件统计。trackline 单波束、多波束、区域 MRAR 分别为 124,550 / 5,960 / 9,019,383 格。JAMSTEC 04b 从 322 份文件格输入合并出 209,518 格，覆盖与发布样表核对的 3,936 个目标格；06c 的 20 个目标格保留 10 格。结果无差异。 |
| 4 | `ba694c0` | 共用重叠残差、分位数、RMSE、未缩放 MAD 与 NMAD。06a 向量化结果与原循环逐值对照：22,378 行候选文件格中，对其他航次有 20,302 个、对其他文件有 20,752 个非空残差。100 行推荐动作 TSV 字节相同。trackline 09/10 重叠证据和 JAMSTEC 05–06d 样表无差异。 |
| 5 | `53f5b6b` | 共用有序规则、动作优先级和格分层执行，阈值仍由调用方配置。JAMSTEC 06b 处置表 5,083 行，07 主验证格 10 格、敏感性验证格 20 格；trackline 区域处置 37 条航线（拒绝 4 条）、全球处置 227 条航线，标签与原因一致。 |
| 6 | `0f1dfe5` | `quality_overlap.py` 拆为 09 `source_overlap`、10 `branch_overlap`、`overlap_io` 和 `overlap_report`。其余超过 700 行的模块沿计算、编排、报告函数拆分。保留 trackline 19 个和 JAMSTEC 9 个命令入口及别名；参数仅有步骤 1 的三个粗估入口删除。两套完整命令样本均完成重放。 |
| 7 | `b872c1b` | 共用 SHA-256 计算和产品 manifest 原子写出；trackline 四个全球产品 manifest 调用共享实现，NCEI 下载使用同一 SHA-256 函数。JAMSTEC 04b、05、06a 共用文件格读取，保留各自的列投影、错误字段和行数统计。最终两套文件对照均无差异。 |

| JAMSTEC `estimate_only` | 处理 | 依据 |
| --- | --- | --- |
| `file_cells.estimate_only` | 删除 | 以每文件 5,000 格、每格 300 B 粗估。README 未记载，不产生数据产品。 |
| `merge_cells.estimate_only` | 删除 | 以输入格行数的 50% 和每格 200 B 粗估。README 未记载，不产生数据产品。 |
| `point_qc.estimate_only` | 删除 | 以清单行数和每点字节数粗估。README 未记载，不产生数据产品。 |
| `overlap.estimate_only` | 保留 | `quality --estimate-only` 的公开入口，读取实际重叠格计数。06a、06c 的预检仍由该入口编排。 |

### 行数

只计各包直接包含的、Git 跟踪的生产 `.py`，不计测试和核对驱动。

| 包 | 文件数 | 行数 `841843e` → `b872c1b` | 增减 |
| --- | ---: | ---: | ---: |
| `ncei/trackline` | 31 → 54 | 18,184 → 18,220 | +36 |
| `jamstec/multibeam` | 19 → 29 | 8,771 → 8,431 | −340 |
| `_common` | 7 → 13 | 493 → 920 | +427 |
| `ncei/download` | 8 → 8 | 1,201 → 1,191 | −10 |
| 合计 | 65 → 104 | 28,649 → 28,762 | +113 |

计算复用减少了重复实现，拆分增加了导入和模块说明。trackline 最长模块从 1,839 行降到 699 行（`entry_manifest.py`）；JAMSTEC 最长模块为 661 行（`file_cells.py`）。

## 样本核对

逐文件结果在 `ncei/derived/declutter_check_20261120/final/comparison_trackline.tsv` 和 `ncei/derived/declutter_check_20261120/final/comparison_jamstec.tsv`。两表逐项记录路径、行数、列数和差异；差异列均为空。Trackline 全球格网样本最终有 1,226,872 格。JAMSTEC 历史驱动另有 54 项发布样本对照，均通过，记录在同一根目录的 `final/jamstec/comparison_results.tsv`。

Parquet 核对列序、类型、行值及空值；TSV、CSV、JSON 核对字段和值。两份 29 变量 NetCDF 核对变量、坐标、掩膜、类型、属性和值，`--verify-only` 未改产品 mtime；DAT 按字节核对。仅归一化运行时间、内存峰值、对照根路径、NetCDF `history` 时间戳，以及候选受影响格明细中由集合迭代引起的行序。Markdown 报告不作数据表等价依据。

Trackline 命令：`manifest`、`standardize-nc`、`standardize-xyz`、`clean-mrar`、`point-qc`、`supplementary-qc`、`file-cells`、`merge-cells`、`quality-policy`、`validation-cells`、`regional-quality`、`global-bias`、`global-crossover`、`global-disposition`、`global-grid`、`mgd77t-points`、`mgd77t-crossovers`、`mgd77t-netcdf`、`source-corrections`。JAMSTEC 命令：`extract`、`manifest`、`curate`、`standardize`、`point-qc`、`file-cells`、`merge-cells`、`quality`、`validation-cells`。两个包及这 28 个子命令的 `--help` 通过。

从重构工作树根目录复现；驱动验证基准代码，再为各命令设置隔离输出。已有完整 `baseline` 时设 `REUSE_DECLUTTER_BASELINE=1`；重放时使用新的 `DECLUTTER_COMPARISON_LABEL` 保留既有结果。

```bash
research=.trellis/tasks/11-20-ship-declutter/research
candidate=${DECLUTTER_COMPARISON_LABEL:-final}
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
export NUMEXPR_NUM_THREADS=1 POLARS_MAX_THREADS=1
for stage in baseline "$candidate"; do
  if [ "$stage" = baseline ] && [ "${REUSE_DECLUTTER_BASELINE:-0}" = 1 ]; then
    continue
  fi
  for sample in first_stages file_cells merged quality validation regional \
      global_bias global_crossover global_disposition global_grid \
      mgd77t_points mgd77t_crossovers mgd77t_netcdf source_corrections; do
    python "$research/check_samples.py" "$stage" trackline "$sample"
  done
  for sample in extract core quality; do
    python "$research/check_samples.py" "$stage" jamstec "$sample"
  done
done
python "$research/compare_samples.py" "$candidate" trackline
python "$research/compare_samples.py" "$candidate" jamstec
python -m unittest discover _common/tests
```

单元测试从 79 增至 89，覆盖分箱边界与格编号、深度和计数列、单点格标准差、三元组重复、file-balanced median、留一残差与支持数、MAD/NMAD、规则优先序与分层。

## 共用接口

| 模块 | 接口与调用约定 |
| --- | --- |
| `_common.cells` | `compute_bins(lon, lat, cell_deg, *, cells_per_degree=None, dtype=...)`、`cell_centers(lon_bin, lat_bin, cell_deg, *, cells_per_degree=None)`、`encode_cell_key(lon_bin, lat_bin, *, lon_span=21601)`、`decode_cell_key(key, *, lon_span=21601)`、`cell_id_from_bins(lat_bin, lon_bin, cell_size="1min")`。`aggregate_points(points, *, ...)` 由 `multiply_bins`、`bin_dtype`、`median_col`、`mean_col`、`count_col`、`std_fill`、`duplicate_cols`、`keep_quantiles`、`extra_aggs` 指定产品语义。`attach_constant_cols(cell_df, *, columns, **constants)` 补元数据；`compute_lat_band(lat_center, *, nullable=False)` 给出 10° 纬度带下界。 |
| `_common.cell_merge` | `merge_cells(file_cells, *, value_col, id_cols, row_count="n_file_cells", group_cols=("cell_id",), extra_aggs=None, dominant_weight=None, dominant_cols=None, std="std", sort=True)`；每个输入文件格一票，可按点数选占主导的元数据，不改变中位数权重。 |
| `_common.overlap_residuals` | `residuals_to_cell_reference(file_cells, cells, value_col, ref_col, *, cell_cols="cell_id", how="left", validate=None, residual_col="residual")`；残差是候选水深减参考水深。`safe_quantile`、`safe_rmse`、`residual_stats` 共用统计实现；`mad_raw` 不缩放，`nmad` 乘 1.4826。 |
| `_common.file_disposition` | `DispositionRule(action, matches, reason)`；`first_match(evidence, rules, default)` 用于单条证据，`apply_rules(evidence, rules, default)` 返回同索引的 `action` 和 `reason`。`apply_priority_action(evidence, eligible, *, priority_col, priority, assignments)` 只更新优先级较低的行，返回更新数。 |
| `_common.cell_tiers` | `classify_tiers(cells, *, a, b, weights)`；以 `(列, 比较符, 阈值)` 配置 A/B 条件，A 优先，输出 `quality_tier` 和 `validation_weight`。 |
| `_common.io_manifest` | `sha256_file(path)` 按文件字节计算摘要；`write_product_manifest(path, fields, *, ensure_ascii=True)` 保留 JSON 字段、缩进与末尾换行。 |

多波束质控可直接调用留一残差：

```python
from _common.overlap_residuals import leave_one_group_out_residuals

evidence = leave_one_group_out_residuals(
    file_cells, "median_depth_m", "cruise_id", min_other_groups=2
)
```

完整签名：`leave_one_group_out_residuals(file_cells, value_col, group_col, *, reference=None, cell_col="cell_id", min_other_groups=0)`。以候选行索引返回 `reference_median`、`residual`、`n_other_rows`、`n_other_groups`。`reference` 可提供比候选更大的文件格表。`group_col` 设为航次或文件编号，分别排除同航次或同文件；同一格内每个剩余文件格等权，不对各航次先取中位数。`min_other_groups=2` 指至少两个有标识的其他组；缺失组编号不参与组数统计，也不与候选匹配。支持不足时参考中位数和残差为空，保留支持数。

`ncei.trackline.file_cells` 仍导出 `aggregate_track_file`、`aggregate_points`、`_encode_cell_key`、`attach_constant_cols`。步骤 8–9 留给多波束任务；本分支未改 `ncei/swath` 或 `_common/mbsystem.py`。归档登记条目见 `archive_entries_R1.md`，由主代理合入 `docs/code_archive.md`。
