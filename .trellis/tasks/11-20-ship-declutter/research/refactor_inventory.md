# Ship 仓库减负：代码重复与拆分盘点

## 结论

1. **三线格网/质控计算同构度高，值得建共用核心**：格编号两家公式逐值相同（`1min_{lat}_{lon}`）；file-balanced median 合并核在 JAMSTEC 04b 与 06c 已是逐行相同的两份拷贝（diff 证实）；MAD 有 7 处变体、两族定义（带/不带 1.4826）；处置与分层各只有一套生产实现。`_common` 新增 6 个模块（§二）即可承接 11-20 标准质控第 8–11 项，避免第三套实现。swath 已通过导入 `ncei.trackline.file_cells` 复用聚合，是唯一跨线复用的先例。
2. **超大模块的主因是报告文本**：7 个 >1000 行的 trackline 模块中，`make_report`/`write_report` 占 80–290 行/模块；计算/编排/报告三层拆开后全部可降到 700 行以下。`quality_overlap.py`（1,839 行）本就是两个独立阶段（09 分支内 + 10 跨分支）拼在一个文件里，先按阶段拆。
3. **死代码少而明确**：AST 全仓引用扫描只有 3 个无调用方函数（`classify_tier` 行版、`stratified_sample`、`read_nc_lonlat`）加 8 份 `markdown_table` 副本、一次性 AUV Sentry 审计报告节、4 个估算粗糙的 `estimate_only`。
4. **`ncei/code/` 四脚本可全部归档**：零估计池下载 2026-11-14 已结束，守护单元已删，无进程在调用；`--raw-root`/`--queue-order` 已移植进 `ncei.download` 并通过对照。前置两件事：补零估计池下载记录（`_runs/` 目前只有 tierB/tierC 两份）；归档提交注明重启下载用 `python -m ncei.download run`。
5. **trackline 无单元测试是既有缺口**：等价证明只能靠 11-12 建立的产品对照驱动（19 命令小输入 × 正式产品逐值比较）；本轮重构沿用该驱动，并为新 `_common` 核心补小 fixture 测试锁语义参数。

## 建议实施顺序

依赖：P（codex 1b02c467）正在改 `ncei/swath/` 与 `_common/mbsystem.py`（未提交改动在工作树）；涉及它们的步骤排后。每步等价门：小输入产品对照逐值一致 + `python -m unittest discover _common/tests` 通过。

| 步 | 内容 | 前置 |
| ---: | --- | --- |
| 0 | 写零估计池下载记录；归档 `ncei/code/` 四脚本 + `docs/code_archive.md` 登记；台账 `.bak` 清理（用户已同意） | 无（可立即做，与 P 并行） |
| 1 | 删死代码：`classify_tier` 行版、`stratified_sample`、`read_nc_lonlat`、8 份 `markdown_table` 副本换共享版、AUV Sentry 报告节；`estimate_only`×4 与主代理确认后删 | 无 |
| 2 | `_common/cells.py` 落地（aggregate_points/attach_constant_cols 下沉 + 新 fixture 测试）；trackline 切换为 re-export，JAMSTEC file-cells 改调核心（extra_aggs 保 JAMSTEC 列） | 无（不动 swath） |
| 3 | `_common/cell_merge.py`：JAMSTEC 04b/06c 合并核合一（先 06c 后 04b 各自对照）；trackline `merge_branch` 换核 | 步 2 |
| 4 | `_common/overlap_residuals.py`：稳健统计两族 + 残差/留一残差（留一向量化在 06a sample 上与循环版对照）；JAMSTEC 05/06a、trackline 09/10 切换 | 步 2 |
| 5 | `_common/file_disposition.py` + `_common/cell_tiers.py`：JAMSTEC 06b/07 切换；trackline 28/30 阈值分支改调框架 | 步 4 |
| 6 | 超大模块拆分（trackline 7 个 + JAMSTEC 5 个，按 §三计算/编排/报告三层）；`quality_overlap.py` 先按 09/10 两个阶段拆文件 | 步 2–5 的核心就位后逐模块做，每模块独立对照 |
| 7 | `_common/io_manifest.py`（sha256/产品 manifest 合一）；JAMSTEC `read_file_cells` 三份合一 | 步 2–5 任意时点 |
| 8 | swath 聚合导入路径切到 `_common.cells`（`ncei/swath/aggregation.py:14` 一处）；`swath_rebuild_20261112` 四航次重算对照 | **P 完成阶段 1 并提交后** |
| 9 | 11-20 标准质控阶段 2（文件格、留一残差、处置迭代、分层）直接建在步 3–5 核心上 | 步 3–5 + P 提交 |

步 2–5 各自独立可交付；若 11-20 阶段 2 更急，可先做步 4 的留一残差核。

---

R0 只读盘点，2026-11-20。对象代码基准：已提交 HEAD `aec71cc` 加工作树中 P 的未提交改动（`ncei/swath/`、`_common/mbsystem.py`、`_common/tests/`——后者只读，不在本盘点建议范围内改动）。除 `git grep`、`wc -l`、`ls`、`diff` 外未运行任何命令。

## 一、重复计算清单

### 1. 格编号（lon_bin/lat_bin/cell_id/cell_key）

| 实现 | 位置 | 语义 |
| --- | --- | --- |
| `compute_cell_bins` + `cell_id_from_bins` + `lon_center_from_bin`/`lat_center_from_bin` | `jamstec/multibeam/file_cells.py:110-135` | `floor((lon+180)/cell_deg)` int32；`cell_id = f"{cell_size}_{lat_bin}_{lon_bin}"`，cell_size 参数化（当前仅 1min） |
| `aggregate_points` 内嵌 binning + `_encode_cell_key`/`_decode_cell_key` | `ncei/trackline/file_cells.py:257-265,358-361` | 同一 floor 公式 int64；字符串 `cell_id` 为 `f"1min_{lat_bin}_{lon_bin}"`（写死 1min）；另有 packed int64 cell_key（`lat*21601+lon`）作性能路径 |
| swath 复用 trackline | `ncei/swath/aggregation.py:14,70-84` | 直接导入 `aggregate_points`/`_encode_cell_key`/`attach_constant_cols`，binning 公式在 `partition_inputs:47-48` 又复写一次（仅用于保格分桶） |

