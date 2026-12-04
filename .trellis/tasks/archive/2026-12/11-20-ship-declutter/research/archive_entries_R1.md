# Ship 减负重构归档条目（R1）

“最后提交”指重构分支上仍包含所列原实现的最后一个提交。以下条目供主代理并入 `docs/code_archive.md`。原产品、输出路径与源记录不随代码归档删除。

| 原代码 | 用途 | 产出的产品或报告 / 接替位置 | 最后提交 |
| --- | --- | --- | --- |
| `_common/io_helpers.py::read_nc_lonlat` | 从 NetCDF 读经纬度 | 无调用方，无独立产物 | `841843e` |
| `jamstec/multibeam/validation_cells.py::classify_tier`（逐行实现） | 按覆盖和离散度判定验证格等级 | 无调用方；原向量化分层的生产语义保留在 `_common/cell_tiers.py` | `841843e` |
| `ncei/trackline/{manifest,standardize_singlebeam,standardize_xyz,clean_mrar,entry_manifest,supplementary_qc}.py::markdown_table` | 在六份报告中渲染表格，默认 20 行 | 来源清单、单波束标准化、XYZ 标准化、区域 MRAR 清理、点级质控、补充质控报告；接到 `_common/script_utils.py::markdown_table`，保留既有调用的行数参数和三位小数 | `841843e` |
| `ncei/trackline/{quality_policy,validation_cells}.py::markdown_table` | 质量规则和验证格报告表格，分别默认 40、60 行 | 原报告路径不变，接到 `_common/script_utils.py::markdown_table` | `841843e` |
| `ncei/trackline/quality_overlap.py::source_make_report` 的 AUV Sentry deep-dive 节 | 一次性汇总 AUV Sentry 重叠审计 | 仅影响 09 阶段 Markdown 报告；不删原审计证据、生产规则或抽查入口 | `841843e` |
| `jamstec/multibeam/file_cells.py::estimate_only` | 以文件数估算文件格数量和体积 | 仅粗估输出，无 `file_cells_1min` 产物 | `841843e` |
| `jamstec/multibeam/merge_cells.py::estimate_only` | 以文件格行数估算跨文件合并产物 | 仅粗估输出，无 `cells_1min` 产物 | `841843e` |
| `jamstec/multibeam/point_qc.py::estimate_only` | 按清单点数估算输入输出体积 | 仅粗估输出，无 `points_qc` 产物 | `841843e` |
| `ncei/trackline/file_cells.py` 的格键、`aggregate_points`、`attach_constant_cols` 独立实现；`jamstec/multibeam/file_cells.py` 的格编号、格中心、`aggregate_chunk` 聚合实现 | 将已选水深点归入 1′ 文件格并计算统计量 | 两线文件格和清单；共用 `_common/cells.py`，原 trackline 导入路径与 JAMSTEC 分块合并保留 | `10ccff6` |
| `jamstec/multibeam/{merge_cells,qcfiltered_cells}.py` 的 04b/06c 合并统计；`ncei/trackline/merge_cells.py::merge_branch` 内重复的跨文件统计 | 对文件格中位数等权合并，统计覆盖与离散度 | 原始/质控后合并格、trackline 分支格；接到 `_common/cell_merge.py` 和 JAMSTEC `merge_statistics.py` | `ca51e0d` |
| `jamstec/multibeam/extreme_bias.py` 的逐候选行留一循环；JAMSTEC 05/06a、trackline 09/10 的重复残差和稳健统计 | 同格比较参考水深，识别文件、航次或来源偏差 | 原重叠残差、偏差摘要、候选格、推荐动作；接到 `_common/overlap_residuals.py` | `b0f87d8` |
| JAMSTEC 06a/06b 的内嵌处置分支和 07 的向量化分层；trackline 28/30 的内嵌处置分支 | 将证据表按既有阈值转换成动作或验证格等级 | 原推荐动作、文件质控清单、航线处置表、主验证格；执行接到 `_common/file_disposition.py`、`_common/cell_tiers.py`，阈值留在调用方 | `ba694c0` |
| `ncei/trackline/quality_overlap.py` 单体模块 | 编排来源内和分支间重叠核对并写报告 | 原 09/10 产品；09 → `source_overlap.py`，10 → `branch_overlap.py`，共用读写和报告 → `overlap_io.py`、`overlap_report.py` | `53f5b6b` |
| trackline 大模块中原地定义的文件格统计、相交几何、质量规则和证据、入库行、补充检查、分支格统计、海深验证产品与 MGD77T 修正证据 | 计算、编排及报告原嵌在同一模块 | 原命令与产品保留；计算移至 `track_cells.py`、`crossover_geometry.py`、`policy_rules.py`、`policy_evidence.py`、`entry_rows.py`、`supplementary_checks.py`、`branch_cell_statistics.py`、`validation_products.py`、`mgd77t_corrections.py`，报告移至对应 `*_report.py` | `53f5b6b` |
| JAMSTEC `manifest.py`、`standardize.py`、`extreme_bias.py` 中的 DAT 审计、点标准化、候选动作；大模块的内嵌报告文本 | 处理源文件、点和重叠候选，汇总可读报告 | 计算移至 `dat_audit.py`、`standardize_points.py`、`bias_actions.py`，报告移至对应 `*_report.py` | `53f5b6b` |
| JAMSTEC 04b、05、06a 各自读取文件格的实现 | 读取文件格、补来源字段、记录读取问题 | 原合并格、重叠残差和候选表；共享 `jamstec/multibeam/read_file_cells.py` | `794c5a9` |
| trackline 四个全球产品的本地 manifest 写出；trackline 与 `ncei/download/download.py` 的重复 SHA-256 实现 | 写下产品字段和来源摘要、核对下载文件 | 原全球产品 manifest 与下载摘要；接到 `_common/io_manifest.py` | `794c5a9` |

`stratified_sample` 仍被质量规则证据构建调用。`overlap.estimate_only` 仍支撑 `quality --estimate-only`。两者不归档。