语义差异：分箱公式逐值相同（1′、+180/+90 偏移、floor）；差别只在 dtype（int32 vs int64）、cell_size 是否参数化、以及 trackline 的 int64 cell_key 快路径。JAMSTEC 与 trackline 的字符串 cell_id 兼容（`1min_{lat}_{lon}`），这是两线 join 的实际接口（`ncei/trackline/validation_cells.py:436` 读 JAMSTEC 主验证格）。调用方：JAMSTEC `aggregate_chunk`（`file_cells.py:138`）、trackline `aggregate_points`（`file_cells.py:311`，swath `aggregation.py:71` 与 `ncei/trackline/mgd77t_points.py:329` 经 `aggregate_track_file` 复用）。下游产品：全部 L2 格产品（`file_cells_1min*`、`cells_1min*`、`validation_cells_1min`、swath L2）。

### 2. 文件/航线格聚合（点→文件格）

| 实现 | 位置 | 中位数与计数口径 |
| --- | --- | --- |
| `aggregate_chunk`→`process_file`（JAMSTEC） | `jamstec/multibeam/file_cells.py:138-383` | 逐 chunk 聚合再 `_combine_chunk_cells:384` 合并；行键 (file_id, cell_id)；列名 `median_depth_m_positive_down`、`n_points`；统计 median/mean/std(ddof=1，单点格填 0)/min/max/q25/q75/mean_elev；额外 n_date/n_time/n_sonar_idx 非空计数；QC 掩码 `qc_pass_basic` |
| `aggregate_points`→`aggregate_track_file`（trackline） | `ncei/trackline/file_cells.py:311-473,505-601` | 整文件（可批量）聚合；行键 (track_id, cell_id)；列名 `median_depth_m`、`n_points_pass`；同套统计加 `n_unique_triples`/`duplicate_ratio`（逐格精确三元组去重）与 `median_depth_m_all_points`/`median_depth_m_unique_triples`；std 单点格为 NaN（不填 0）；QC 掩码 `point_check_pass_basic` × selection_policy |
| `aggregate_track_file` 复用方 | `ncei/trackline/mgd77t_points.py:329`、`ncei/swath/aggregation.py:14`（swath 另在 `aggregate_cells:70-84` 补 q25/q75 列） | 外部仓库 `11-swot-ssl-encoder` 经 `sys.path` 导入（11-12 盘点 §五） |
| `aggregate_mrar` | `ncei/trackline/file_cells.py:603` | MRAR 象限流式聚合，调同一 `aggregate_points` |

语义差异（必须保留为参数）：深度列名（`median_depth_m` vs `median_depth_m_positive_down`）、单点格 std（NaN vs 0.0）、计数列名（`n_points_pass` vs `n_points`）、三元组去重列仅 trackline 有、JAMSTEC 的 elev/time/sonar 附加列。掩码列名不同但语义同构（布尔逐点质检通过）。

### 3. 跨文件/跨航线合并（文件格→分支格，file-balanced median）

| 实现 | 位置 | 中位数定义 |
| --- | --- | --- |
| `merge_cells`（JAMSTEC 04b） | `jamstec/multibeam/merge_cells.py:176-290` | 对每格取**文件格中位数的中位数**（`median_depth_file_balanced`），另有 mean、点加权 mean、std/q25/q75 between-file、dominant file（n_points 最大）、n_files/n_cruises/n_subzips、布局计数 |
| `merge_cells`（JAMSTEC 06c qcfiltered） | `jamstec/multibeam/qcfiltered_cells.py:68-162` | 与 04b **逐行相同**的聚合核（diff 证实仅差日志、`cell_size` 参数化与 `qcfiltered`/`quality_filter_version` 两列），输入换成排除后文件格 |
| `merge_branch`（trackline 08） | `ncei/trackline/merge_cells.py:342-567` | 同样 median-of-medians（`median_depth_m`），但按 track 而非 file；产出 n_track_cells/n_tracks、来源/完整性/仪器计数、manual_review 聚合与理由拼接、lat_band 分区、自检（中位数抽查、单行合同检查） |

三者的"file-balanced median"公式一致（对每格各贡献文件/航线中位数再取中位数）；差异在分组键、计数口径（file_id vs track_id）、附加列与输出 schema。11-20 质控 PRD 第 8 项要的"文件格（filekey × cell）"即 JAMSTEC `file_cells_1min` 形态，第 10 项"质控后航次格"即 06c 形态。

### 4. 重叠残差（对全体/其他航次/其他文件）

| 实现 | 位置 | 残差定义与参照 |
| --- | --- | --- |
| `compute_residuals` + `aggregate_bias_by_group` + `compute_cell_residuals`（JAMSTEC 05） | `jamstec/multibeam/overlap.py:166-318` | 每文件格 − 同格 `median_depth_file_balanced`（含自身的全体中位数）；按 file/cruise/subzip 聚合 14 项统计（median/mean/std/MAD/IQR/RMSE/p05/p95/abs-median/abs-p95/max-abs）；多航次格标记；诊断阈值 50/20/20/50/100 m（`overlap.py:75-84`，仅标记不删数据） |
| `compute_residuals`（JAMSTEC 06a） | `jamstec/multibeam/extreme_bias.py:163-236` | 候选文件格三重残差：A 对全体格中位数；B 对**其他航次**中位数；C 对**其他文件**中位数（逐格 Python 循环，非向量化） |
| `make_branch_residuals` + `summarize_tracks`（trackline 09，quality_overlap 内） | `ncei/trackline/quality_overlap.py:523-585,587-627` | 每文件格(track cell) − 同格分支格中位数（`branch_cell_median_depth_m`，即 track-balanced 参照）；只入 n_track_cells≥2 的格；按 track 汇总 median/mean/MAD/IQR/RMSE/p95-abs/max-abs + duplicate_ratio_summary |
| 跨分支残差 `make_pair_overlap` | `ncei/trackline/quality_overlap.py:1250-1352` | 三对分支格共址格 left−right 中位数，输出与 pair 汇总 |
| 交叉点残差 | `ncei/trackline/crossover.py:698-808`、`ncei/trackline/mgd77t_crossover.py`、`ncei/trackline/global_crossover.py` | 几何交叉点差值（非格残差），NMAD 统计 |

语义差异：参照系三种（全体含自身 / 其他航次留一 / 其他文件留一）；trackline 参照是 track-balanced，JAMSTEC 05 是 file-balanced。11-20 PRD 第 9 项要求"与 ≥2 个其他航次的留一中位数"即 B 类残差，现行实现只有 06a 的候选子集版本（B/C），没有全量向量化版本。

### 5. 稳健统计（median/MAD/NMAD/IQR/RMSE/quantile）

| 实现 | 位置 | 定义 |
| --- | --- | --- |
| `nmad` | `_common/singlebeam_bias.py:17-23` | 1.4826·median\|x−median(x)\|（唯一 NMAD 实现；crossover、disposition、global_disposition 引用） |
| `safe_mad` | `ncei/trackline/quality_overlap.py:313-319` | median\|x−median(x)\|（**无** 1.4826 系数） |
| `residual_depth_m_mad` | `jamstec/multibeam/overlap.py:213`（lambda） | 同 safe_mad，无系数 |
| `_residual_stats` | `jamstec/multibeam/extreme_bias.py:239-258` | median/MAD(无系数)/RMSE/p05/p95 |
| `safe_quantile`/`safe_rmse` | `ncei/trackline/quality_overlap.py:298-311` | 空→NaN；RMSE=sqrt(mean(x²)) |
| `weighted_median` | `_common/singlebeam_bias.py:9-15` | 权重中位数（track_bias/global_bias 用） |
| IQR | 各聚合 lambda（`overlap.py:214`、`extreme_bias.py:249`、`quality_overlap.py:321-341`、`merge_cells.py` 两家 q75−q25） | 同 q75−q25 |

共 7 处 MAD 变体，两族：带 1.4826（NMAD，仅 `_common`）与不带（MAD raw）。列名 `*_mad` 均指无系数版，`*_nmad` 指带系数版——共用时不能合并成一个函数，需保两族或显式参数。

### 6. 文件/航次处置（disposition）

| 实现 | 位置 | 规则结构 |
| --- | --- | --- |
| 06a→06b（JAMSTEC） | `jamstec/multibeam/extreme_bias.py:356-453`（`_classify_action`）+ `file_quality.py:97-343`（`build_quality_flags`） | 常数阈值：EXCLUDE_MIN_OVERLAP=50、EXCLUDE_ABS_MEDIAN=500 m、REVIEW 50–500 m、HIGH_VARIANCE_RMSE=500 m（`extreme_bias.py:64-68`）+ 人工复核例外规则表 `jamstec/multibeam/config/{extreme_bias_rules,file_exclusion_rules}.tsv`；动作 exclude/review/keep |
| 28（trackline 六区） | `ncei/trackline/disposition.py:260-373`（`disposition_row`/`build_quality_region`） | 区域交叉点证据 + 偏差阈值 + 航线级 keep/adjust/reject，输出 reject-arm controls |
| 30（trackline 全球） | `ncei/trackline/global_disposition.py`（`regional_hard_qc`、final r2 写出） | 全球偏差表 + 交叉点事件 + 六区硬 QC 汇总成全球处置表 |

JAMSTEC 06 与 trackline 28/30 的共同骨架是"统计证据 → 阈值/规则表 → 文件或航次动作 → 排除后重建"，但证据类型（格残差 vs 交叉点+偏差）、粒度（文件 vs 航线）和迭代结构（06 无迭代；11-20 PRD 第 10 项要求迭代至稳定）不同。11-20 第 10 项草案明确不用 500/50 常数（改 IHO TVU(d)），因此共用核心只应抽出"证据表→规则→动作"的执行框架，阈值本身留配置。

### 7. 格级 A/B/C 分层

唯一生产实现：`jamstec/multibeam/validation_cells.py:76-95`（`classify_tier` 函数 + `run` 内向量化重写 `is_a/is_b/is_c`），A=多航次+多文件格+IQR≤50 m+点数≥100，B=点数≥50+range≤500 m，权重 1.0/0.7/0.4（`TIER_WEIGHT`）。`classify_tier` 函数本身无调用方（死代码，见 §三）。trackline 无分层。11-20 PRD 第 11 项"A/B/C 定义沿用 JAMSTEC 07"。

### 8. manifest/sha256/原子写入/日志

| 项 | 实现 | 位置 |
| --- | --- | --- |
| 原子写入 | `_common/file_io.py:18-67`（parquet/text/tsv/df/errors） | 唯一源；JAMSTEC `io.py:15-34` 是带日志的适配层；trackline `quality_overlap.py:1100` 另有 `atomic_write_parquet_frames`（流式多帧，唯一） |
| sha256 | `ncei/download/download.py:18`（下载校验）、`ncei/trackline/global_grid.py:40` 与 `global_disposition.py:69`（产品 manifest 输入哈希）、`ncei/swath/pipeline.py:42`（gzip 源完整性） | 三处独立实现同一摘要循环，无共享函数 |
| 产品 manifest | `global_crossover.py:469`、`global_grid.py`、`global_disposition.py`、`global_bias.py:232`、`ncei/swath/pipeline.py:251` | JSON 结构各异，各写各的 |
| setup_logging | `_common/script_utils.py:19`（双 sink）；JAMSTEC 各模块 wrapper | 11-12 已收敛 |
| markdown_table | `_common/script_utils.py:53` 共享版；trackline 另有 8 份本地副本（`manifest.py:350`、`standardize_singlebeam.py:449`、`standardize_xyz.py:388`、`clean_mrar.py:423`、`entry_manifest.py:613`、`supplementary_qc.py:624`、`quality_policy.py:1102`（max_rows=40 不同）、`validation_cells.py:705`（max_rows=60 不同）） | 副本间仅 max_rows 默认值不同 |
| compute_lat_band | 4 份（`merge_cells.py:327`、`quality_overlap.py:1144`、`quality_policy.py:225`、`validation_cells.py:270`） | 11-12 对照确认 merge/overlap 返回 int64、policy/validation 返回可空 Int64，取值相同；当时决定保留（`trackline_refactor_check.md:44-47`） |
| select_workload | 3 份（`entry_manifest.py:541`、`supplementary_qc.py:462`、`file_cells.py:821`） | 同一 full/test100/sample 分层骨架，各自池定义不同 |
| read_file_cells | JAMSTEC 2 份（`merge_cells.py:104`、`overlap.py:116`，签名差 manifest_entries 返回值）+ `extreme_bias.py:97`（无错误清单版） | 逐文件循环读 parquet 同构 |
| get_output_paths/output_paths | trackline 13 份 | 各阶段路径表，形状同构内容各异 |

### 9. 数据线间现状结论

swath 已经通过导入 `ncei.trackline.file_cells` 复用格聚合（`ncei/swath/aggregation.py:14`），是三条线里唯一跨线复用的计算；JAMSTEC 与 trackline 之间零共享（除 `_common` 的 io/logging/统计）。11-20 标准质控第 8–11 项若不建共用核心，将是第三套 file_cells/merge/overlap/disposition/tier。

## 二、共用核心方案（`_common/`）

原则：只收编"三线同构且语义可参数化"的计算；产品逐值不变是硬门（沿用 11-12 规则：相同列序、dtype、行键、精确值与缺测位置；manifest 时间戳/运行时间不比）。差异一律显式参数，不静默统一。swath 侧改动排在 P 完成并提交之后（PRD 约束），核心模块本身可先行落地并用 trackline/JAMSTEC 小输入对照。

### 模块划分与最小公开接口

**1. `_common/cells.py` — 格编号与点→格聚合（从 `ncei/trackline/file_cells.py` 下沉）**

```python
def compute_bins(lon: np.ndarray, lat: np.ndarray, cell_deg: float = 1/60)
    -> tuple[np.ndarray, np.ndarray]                      # int64, 与现 trackline 逐值同
def encode_cell_key(lon_bin, lat_bin) -> np.ndarray       # 现 _encode_cell_key
def cell_id_from_bins(lat_bin, lon_bin, cell_size: str = "1min") -> np.ndarray
def cell_centers(lon_bin, lat_bin, cell_deg) -> tuple[np.ndarray, np.ndarray]
def aggregate_points(points: pd.DataFrame, *, cell_deg: float = 1/60,
                     extra_aggs: dict | None = None) -> pd.DataFrame   # 现 trackline aggregate_points 原样
def attach_constant_cols(cell_df, **id_columns) -> pd.DataFrame         # 现 trackline 版原样
```

- trackline `file_cells.py` 改为 re-export（保持 `aggregate_track_file` 签名不变，外部 `11-swot-ssl-encoder` 与 swath 都经它导入）。
- JAMSTEC `file_cells.aggregate_chunk` 改调 `compute_bins/cell_id_from_bins/aggregate_points`，其独有列（elev、n_date/n_time/n_sonar_idx、`median_depth_m_positive_down` 命名、单点 std=0）经 `extra_aggs` 与列重命名参数保留。
- 深度列名差异（`median_depth_m` vs `median_depth_m_positive_down`）、单点 std（NaN vs 0.0）、三元组去重列开关，均为显式参数。
- **等价核对**：JAMSTEC 用 11-12 `jamstec_refactor_check.py` 的 file-cells/merge-cells 小输入（9 份 QC 点表 → 正式逐文件格 3,999 行）重跑，比较对象 `jamstec/multibeam/derived/file_cells_1min_sample/` 与正式表同键行；trackline 用 `trackline_refactor_check.md` 的 file-cells 行（NC 1,437 格、XYZ 308 格、MRAR 2,295,535 格）对照正式产品；swath 由 P 完成后以 `_common/tests/test_mb_round2_quality.py::test_shared_aggregation_preserves_duplicates_and_unique_median` 加 `swath_rebuild_20261112` 四航次 L2 重算对照。

**2. `_common/cell_merge.py` — 文件格→格合并（file-balanced median 核）**

```python
def merge_cells(fc: pd.DataFrame, *, group_cols: list[str],      # ["cell_id"] 通用
                value_col: str, id_cols: dict[str, str],         # file_id / track_id / cruise_id_guess 映射
                extra_counts: list[str] | None = None,
                dominant: bool = True) -> pd.DataFrame
```

- 从 JAMSTEC `merge_cells.py:176` 与 `qcfiltered_cells.py:68` 的**逐行相同**聚合核（diff 已证）抽出；06c 直接改调核心并保留 `qcfiltered`/`quality_filter_version` 两列外挂。
- trackline `merge_branch` 的 median-of-medians 公式同核，但其来源/完整性计数、manual_review 聚合、理由拼接、lat_band 分区与自检保留在 trackline 层（只替换 groupby 核心）。三线计数口径（n_file_cells vs n_track_cells）经 `id_cols` 映射。
- **等价核对**：JAMSTEC 用 06c/04b 的 20 目标格+322 贡献文件小输入（11-12 `quality` 行）对照 `derived/{cells_1min,cells_1min_qcfiltered}` 同键行；trackline 用 `merge-cells` 三分支小输入（124,550/5,960/9,019,383 格）对照发布 sample 数据集；swath 侧排 P 之后，用 `aggregate_cruise` 分区不变性测试（现 `test_cell_partition_does_not_change_statistics`）。

**3. `_common/overlap_residuals.py` — 重叠/留一残差与稳健统计**

```python
def residuals_to_cell_reference(fc: pd.DataFrame, cells: pd.DataFrame,
                                value_col: str, ref_col: str) -> pd.DataFrame       # 05/09 同构
def leave_one_group_out_residuals(fc: pd.DataFrame, value_col: str,
                                  group_col: str) -> pd.DataFrame                    # 06a B/C 向量化
def residual_stats(values: pd.Series) -> dict            # median/mean/std/mad/iqr/rmse/p05/p95/abs_*
def nmad(values) -> float                                # 现 _common/singlebeam_bias.nmad 原样（1.4826）
def mad_raw(values) -> float                             # 无系数族
def safe_quantile(values, q) -> float; def safe_rmse(values) -> float
def aggregate_residuals(residuals, group_cols, stats) -> pd.DataFrame
```

- `leave_one_group_out_residuals` 把 06a 的逐格 Python 循环（`extreme_bias.py:186-231`）改为一次向量化留一（对每格按 group_col 排序前缀/后缀中位数或按 groupby filter），语义为"对其他航次/其他文件的中位数"，全量适用——这是 11-20 第 9 项的直接构件。当前无全量实现，属新能力放核心而非第三份拷贝。
- MAD 两族（带/不带 1.4826）必须保留两个名字；`residual_stats` 输出键与 JAMSTEC 05 的 `_bias_agg_dict` 键一致以保列名。
- trackline `quality_overlap.make_branch_residuals` 的 join/防漏检查（单 track 格不入、分支匹配断言）与 spot-check 留在调用层。
- **等价核对**：JAMSTEC 用 05 的 50 文件 sample（残差 23,909 行 + 三张汇总）与 06a sample（候选残差 22,378 行、audit、推荐动作 TSV 逐字节）对照；trackline 用 quality-policy sample 的 58,388 分支内残差行对照发布样表；留一向量化新函数在 06a sample 上与现循环版逐值对照后才用于 11-20。

**4. `_common/file_disposition.py` — 证据→规则→动作框架**

```python
@dataclass
class DispositionRule:
    action: str                     # exclude / review / keep / adjust / reject
    evidence: str                   # 列名或表达式
    threshold: tuple[float, float]  # 闭开区间
    min_overlap: int
def apply_rules(evidence_table: pd.DataFrame, rules: list[DispositionRule],
                reviewed_exceptions: pd.DataFrame | None) -> pd.DataFrame  # 动作+理由列
def iterate_to_fixed_point(build_evidence, rules, max_rounds: int) -> ...  # 11-20 第 10 项迭代
```

- 只框架不阈值：JAMSTEC 06 的常数（500/50/50 m）与人工例外表、trackline 28/30 的区域规则、11-20 的 IHO TVU(d) 草案全部作为规则表传入。`extreme_bias._classify_action` 与 `file_quality.build_quality_flags` 的规则部分、`disposition.disposition_row` 的阈值分支改调它；例外规则表加载用现 `jamstec/multibeam/rules.py` 的形态（配置文件 + 加载器，不硬编码）。
- **等价核对**：JAMSTEC 06b 正式 flags（5,083 行、21 列）与推荐动作 TSV 逐字节；trackline 28/30 用 `lon068_lat018` 区域与 odp130jr 全球小输入对照（11-12 trackline 表的 regional-quality/global-disposition 行）。

**5. `_common/cell_tiers.py` — 格分层**

```python
def classify_tiers(cells: pd.DataFrame, *, a: dict, b: dict, weights: dict) -> pd.DataFrame
```

- 现行唯一定义在 `jamstec/multibeam/validation_cells.py:76-95`（A/B/C 参数与权重 1.0/0.7/0.4）；向量化 `is_a/is_b` 版本为准，参数 dict 化后 JAMSTEC 07 与 11-20 第 11 项共用。同时删除无调用方的 `classify_tier` 行版（§三）。
- **等价核对**：JAMSTEC 07 的 20 目标格小输入对照 `primary_ship_validation_cells_1min` 同键行的 quality_tier/validation_weight。

**6. `_common/io_manifest.py` — sha256 与产品 manifest（收尾级，低优先）**

```python
def sha256_file(path: Path) -> str            # 合并 download/global_grid/global_disposition/swath 四份循环
def write_product_manifest(path: Path, fields: dict, inputs: dict[str, Path]) -> None
```

- 各产品 manifest JSON 结构保持不变（只换写出与输入哈希计算），对照按"结构+输入哈希值"不含时间戳。
- **等价核对**：`ncei/download` 的 18 项测试（`test_ncei_download.py`，含 41 兼容日志）＋ global-grid 小输入分区 manifest 字段对照。

### 语义统一与必须保留的差异一览

| 项 | 可统一 | 必须保留为参数/两族 |
| --- | --- | --- |
| 分箱公式、cell_id 字符串、cell_key | 是（已逐值同） | cell_size 参数化（JAMSTEC 接口形态） |
| median-of-medians 合并核 | 是 | 分组键（file/track）、深度列名、计数列名、附加列集 |
| 残差统计集（median/mean/std/MAD/IQR/RMSE/quantile） | 是 | MAD 无系数 vs NMAD 1.4826 两名并存 |
| 留一残差语义 | 是（向量化重写） | 参照组（cruise/file）为参数 |
| 处置执行框架 | 是 | 一切阈值与例外表为配置 |
| A/B/C 定义 | 是（JAMSTEC 定义为默认参数） | 阈值/权重可调 |
| 原子写入、日志、markdown_table | 已统一（`_common`），剩 8 份 markdown_table 副本收敛为 max_rows 参数 | quality_policy=40、validation=60 的默认值 |

### 实施约束

- 所有替换走"核心落地 → 单线切换 → 小输入逐值对照 → 下一线"顺序；每线对照脚本复用 11-12 的 `jamstec_refactor_check.py` / `trackline_refactor_check.md` 驱动与参考产品（正式表按键取行）。
- `_common/mbsystem.py`、`ncei/swath/` 不动，直到 P 提交；swath 从 `ncei.trackline.file_cells` 导入改到 `_common.cells` 也排在其后（对 swath 而言是导入路径替换，聚合语义已经共享，对照量小）。
- 外部消费者 `11-swot-ssl-encoder` 依赖 `ncei.trackline.file_cells.aggregate_track_file` 签名：核心下沉后 trackline 模块保留同名 re-export，不要求外部仓库同步改。

## 三、超大模块拆分建议（>700 行逐个）

拆分通则：每个阶段模块分三层——计算（纯函数，可进 `_common` 核心）/ 读写与编排（路径表、manifest、resume）/ 报告文本生成（`make_report`/`write_report`/`generate_report` 的 `lines.append` 串）。报告层是最大的机械块（trackline 各模块 80–290 行、JAMSTEC 100–350 行），拆出后多数模块降到 700 行以下。已完成的对照记录（11-12 两份 check md/tsv）直接当作拆分不改变行为的等价证据格式。

### ncei/trackline（7 个 >1000 行模块）

**1. `quality_overlap.py`（1,839 行）→ 拆 4**

| 新文件 | 内容 | 行数估计 |
| --- | --- | --- |
| `source_overlap.py` | 分支内残差：`make_branch_residuals`、`summarize_tracks`、`summarize_branch`、`source_build_breakdowns`、`run_source_overlap`（`:523-738,921-1081`） | ~450 |
| `branch_overlap.py` | 跨分支：`make_pair_overlap`、`summarize_pair`、`branch_build_breakdowns`、`make_cross_check_table`、`run_branch_overlap`（`:1220-1512,1674-1839`） | ~480 |
| `overlap_report.py` | `source_make_report`（`:740-908`，171 行）+ `branch_make_report`（`:1513-1668`，158 行）+ 共享 `summarize_residual_distribution`/`summarize_distribution` | ~400 |
| 计算函数下沉 | `safe_quantile`/`safe_rmse`/`safe_mad`、`atomic_write_parquet_frames`、`compute_lat_band`、读取层（`read_branch_overlap_cells`/`read_selected_file_cells`/`read_branch_cells`） | 进 `_common`（§二）或包内 `overlap_io.py` |

删除项：`source_make_report` §6 "AUV Sentry deep-dive"（`:826-865`）是一次性诊断分支——审计已完成、结论进入处置规则，证据是它只出现在报告文本、无产品列依赖；连同其 only-consumer 数据准备一起删。`spot_check_pair_from_dataset`（`:1454-1494`）是主代理当时要求的抽查钩子，保留（run 路径 `:1757` 在用）。

**2. `file_cells.py`（1,407 行）→ 核心 + 驱动 + 报告**

- `aggregate_points`/`attach_constant_cols`/`_encode_cell_key`/`_decode_cell_key`/`selection_columns`/`point_selection_mask`/`record_exclusion_mask`（`:257-503`）下沉 `_common/cells.py`（§二），本模块 re-export。
- `aggregate_track_file`（`:505-601`）+ `aggregate_mrar`（`:603-775`）留作驱动层。
- `make_report`（`:886-1054`，169 行）拆出；`load_bbox_only_divergent_track_ids`/`derive_manual_review_flag`/`select_workload`（`:775-885`）是编排层。
- 结果：模块约 700 行（re-export + 驱动 + 编排），报告独立。

**3. `quality_policy.py`（1,309 行）→ 规则引擎 + 应用 + 报告**

- 规则 DSL（`Token/ExprNode/Parser/Rule` 解析器，`:339-625`，约 290 行）是独立纯计算，拆 `policy_rules.py`。
- `SliceTables`/`EvalContext`/应用与校验（`:676-1121`）留主模块。
- `make_report`（`:1123-1200`）拆出；`markdown_table` 本地副本（`:1102`，max_rows=40）换共享版参数。
- 死代码：`stratified_sample`（`:252-272`）无调用方（grep 全仓仅定义处）；`first_sentence` 仅被 `Rule.notes` 用，随 DSL 走。

**4. `supplementary_qc.py`（1,300 行）**

- 计算（`compute_per_track_checks`/`bbox_jaccard`/`process_intersect_pair`，`:138-461`）/ 编排（两个 process + 两个 select）/ 报告（`make_report` `:648-932`，285 行）三段拆开即可到 700 行以下；模块本身职责单一，不必跨文件。
- `markdown_table` 副本（`:624`）删除换共享。

**5. `entry_manifest.py`（1,164 行）**

- `build_entry_rows`（`:183-376`，194 行）纯计算；`process_primary_entry`/`process_regional_mrar`（`:377-612`）编排；`make_report`（`:637-877`，241 行）拆出；`markdown_table` 副本（`:613`）删。

**6. `crossover.py`（1,101 行）**

- 几何计算（`grid_candidate_pairs`/`exact_intersections`/`orient_and_filter`/`pair_and_track_stats`，`:380-764`）/ 区域编排（`RegionTracks`/`load_region`/`run_crossovers`）/ 报告（`write_report` `:816-1006`，190 行）三层；NMAD 已共享（`_common.singlebeam_bias`），几何核心暂不进 `_common`（唯 trackline 使用）。

**7. `disposition.py`（828 行）**：规则行 `disposition_row`/`build_quality_region`（`:260-461`）在 §二.4 框架落位后改调框架；`build_report`（`:468-718`，250 行）拆出。

### jamstec/multibeam（>700 行模块）

**8. `manifest.py`（972 行）**：`audit_dat_file`（`:215-484`，270 行，含头解析）拆 `dat_audit.py`；`write_audit_report`（`:735-867`，133 行）拆报告层；规则函数（`_lon_ok` 等 `:115-141`）随 audit 走。

**9. `standardize.py`（860 行）**：`parse_chunk`（`:182-251`）纯解析；`process_file`（`:252-496`，245 行）编排；`write_point_schema_doc`（`:497-573`）与报告合并。无报告大块，拆两层即可。

**10. `overlap.py`（855 行）**：计算（`compute_residuals`/`_bias_agg_dict`/`aggregate_bias_by_group`/`compute_cell_residuals`/三个 flag 函数 `:166-318`）大部分下沉 `_common/overlap_residuals.py`（§二）；`read_file_cells` 合并三份之一；`write_report`（`:319-482`，164 行）拆出。

**11. `file_cells.py`（853 行）**：`aggregate_chunk`/`_combine_chunk_cells` 下沉后剩驱动与 manifest；`write_report`（`:501-578`）拆出；`estimate_only`（`:580-620`）见死代码节。

**12. `extreme_bias.py`（852 行）**：`compute_residuals` 的留一循环（`:163-236`）换 `_common` 向量化核；`_classify_action`/`apply_recommendations`（`:356-453`）改调处置框架；`write_report`（`:555-647`）拆出。

**13. `merge_cells.py`（669）、`qcfiltered_cells.py`（639）、`compare_cells.py`（640）、`file_quality.py`（635）、`validation_cells.py`（542）**：均 <700，merge 核下沉（§二.2）与报告拆出后自然降到 400–500 行，无需独立拆分方案。

### 死代码与一次性分支（grep 证据）

| 项 | 位置 | 证据 |
| --- | --- | --- |
| `classify_tier`（行版） | `jamstec/multibeam/validation_cells.py:76-95` | 全仓引用计数 1（仅定义）；run 内 `:140-155` 用独立向量化重写，语义相同 |
| `stratified_sample` | `ncei/trackline/quality_policy.py:252-272` | 全仓引用计数 1（仅定义） |
| `read_nc_lonlat` | `_common/io_helpers.py:33-47` | 引用计数 1（仅定义）；`read_xyz_lonlat` 同文件被 `test_r2_classifier.py:159` 使用需保留 |
| `estimate_only` ×4（JAMSTEC） | `file_cells.py:580`、`merge_cells.py:408`、`overlap.py:484`、`point_qc.py:453` | 有 CLI `--estimate-only` 调用方，非死代码；内容是"每文件 ~5000 格、~300 B/行"的拍脑袋估算（`file_cells.py:592-597` 注释自认 conservative estimate），对已全量运行完毕的链不再有决策价值，建议随 CLI 选项一并删除（`standardize._estimate:836` 同理）——删除前与主代理确认 |
| AUV Sentry deep-dive 报告节 | `ncei/trackline/quality_overlap.py:826-865` | 一次性审计结论，无产品依赖（见上文） |
| `markdown_table` 本地副本 ×8 | trackline 各模块 | `_common/script_utils.py:53` 已有共享版；副本仅 max_rows 默认不同（40/60/20），换参数调用 |
| `compute_lat_band` ×4 | trackline | 取值相同、dtype 契约不同（int64 vs Int64，11-12 已核对 `trackline_refactor_check.md:44-47`）；合并为一个带 `nullable: bool` 参数的版本，产品 dtype 以参数保住 |
| `select_workload` ×3 | `entry_manifest.py:541`、`supplementary_qc.py:462`、`file_cells.py:821` | 骨架同（full/test100/sample 分层），池定义各异；建议不合并——合并参数化反而比三份直白实现难读，仅把 `full/test100` 早退逻辑提为共享小函数 |
| `fmt` ×3（`crossover.py:810`、`disposition.py:462`、`global_disposition.py:334`） | 报告数值格式化 | 随报告层拆分各归各文件，不值得共享 |

AST 扫描方法：对 `ncei/trackline`、`jamstec/multibeam`、`_common` 全部模块统计每个顶层 def/class 名在全仓（含 `_common/tests`）的出现次数，≤1 即无调用方；上表为全部命中（另核对了 `spot_check_pair_from_dataset` 等抽查钩子确有 run 路径调用）。

## 四、`ncei/code/` 归档判断

### 现行调用方

| 脚本 | 用途 | 现行调用方（grep 证据） |
| --- | --- | --- |
| `41_tier_a_gapfill.py`（543 行） | platforms_tree inventory→diff→download→merge 守护循环 | 无人调用：`zeropool-gapfill.service` 已不存在（`systemctl --user status` 报 could not be found），`ps` 无相关进程；代码内引用只有自身 docstring 与 `ncei/code/README.md`、历史任务文档。`--raw-root`/`--queue-order` 两个 Tier C 新增选项已移植进 `ncei.download`（`ncei/download/__main__.py:102-114`，10-30 任务记录 18 项测试通过、副本对照一致） |
| `download_tier_a_round2.py`（229 行） | 第一版 Tier-A 下载器 | 无；README 记 superseded by 41（含 41 docstring 记录的 silent-skip 缺陷史） |
| `41_gzip_preflight.py`（89 行） | `gzip -t` 完整性预检 | 无运行调用方；等价能力在 `ncei/download/verify.py:16`（`check_gzip`）+ `completeness`，且 swath 流式链在 `ncei/swath/pipeline.py:42`（`gzip_source_integrity`）按文件即时校验 |
| `32_mb_round2_completeness.py`（320 行） | 下载完整性审计 | 无；等价能力在 `ncei/download/verify.py:26`（`completeness`，按 trees.json 比对盘上文件并写表） |

### 下载状态

零估计池下载已于 2026-11-14 结束（11-20 PRD 现状节）。工作目录 `/mnt/data1/pub/ship/ncei/_work/zeropool_gapfill/` 的 `download.out` 末轮（11-14 11:26）显示剩余 1 个文件（`CC_BlockA00` 的一个 metadata txt，`failed:curl_0rc35`，URL 含 `&amp;` HTML 实体，疑为列表解析出的坏 URL）反复重试后守护退出；台账合并至 2,869,411 行。Tier C 记录已写（`ncei/derived/mb_round2/_runs/tierC_download_record.md`）；**零估计池独立下载记录尚未写**（`_runs/` 只有 tierB/tierC 两份，10-30 PRD 收尾清单要求两份记录 + 台账备份清理）。

### 判断

四个脚本可全部归档（git rm + `docs/code_archive.md` 登记），前置条件两项：

1. **补零估计池下载记录**（`ncei/derived/mb_round2/_runs/zeropool_download_record.md`，格式同 tierC 记录）：247 航次队列、ok 文件数/体量（台账 `worker=zeropool-gapfill`）、60 个 Fugro 商业船无文件缺口、CC_BlockA00 坏 URL 尾巴、data1 余量。这是 41 最后一次运行的唯一结果记录，归档前必须落纸。
2. **确认无守护进程将重启**：systemd 单元已删，`supervise.sh` 若被手动重启会找不到 41——归档提交信息中注明"重启下载用 `python -m ncei.download run`"（README 已给出现成命令）。

台账 `.bak-*` 清理（857 个 → 只留最新 + `bak-20261029-063250`、`bak-20261030-211121`）是用户已同意的独立动作，见 11-20 PRD，不阻塞代码归档。

`ncei/code/__init__.py` 与 `README.md` 随目录整体移除；`README.md` 中"Where the processing code went"的指引已由根 `README.md` 与 `docs/code_archive.md` 覆盖。

## 五、测试覆盖与等价证明

### `_common/tests/` 现状（102 项测试，按包）

| 测试文件 | 项数 | 覆盖包 | 内容 |
| --- | ---: | --- | --- |
| `test_file_io.py` | 7 | `_common` | 原子写入合同 |
| `test_script_utils.py` | 9 | `_common` | 日志/markdown_table/ensure_columns |
| `test_r2_classifier.py` | 11 | `_common`（+真实 fixture） | R2 sb/mb 分类；真实 `ncei/tracklines_xyz/` 缺失时跳过 |
| `test_ncei_download.py` | 18 | `ncei.download` | inventory/diff/fetch/merge/verify、41 台账兼容 |
| `test_jamstec_pipeline.py` | 4 | `jamstec.multibeam` | 命令 help、shard 命名合同、复核例外表与动作语义 |
| `test_mb_round2_quality.py` | 16 | `ncei.swath` | 选点、聚合共享、分区不变性、断点续跑 |
| `test_swath_formats.py` | 14 | `ncei.swath` | 格式解码、版本选择 |
| `test_swath_standard_qc.py` | 14 | `ncei.swath`+`_common.mbsystem` | P 的标准质控阶段 1（11-20 任务，未提交） |

**缺口：`ncei.trackline`（约 18,200 行）没有任何单元测试**——11-12 重构的 trackline 等价证据全部来自"小输入 × 正式产品逐值对照"驱动（`trackline_refactor_check.md`），不是 unittest。JAMSTEC 亦只有合同级测试，等价同样靠产品对照（`jamstec_refactor_check.md`，54 产品 0 差异）。

### 重构等价证明方案

两层证据，逐线切换时缺一不可：

1. **产品对照（数值等价，11-12 已有可复用驱动）**
   - JAMSTEC：`research/jamstec_refactor_check.py`（342 行驱动）+ `derived/refactor_check/comparison_results.tsv` 格式；小输入与参考产品清单直接复用 11-12 表格（file-cells 9 份 QC 点表 3,999 格、merge 20 目标格 322 文件、quality 五阶段 51,770 行、validation 20 格）。
   - trackline：`trackline_refactor_check.md` 的 19 命令小输入表（file-cells NC/XYZ/MRAR、merge 三分支、quality-policy 58,388 残差行、regional/global 各小输入）。
   - swath：`swath_rebuild_20261112` 四航次 L2 重算对照（11-12 streaming-rebuild `result.md` 的四组 23 列逐值比较）+ `test_mb_round2_quality.py` 的聚合/分区测试。
   - 比较口径沿用 11-12：列序、dtype、行键、精确值、缺测位置；时间戳与运行时间除外。
2. **单元测试（合同保持）**
   - 现有 102 项必须始终通过（`python -m unittest discover _common/tests`）。
   - 新增：`_common/cells.py`、`_common/cell_merge.py`、`_common/overlap_residuals.py` 各配小 fixture 测试（构造 2–3 文件 × 若干格的合成点表，断言 median-of-medians、留一残差、MAD/NMAD 两族、cell_id 字符串），把"语义差异参数"锁成回归合同；swath 侧现有 `test_shared_aggregation_preserves_duplicates_and_unique_median`、`test_cell_partition_does_not_change_statistics` 在导入路径切换后原样保留。
   - 死代码删除项（§三表）不改变运行路径，产品对照即足够；`classify_tier` 行版删除由 `test_jamstec_pipeline` 的 help/合同测试兜底。

### 逐线验收命令（仓库根，单线程环境变量组）

```bash
python -m unittest discover _common/tests                      # 102 项基线
python .trellis/tasks/11-12-ship-refactor/research/jamstec_refactor_check.py   # JAMSTEC 线
# trackline 线：按 trackline_refactor_check.md 的 run_samples/check 驱动重放
python -m ncei.swath run --cruises NT05-06 HNRO05RR HNRO07RR --workers 16 \
  --output-root <scratch>   # P 完成后；对照 swath_rebuild_20261112 同名航次
```

### 与 11-20 标准质控的衔接

共用核心（§二）落地并以两线对照验收后，11-20 阶段 2 的文件格、留一残差、处置迭代、A/B/C 分层直接调用 `_common` 对应模块，不再新增第三份实现；阶段 2 自身的验收（PRD 完成核对节）叠加在其上。
