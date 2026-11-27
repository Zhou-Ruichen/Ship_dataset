# 全球 1′ 船测实测格 r3 独立复核报告

- **复核对象**：`ncei/derived/global_grid_1min_r3/` 及上游 r3 产物（`swath_qc_20261120_file_r3/`、`validation_cells_1min_r3/`、`singlebeam/file_cells_1min_final_r3/`）与提交 `6ff8ec1`、`35c4f0e`、`5a680c7`
- **复核口径**：只读独立重算（`/opt/miniforge3/bin/python -I`，`workers ≤ 8`，未修改任何仓库代码/产品/台账，未触碰 `ship-pilot-*` 服务）
- **复核日期**：2026-11-28

---

## 总体结论：**修正后可交付**

### 判定依据

r3 的主体工程实现与构建者报告（`r3_build.md`、`r3_audit.json`）高度一致：全量 30,907,171 格核心不变量（唯一性、合法分箱、正有限水深、分区计数、层/来源归属）、swath 导航预排除与文件单元 TVU 质控、JAMSTEC 优先与 swath 航次等权两阶段中位数、北极分箱修正、非正单波束过滤及 GEBCO 覆盖率重算均通过独立逐项核验（0 项数值偏差），18 项相关单元测试全部通过。

但独立复核发现了 **3 项交付前必须处理的问题**（其中 1 项为高危数据质量回归、1 项为溯源与复现断裂、1 项为列语义与文档契约冲突），因此当前版本不应直接交付下游切换，需完成定向修正并重跑下游快速步骤后交付：

1. **【高危数据回归·必修】单波束处置规则顺序缺陷在 r3 中被放大，将 19 条 r2 原先拒收的严重系统偏差航线“释放”并无标记写入 `global_grid_1min_r3`，污染 15,171 个单波束独有格**：
   `ncei/trackline/disposition.py:267-275` 将 `flag_large_unapplied_bias` 置于 `reject` 之前。r3 多波束覆盖扩大 9× 后，19 条在 r2 被 `reject` 且在 r3 **仍以 1.76×–34.75× 超过 3×NMAD 交叉点拒收阈值**、带有 **−2,979 m 至 +515 m** 巨幅系统偏差的航线（如 `ra188-16` 偏差 −2,978.6 m / 3,555 同格 / 3,569 交叉点、`02580` 偏差 −1,407.7 m / 34.75× 阈值）命中了 `flag_large_unapplied_bias` 从而绕过 `reject`；随后 `ncei/trackline/global_grid.py:66` 仅过滤 `track_disposition != "reject"`，把这 19 条航线按原始深度无标记写入 `global_grid_1min_r3`（加上既有 2 条 `flag_large_unapplied_bias` 航线共影响 26,262 个独有格）。此外，`r3_build.md` 的三类转移表将 `flag_large_unapplied_bias` 并入 `keep`，掩盖了该回归。
2. **【溯源与复现断裂·必修】r3 单波束交付层 manifest 缺失代码提交与输入/输出哈希，且 r3 权威处置表等关键中间产物仅存放在临时工作树 `ship_r3_build_35c4f0e`**：
   `ncei/derived/singlebeam/file_cells_1min_final_r3/product_manifest.json` 无 `code_commit`、无 `input_sha256`、无 `output_sha256`，其 `source_paths`（4/4）与 `output_paths`（3/4，含 r3 `track_quality.parquet`）均硬编码指向临时 git worktree `/mnt/data2/00-Data/ship_r3_build_35c4f0e/...`；主仓库 `ncei/derived/sb_track_quality_global/track_quality.parquet` 仍是 **r2 旧表**。一旦清理临时工作树，r3 的处置表、偏差表与极点重建后的 `sub6672c__xyz.parquet` 将全部丢失，破坏按 manifest 固定与复现输入的要求。同时 `global_grid_1min_r3/product_manifest.json` 缺少 18 个输出分区的 SHA-256，`swath_qc_20261120_file_r3/run_parameters.json` 缺少输入 `swath_rebuild_20261120` 及输出 `combined_cells_1min.parquet` 的哈希。
3. **【列语义与文档契约冲突·交付前必须修正/统一】`vertical_datum_unharmonized` 在 `ncei_swath` 上对全部 18,809,775 个深水（>200 m）格恒为 `True`，与 `r3_build.md` 表述不一致**：
   `ncei/swath/qc_products.py:227` 对所有 swath 格硬编码 `vertical_datum_unharmonized = True`，而 `ncei/trackline/global_grid.py:139-142` 对 `jamstec` / `ncei_singlebeam` / `ncei_multibeam` 仅在 `is_shallow`（`depth_m <= 200`）时置 `True`。结果全表 63.4%（19,592,565 格）标为 `True`，但 `r3_build.md` 仅称“`≤200 m` 标注 `vertical_datum_unharmonized`”。若下游据此过滤深水数据，将误删全部 1,881 万个深水 swath 格。

以上三项均可在**不重跑 swath 重建与 swath TVU 质控**的前提下快速修复（修改 `disposition.py` 规则顺序、`global_disposition.py` manifest 与归档路径、统一 `vertical_datum_unharmonized` 语义及规范文档，再重跑 `global-disposition`、`global-grid` 与 `global_grid_audit`）。

---

## 逐项判断表

| 核验维度 | 子项 | 判断 | 关键证据与结论摘要 |
| --- | --- | --- | --- |
| **1. 代码审计** | 1a. swath 导航预排除与 TVU 质控（`6ff8ec1`） | **符合** | `ncei/swath/qc.py:72-135`、`qc_products.py:164-240` 在首轮 LOO 计算前排除 91 文件（18,361 文件格）与 2,028 文件格（合计 20,389），0 条被排除记录进入 `unit_actions.parquet` 或首轮证据。 |
| | 1b. 同格优先级、两阶段聚合与旧 XYZ 补遗（`35c4f0e`） | **符合** | `ncei/trackline/validation_swath.py:23-133` 严格执行 `JAMSTEC > NCEI swath > legacy XYZ`；20 个多航次格抽样回溯原始文件格，两阶段航次等权中位数误差 `0.0 m`。 |
| | 1c. 极点分箱修正与其他产品影响（`6ff8ec1`） | **符合（附注）** | `_common/cells.py:11-22` 正确将 `lat=90°` 夹逼到 `10799`、`lon=180°` 折返到 `0`；扫描确认全库仅 `sub6672c__xyz` 有 1 格越界。附注：主仓库无轮次中间层 `file_cells_1min/sub6672c__xyz.parquet` 仍为旧值。 |
| | 1d. 单波束偏差/处置重算与合并（`35c4f0e`） | **有问题** | 确认输入已替换为 r3 新多波束（5,059 条航线同格数增加，27 条抽样航线重算偏差误差 `0.0 m`）；但 `ncei/trackline/disposition.py:267-275` 规则顺序缺陷导致 19 条 r2 `reject` 严重偏差航线在 r3 变为 `flag_large_unapplied_bias` 并被 `global_grid.py:66` 无标记写入主网格（污染 15,171 格）。另 `vertical_datum_unharmonized` 跨源语义不统一（`qc_products.py:227` vs `global_grid.py:139-142`）。 |
| | 1e. 审计脚本 TVU 修正（`5a680c7`） | **符合** | `ncei/trackline/global_grid_audit.py` 复用质控 `tvu()` 函数；18 项单元测试（`test_global_grid_r3.py`、`test_cells.py`、`test_swath_cross_cruise_qc.py`）全部通过。 |
| **2. 产品全量重算** | 2a. 行数、唯一性、分箱、水深有效性 | **符合** | 30,907,171 行，18 分区逐区匹配，`cell_id` 0 重复，分箱 `lon∈[0,21599]` / `lat∈[0,10799]`，非正/非有限主深度 0 格，非正 SB 诊断值 0 格，北极格已迁至 `1min_10799_13800`。 |
| | 2b. `source_layer` / `source_provider` 计数与权重 | **符合** | `ncei_swath` 19,258,408、`jamstec` 2,394,115、`ncei_multibeam` 1,501、`ncei_singlebeam` 9,253,147；与 `r3_build.md` 100% 精确一致。 |
| | 2c. r2 vs r3 逐格差异与 GEBCO 覆盖率 | **符合** | 共有 15,213,553、新增 15,693,618、消失 31,676、深度变化 3,854,435（非零差中位数 `+6.10 m`，P05/P95 `−98.60 / +178.46 m`）；GEBCO 海洋格占用率 `9.892% → 20.056%`，面积比 `11.333% → 22.159%`，与报告精确一致。 |
| **3. 抽样逐格追溯** | 3a. 消失的 31,676 格（抽样 26 格 + 全量归因） | **符合** | 全量 100% 归因（0 格未解释）：31,354 格来自 r3 新拒收单波束航线、321 格来自非正深度过滤（`_diagnostics/rejected_sb_cells.parquet`）、1 格为北极越界格迁入合法格。26/26 抽样吻合。 |
| | 3b. 164 条处置变化单波束航线（抽样 28 条） | **有问题** | 偏差重算（`n_unique_triples` 加权中位数）与最终文件深度写入 100% 精确（误差 `0.0 m`）；但追溯发现 5 类转移中有 19 条为 `reject → flag_large_unapplied_bias` 严重回归（见 1d）。 |
| | 3c. JAMSTEC × swath 超 `2√2·TVU` 15,114 格（抽样 25 格） | **符合（附已知限制）** | 25/25 抽样在 `global_grid_1min_r3` 中主值 100% 保持 JAMSTEC 原值（误差 `0.0 m`），swath 附加列匹配航次中位数（误差 `0.0 m`）。问题高度集中于 `RR2204`（4,340 格，其中 4,303 格自身超差约 1,500–2,500 m），其 JAMSTEC 区外有 18,853 个单航次 swath 独有格存在外溢风险，记为已知限制。 |
| | 3d. 旧 XYZ 保留的 1,501 格（抽样 25 格） | **符合** | 1,501 格均不在 JAMSTEC 与 swath 中（原 4,659 格中 3,158 格已被 swath 替代），7 个来源航次均不在 swath 已完成台账中；25/25 抽样（含全部 3 个 `high_confidence` 格）与主网格精确一致。 |
| **4. Manifest 溯源** | 4a. `global_grid_1min_r3/product_manifest.json` | **部分有问题** | 5,366/5,366 输入 SHA-256 全部匹配、`code_commit` 有效、`round="_r3"` 一致；但缺少自身 18 个分区的 `output_sha256`。 |
| | 4b. `validation_cells_1min_r3/product_manifest_*.json` | **符合** | 5/5 输入 SHA-256 与输出 SHA-256 均精确匹配，`code_commit` 有效，`round="_r3"`。 |
| | 4c. `singlebeam/file_cells_1min_final_r3/product_manifest.json` | **有问题** | 缺 `code_commit`、缺 `input_sha256`、缺 `output_sha256`，且路径绑定临时工作树 `ship_r3_build_35c4f0e`；主仓库 `track_quality.parquet` 仍是 r2 版本。 |
| | 4d. `swath_qc_20261120_file_r3/run_parameters.json` | **部分有问题** | `code_commit` 有效，2 个导航排除输入与 config SHA-256 匹配；但 `config_path` 指向临时工作树 `ship_r3_qc_6ff8ec1`，且缺少上游 `swath_rebuild_20261120` 与输出 `combined_cells_1min.parquet` 的哈希。 |

---

## 问题分级清单（必答项 5）

### A. 交付前必须修复的问题（Blockers）

1. **修复 `disposition.py` 规则优先级，阻止 19 条严重偏差航线从 `reject` 逃逸为 `flag_large_unapplied_bias` 并进入 `global_grid_1min_r3`**
   - **根因位置**：`ncei/trackline/disposition.py:267-275`（`flag_large_unapplied_bias` 排在 `reject` 之前）与 `ncei/trackline/global_grid.py:66`（仅按 `track_disposition != "reject"` 过滤，不排除也不透传 `flag_large_unapplied_bias`）。
   - **量化影响**：r3 共 21 条 `flag_large_unapplied_bias` 航线，占 `global_grid_1min_r3` **26,262 个单波束独有格**。其中仅 `elt18`（交叉点比值 `0.661`）与 `elt19`（`0.992`）未超过 3×NMAD 阈值；**其余 19 条在 r2 全为 `reject`，且在 r3 全部仍满足 `crossover_post_threshold_ratio_median > 1.0`（范围 `1.76×`–`34.75×`）**，带有 **−2,978.6 m 至 +515.0 m** 的系统水深偏差，直接污染 **`15,171` 个单波束独有格**。
   - **修复方案**：在 `ncei/trackline/disposition.py:267-275` 将 `reject` 规则移至 `flag_large_unapplied_bias` 之前（使 `flag_large_unapplied_bias` 仅保留其原始设计意图——像 `elt18`/`elt19` 那样交叉点未超 3×NMAD 阈值但存在未施加偏差的航线），随后重跑 `global-disposition`、`global-grid`（建议输出前清理旧 `r3` 目录或按规范核对轮次策略）及 `global_grid_audit`。

2. **补齐 r3 溯源链，解除对临时 git worktree 的路径依赖**
   - **根因位置**：`ncei/trackline/global_disposition.py` 未在 `file_cells_1min_final_r3/product_manifest.json` 写入 `code_commit`、`input_sha256`、`output_sha256`，且在 worktree 内运行时把 worktree 绝对路径（`/mnt/data2/00-Data/ship_r3_build_35c4f0e/...`）写入了交付层 manifest；r3 的 `track_quality.parquet` 和 `track_bias_summary.parquet` 也未落盘到主仓库的带轮次目录（如 `ncei/derived/sb_track_quality_global_r3/`）。
   - **修复方案**：
     1. 将 r3 的 `track_quality.parquet`、`track_bias_summary.parquet` 及 `global-bias`/`global-disposition` manifest 归档到主仓库带 `_r3` 轮次目录（不覆盖 r2 原文件）；
     2. 为 `file_cells_1min_final_r3/product_manifest.json` 补齐 `code_commit`、主仓库权威输入路径与 `input_sha256`（至少固定 `track_quality.parquet`、`track_bias_summary.parquet`、`trackline_source_manifest.parquet`）；
     3. 在 `global_grid_1min_r3/product_manifest.json` 补充 18 个输出分区及 `_diagnostics/rejected_sb_cells.parquet` 的 `output_sha256`，便于下游按 `docs/数据产品规范与下游接入.md §4` 单文件锚定产品校验和。

3. **统一 `vertical_datum_unharmonized` 的跨源语义并修正文档表述**
   - **根因位置**：`ncei/swath/qc_products.py:227` 对所有 swath 格无条件置 `True`（导致 18,809,775 个 `>200 m` 深水 swath 格全部为 `True`），而 `ncei/trackline/global_grid.py:139-142` 对 `jamstec` / `ncei_singlebeam` / `ncei_multibeam` 仅对 `is_shallow`（`≤200 m`）置 `True`；`r3_build.md` 则笼统写成“`≤200 m` 标注 `vertical_datum_unharmonized`”。
   - **修复方案**：明确二选一并写入 `docs/数据产品规范与下游接入.md` 与 `r3_build.md`：
     - 若业务含义为“浅水（≤200 m）潮汐/垂直基准未统一风险”，则应在 `global_grid.py` 中对全部四源统一按 `is_shallow`（或单独保留 `swath_datum_unverified`）赋值；
     - 若有意保留“全部 NCEI swath 格（含深水）恒为 `True`、其余三源仅 `≤200 m` 为 `True`”，则必须在 `r3_build.md`、manifest 和下游规范中醒目标注该差异，防止下游按 `vertical_datum_unharmonized == False` 过滤时误删 1,881 万个深水 swath 格。

---

### B. 可记为已知限制的问题（Known Limitations，不阻塞本次交付）

1. **JAMSTEC × NCEI swath 超 `2√2·TVU` 的 15,114 格及其区外外溢风险（重点航次 `RR2204`）**：
   重叠区内主值 100% 维持 JAMSTEC（无污染），但高差值航次 `RR2204`（重叠区 4,303 格自身超差约 `+1,500` 至 `+2,500 m`，因大部分文件在 swath LOO 中重叠 `<20` 格或不一致占比中位数仅 `6.4%` 未被整文件剔除）在 JAMSTEC 覆盖区外仍有 `56,887` 个 `ncei_swath` 格，其中 **`18,853` 格为 `RR2204` 单航次独有格**（另 `EW9907`、`EW0201`、`EW0202`、`MGLN04MV` 亦有局部超差）。建议在后续 swath QC（如 r3.1）中评估引入外部参考复核或针对 `RR2204` 做专项排查。
2. **目录级 Parquet 读取器兼容性（下游须知）**：
   实测 `pd.read_parquet(".../global_grid_1min_r3")` 与 `pyarrow.dataset.dataset(".../global_grid_1min_r3", format="parquet", partitioning="hive")` 会因根目录存在 `product_manifest.json` 抛出 `ArrowInvalid: Parquet magic bytes not found`（r2 既有结构，符合规范 §2 路径约定）；新增的 `_diagnostics/rejected_sb_cells.parquet` 可被 pyarrow 默认 `ignore_prefixes=['.', '_']` 跳过，但递归通配符 `**/*.parquet` 读取会触发 schema 冲突。下游切换指南应明示读取方式（如 `lat_band_10deg=*/part-*.parquet` 或 `exclude_invalid_files=True`）。
3. **主仓库无轮次中间层 `file_cells_1min/sub6672c__xyz.parquet` 仍保留旧 `lat_bin=10800`**：
   按 `docs/数据产品规范与下游接入.md §3`，无轮次 `file_cells_1min/` 为内部中间层，禁止下游引用；r3 交付层均已采用重建后的合法格 `1min_10799_13800`。建议后续重建中间层时同步更新主仓库该文件。
4. **旧 XYZ 多波束 1,501 格保留旧权重体系**：
   保留格沿用 `0.95`（3 格 `high_confidence`）/ `0.75`（1,498 格 `medium_confidence`），与 JAMSTEC/swath 的 `1.0 / 0.7 / 0.4` 略有差异，规模仅占严格多波束 `0.007%`。
5. **非海洋格（GEBCO 口径差异）**：
   r3 含 `15,761` 格位于 GEBCO 15″ 多数决非海洋区（占 `0.051%`，低于 r2 的 `0.059%`），属近岸格网分辨率与掩膜口径差异；按规范 GEBCO 严禁用于数据剔除。
6. **`global-crossover` 几何表复用与六区控制点更新**：
   r3 复用 r2 纯几何交叉点事件表（仅依赖原始点位与航线清单，不读取 MB 深度，逻辑成立）；六区 `track_bias_summary.parquet`（230 行）与 r2 逐值一致（因 14,544 个冻结训练格全由 JAMSTEC 覆盖且 r3 保持不变），而 6 个 `controls_mb_sb_final_*.parquet` 中有 4 个 tile 因全局处置更新产生合理变化。

---

## 详细核验证据

### 1. 代码核验（`6ff8ec1`、`35c4f0e`、`5a680c7`）

- **单元测试复核**：`/opt/miniforge3/bin/python -I -m pytest -q -p no:cacheprovider _common/tests/test_global_grid_r3.py _common/tests/test_cells.py _common/tests/test_swath_cross_cruise_qc.py` → **18 passed in 1.40s**。
- **导航预排除先后顺序（`6ff8ec1`）**：
  - `ncei/swath/qc.py` 在首轮留一参照之前加载 `r3_navigation_excluded_files.tsv`（91 个 `(cruise, filekey)`）与 `r3_navigation_excluded_cells.parquet`（2,028 个 `(cruise, filekey, cell_id)`），落盘 `navigation_removed_cells.parquet`（20,389 行：`navigation_file` 18,361 + `navigation_file_cell` 2,028）。
  - 独立检查：`unit_actions.parquet` 与 `round1_evidence` 中含被排除文件或文件格的数量均为 **0**。与对照目录 `swath_qc_20261120_file/` 比对，仅 1 个整文件的 TVU 处置集合变化（`A127L1L2 / e4c0e96530641c0d` 由 TVU 剔除转为导航剔除），最终聚合格数 `19,821,341 → 19,808,874`（`−12,467`），与 `r3_build.md` 完全一致。
- **极点分箱修正（`6ff8ec1`）**：
  - `_common/cells.py:21-22`：`lon == 180.0 → 0`，`lon < 180.0 → min(lon_bin, n_lon - 1)`，`lat <= 90.0 → min(lat_bin, n_lat - 1)`。
  - 全库扫描 5,365 个原始单波束 `file_cells_1min`、17 个旧 XYZ 多波束、JAMSTEC 主验证格、2,000 个 swath 航次格：仅 `sub6672c__xyz.parquet` 存在 1 条越界格（`1min_10800_13800`，`depth=4183.0 m`）；重建后在 worktree 中迁入 `1min_10799_13800`（其余 269 行不变），在 `global_grid_1min_r3` 中该格由 swath 主导（`depth_m = 4234.20495 m`，`n_cruises_ncei_swath = 2`），单波束诊断值保留为 `4183.0 m`。
- **swath 两阶段航次等权中位数（`35c4f0e`）**：
  - 随机抽取 20 个 `n_cruises_ncei_swath >= 3` 的 `ncei_swath` 格（seed=`20261128`），直接回溯至原始 `swath_rebuild_20261120/file_cells_1min/<cruise>/*.parquet`，手动扣除 `removed_cells.parquet` 与 `navigation_removed_cells.parquet` 后重算两阶段中位数（航次内文件格等权中位数 → 航次间等权中位数）并与扁平中位数对比：
    - `max_err_vs_qc_cruise = 0.0 m`，`max_err_vs_raw_two_stage = 0.0 m`；
    - 其中 9/20 格两阶段中位数与扁平中位数不同（例：`1min_6244_4534`，4 航次 6 文件格，两阶段 `3039.788825 m` vs 扁平 `3028.533075 m`；`1min_8094_3324`，4 航次 6 文件格，两阶段 `435.531075 m` vs 扁平 `431.915600 m`），r3 全部精确匹配两阶段值。
- **高危缺陷定位（`ncei/trackline/disposition.py:267-275`）**：
  - 第 267 行先判定 `flag_large_unapplied_bias`（`not applied` 且 `|bias| >= 50` 且 `n_crossovers >= 5` 且同号交叉点中位差 `>= 50`），第 275 行才判定 `reject`（`crossover_post_threshold_ratio_median > 1.0`）。
  - `ncei/trackline/global_grid.py:66` 仅过滤 `track_disposition != "reject"`，导致全部 21 条 `flag_large_unapplied_bias` 航线按原始值无标记入格。
  - 下表列出 r3 中由 `reject → flag_large_unapplied_bias` 逃逸的 19 条航线中超限最严重的 10 条（全部 19 条均满足 `crossover_post_threshold_ratio_median_r3 > 1.0`）：

| `track_id` | r2 处置 | r3 `bias_m` (m) | r3 同格数 | 交叉点数 | r3 交叉点超限比值 | r3 交叉点有符号中位差 (m) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `02580` | `reject` | −1,407.73 | 220 | 697 | **34.75×** | −1,593.98 |
| `ew9001` | `reject` | +246.63 | 387 | 792 | **19.78×** | +634.07 |
| `opr425rb` | `reject` | −1,553.00 | 513 | 613 | **13.40×** | −1,127.64 |
| `ra188-16` | `reject` | −2,978.58 | 3,555 | 3,569 | **12.18×** | −2,860.87 |
| `tbd375` | `reject` | −1,083.59 | 413 | 584 | **11.07×** | −942.46 |
| `s478nc` | `reject` | −539.65 | 51 | 282 | **10.29×** | −498.10 |
| `zoe100` | `reject` | −1,711.95 | 465 | 324 | **7.06×** | −1,900.85 |
| `me33` | `reject` | +484.04 | 16 | 27 | **6.58×** | +231.58 |
| `vo8806` | `reject` | −476.68 | 128 | 90 | **6.57×** | −376.73 |
| `l583hw` | `reject` | +514.97 | 1,023 | 369 | **5.24×** | +266.75 |

  这 19 条逃逸航线在 `global_grid_1min_r3` 中作为唯一单波束来源直接决定了 **`15,171` 格**的主水深（全部 21 条 `flag_large_unapplied_bias` 航线合计 **`26,262` 格**）。

- **`vertical_datum_unharmonized` 跨源分布实测**：

| `source_provider` | `is_shallow=False, vdu=False` | `is_shallow=False, vdu=True` | `is_shallow=True, vdu=True` | 合计 |
| --- | ---: | ---: | ---: | ---: |
| `jamstec` | 2,377,596 | 0 | 16,519 | 2,394,115 |
| `ncei_swath` | 0 | **18,809,775** | 448,633 | 19,258,408 |
| `ncei_multibeam` | 1,152 | 0 | 349 | 1,501 |
| `ncei_singlebeam` | 8,485,858 | 0 | 767,289 | 9,253,147 |

---

### 2. 产品全量独立重算对照

| 核验指标 | `r3_build.md` 报告值 | 独立重算值 | 对照结果 |
| --- | ---: | ---: | --- |
| `global_grid_1min_r3` 总行数 / 分区数 | 30,907,171 / 18 | 30,907,171 / 18 | 精确一致 |
| `cell_id` 重复（带内 / 跨带） | 0 / 0 | 0 / 0 | 精确一致 |
| `lon_bin` / `lat_bin` 范围 | `[0,21599]` / `[0,10799]` | `[0,21599]` / `[0,10799]` | 精确一致 |
| 非正 / 非有限主水深；非正 SB 诊断值；越界格 | 0 / 0 / 0 | 0 / 0 / 0 | 精确一致 |
| `multibeam_strict`：`jamstec` / `ncei_swath` / `ncei_multibeam` | 2,394,115 / 19,258,408 / 1,501 | 2,394,115 / 19,258,408 / 1,501 | 精确一致 |
| `singlebeam_final`：`ncei_singlebeam` | 9,253,147 | 9,253,147 | 精确一致 |
| `strict_primary_multibeam_cells` 行数 / swath 重叠 JAMSTEC 格数 | 21,654,024 / 550,466 | 21,654,024 / 550,466 | 精确一致 |
| r2 → r3：共有 / 新增 / 消失 / 深度变化格数 | 15,213,553 / 15,693,618 / 31,676 / 3,854,435 | 15,213,553 / 15,693,618 / 31,676 / 3,854,435 | 精确一致 |
| 共有格层迁移：`SB → MB` / `MB → MB` / `SB → SB` | 3,636,435 / — / — | 3,636,435 / 2,398,774 / 9,178,344 | 精确一致 |
| 共有非零差中位数 / P05 / P95 / `\|Δ\|` P95 (m) | 6.10 / −98.60 / 178.46 / 242.02 | 6.10 / −98.60 / 178.46 / 242.02 | 精确一致 |
| r2 163 非正格去向：保留正 SB / MB 替代 / 消失 | 89 / 14 / 60 | 89 / 14 / 60 | 精确一致 |
| `_diagnostics/rejected_sb_cells.parquet` 行数 / 航线数 / 最小深度 | 569 / 9 / −203.61745 m | 569 / 9 / −203.61745 m | 精确一致 |
| GEBCO 海洋基准格数 / 面积 (km²) | 154,024,325 / 362,054,563 | 154,024,325 / 362,054,563.42 | 精确一致 |
| r2 海洋格数（占比）/ 面积 km²（占比） | 15,236,206 (9.892%) / 41,033,359 (11.333%) | 15,236,206 (9.892%) / 41,033,359.44 (11.333%) | 精确一致 |
| r3 海洋格数（占比）/ 面积 km²（占比） | 30,891,410 (20.056%) / 80,227,660 (22.159%) | 30,891,410 (20.056%) / 80,227,659.88 (22.159%) | 精确一致 |
| r3 严格多波束海洋格数（占比）/ 面积 km²（占比） | 21,647,209 (14.054%) / 55,839,658 (15.423%) | 21,647,209 (14.054%) / 55,839,657.58 (15.423%) | 精确一致 |

此外确认 r2 产物时间均早于 2026-09-02（未被覆盖），r3 产物均生成于 2026-11-27T15:40 UTC。

---

### 3. 四类抽样逐格追溯（固定随机种子 `20261128`）

#### (1) r2 → r3 消失的 31,676 格（全量归因 + 分层抽样 26 格）
- **全量精确归因（0 格未解释）**：全部 31,676 格在 r2 均为 `singlebeam_final`：
  - **31,354 格**：所在单波束航线在 r3 新变为 `reject`（主要贡献航线：`nbp97-8` 3,671 格、`mm9202` 3,086 格、`a2093l17` 2,954 格、`nbp97-1` 2,877 格、`nbp96-4a` 2,715 格）。
  - **321 格**：所在接受航线经偏差改正后深度变为非正值，被 `global_grid.py:66-76` 剔除并记入 `_diagnostics/rejected_sb_cells.parquet`（主要航线：`26869d` 166 格、`rc2801` 56 格、`82110` 49 格、`end_723` 27 格、`27474` 17 格、`sha679l2` 6 格）。
  - **1 格**：北极越界格 `1min_10800_13800`（`sub6672c`，`4,183.0 m`）已合法迁入 `1min_10799_13800`。
- **代表性追溯样本**：
  - `1min_7068_13871`（`a2093l17`，r2 `keep_raw` 36.0 m → r3 估计偏差 `−8,234.0 m` 后交叉点超 3×NMAD 转为 `reject`）；
  - `1min_7797_11022`（`26869d`，r2 `keep_raw` 32.0 m → r3 `correct` 改正后为 `−23.57 m`，进入 `rejected_sb_cells.parquet`）；
  - `1min_8624_2931`（`82110`，r2 已为负值 `−34.70 m` 漏入网格 → r3 为 `−23.50 m` 并成功过滤）；
  - `1min_10800_13800`（越界格消失，`1min_10799_13800` 出现并由 swath 主导）。

#### (2) 164 条三类处置变化的单波束航线（五类变化 216 条，分层抽样 28 条）
- **输入切换验证**：5,533 条航线中 5,059 条与多波束同格数增加（100% 单调不减），同格航线由 1,647 增至 5,093。
- **独立重算精度**：按 `ncei/trackline/global_bias.py:102` 规则（以 `n_unique_triples` 为权重的残差加权中位数、`n>=5 & |bias|>=2×NMAD` 门控）对抽样航线重算：
  - `n_colocated_cells` 匹配率 **100%**（28/28），`applied` 门控匹配率 **100%**，`bias_m` 最大绝对误差 **`0.0 m`**；
  - `file_cells_1min_final_r3/*.parquet` 写入的 `track_disposition` 与改正/回退后深度误差 **`0.0 m`**。
- **代表性样本与缺陷暴露**：
  - 正常转移：`td397`（`keep_raw → correct`，同格 `0 → 193`，偏差 `+114.50 m`，交叉点比值 `0.471 → 0.175`）、`10381`（`reject → correct`，同格 `0 → 113`，偏差 `−2,480.0 m`，交叉点比值 `11.60 → 0.097`）、`gecs0emv`（`correct → reject`，同格 `6 → 560`，交叉点比值 `0.854 → 1.975`）、`nw81al`（`keep_raw → reject`，同格 `0 → 0`，因交叉伙伴航线被改正暴露自身超限，比值 `0.419 → 2.843`）。
  - **缺陷样本**：`di91`（`reject → flag_large_unapplied_bias`，同格 `0 → 994`，偏差 `−882.98 m`，交叉点比值 `4.33 → 4.44` 仍远超拒收线却被释放入网）等 19 条航线（详见第 1 节表）。

#### (3) JAMSTEC × NCEI swath 超 `2√2·TVU` 的 15,114 格（分层抽样 25 格）
- **统计复核**：550,466 同格中 15,114 格（`2.746%`）超 `2√2·hypot(1, 0.023d)`；分水深档计数 `0–200 m: 334`、`200–1000 m: 2,336`、`1000–3000 m: 2,971`、`>3000 m: 9,473`，与 `r3_build.md` 100% 一致。
- **主网格保护核验**：25/25 抽样格在 `global_grid_1min_r3` 中 `source_provider == "jamstec"` 且 `depth_m == jamstec_ship_depth_m`（最大误差 `0.0 m`）；附加列 `ncei_swath_median_depth_m` 与 `swath_qc_20261120_file_r3/cells_1min/*.parquet` 航次中位数重算误差 `0.0 m`。
- **航次归因与机制诊断**：
  - `RR2204` 独占 4,340 格（自身超差 4,303 格），抽样显示系统性偏深 `+1,512` 至 `+2,476 m`（例：`1min_6297_19428` JAMSTEC `3,772.0 m` vs `RR2204` `5,295.8 m`，`6.21×` 限幅；`1min_7192_19286` `4,020.4 m` vs `6,496.5 m`，`9.47×` 限幅；`1min_7226_18865` 同格中 `MV1305` 为 `4,532.7 m` 与 JAMSTEC `4,533.0 m` 高度一致而 `RR2204` 为 `5,804.8 m`）。`unit_actions.parquet` 显示 `RR2204` 共 980 个文件，仅 221 个满足 LOO 重叠 `≥20` 格且 LOO 不一致占比中位数仅 `6.4%`，故仅 8 个文件被 TVU 剔除、153 个标 `review`、819 个 `keep`。
  - 其他前排航次：`EW9907`（713 格自身超差，例 `1min_6603_18918` 差 `−1,135.6 m`）、`EW0201`（566 格，例 `1min_5427_19867` 差 `+1,224.2 m`）、`EW0202`（557 格）、`MGLN04MV`（475 格）。

#### (4) 旧 XYZ 多波束保留的 1,501 格（抽样 25 格，含全部 3 个 `high_confidence` 格）
- **替代与去重核验**：r2 的 4,659 个旧 XYZ 格中，0 格与 JAMSTEC 重叠，3,158 格已被 r3 `ncei_swath` 覆盖替代，剩余 1,501 格（3 格 `high_confidence` 权重 `0.95` + 1,498 格 `medium_confidence` 权重 `0.75`）与 JAMSTEC 及 swath 交集均为 0。
- **来源航次核验**：1,501 格来自 7 个旧 XYZ 文件（`ra304-15`: 681、`ra022-3`: 536、`ra028-09`: 179、`at27a`: 64、`ab1999`: 19、`int_9125`: 19、`nf-10-01-02-crer-rfr`: 6），大写去非字母数字后全部确认不在 `swath_rebuild_20261120/cruises.parquet` 已完成航次台账中。
- **抽样核验**：25/25 格在 `global_grid_1min_r3` 中 `source_provider == "ncei_multibeam"`，深度与 r2 及原始旧 XYZ 聚合精确一致（例：`1min_1647_7287` 由 `int_9125` `1634.0 m` 与 `ra022-3` `1638.055 m` 取中值 `1636.0275 m`）。

---

### 4. Manifest 与可复现性审计

| 产物 Manifest | 轮次标签 | `code_commit` | 输入哈希核验 | 输出哈希 | 路径与独立性问题 |
| --- | --- | --- | --- | --- | --- |
| `global_grid_1min_r3/product_manifest.json` | `_r3` | `35c4f0e`（有效） | **5,366 / 5,366 匹配**（含严格 MB 与 5,365 个 SB 最终文件） | 缺失 | 路径均在主仓库；缺自身 18 个分区输出 SHA-256。 |
| `validation_cells_1min_r3/product_manifest_strict_primary_multibeam_cells.json` | `_r3` | `35c4f0e`（有效） | **5 / 5 匹配** | **匹配**（`0a12a3f7...` 且与 `global_grid` 输入哈希一致） | 无问题。 |
| `singlebeam/file_cells_1min_final_r3/product_manifest.json` | `_r3` | **缺失** | **缺失**（无 `input_sha256`） | **缺失** | **严重**：4 个 `source_paths` 及 3 个 `output_paths`（含 r3 `track_quality.parquet`）全部指向临时 worktree `/mnt/data2/00-Data/ship_r3_build_35c4f0e/...`；主仓库 `track_quality.parquet` 仍是 r2 旧表。 |
| `swath_qc_20261120_file_r3/run_parameters.json` | 无独立字段（目录名 `_r3`） | `6ff8ec1`（有效） | 2 个导航排除输入 + config SHA-256 匹配 | 缺失 `combined_cells_1min.parquet` 哈希 | `config_path` 指向临时 worktree `ship_r3_qc_6ff8ec1`（内容与主仓库一致）；缺 `swath_rebuild_20261120` 输入哈希。 |

---

## 复现命令与独立脚本清单

所有独立复核脚本位于 `/tmp/r3_review_gemini/`，均在 `/mnt/data2/00-Data/ship` 下以隔离解释器 `/opt/miniforge3/bin/python -I`（`workers ≤ 8`）只读运行：

```bash
# 1. 全量产品不变量、严格多波束、导航预排除、单波束最终层与 r2/r3 逐格对比
/opt/miniforge3/bin/python -I /tmp/r3_review_gemini/01_verify_products.py
# 结果保存在 /tmp/r3_review_gemini/01_results.json

# 2. Manifest 5,366+5 项 SHA-256 全量重算、worktree 路径审计与极点越界全库扫描
/opt/miniforge3/bin/python -I /tmp/r3_review_gemini/02_verify_manifests.py
/opt/miniforge3/bin/python -I /tmp/r3_review_gemini/04_verify_manifests.py
# 结果保存在 /tmp/r3_review_gemini/02_results.json 与 04_results.json

# 3. 四类抽样逐格追溯（seed=20261128）与 20 格 swath 两阶段聚合原始文件回溯
/opt/miniforge3/bin/python -I /tmp/r3_review_gemini/03_trace_fast.py
# 结果保存在 /tmp/r3_review_gemini/03_fast_results.json

# 4. GEBCO 海洋覆盖率独立重算、对照 swath QC 比对、flag_large_unapplied_bias 风险量化与目录级读取兼容性测试
/opt/miniforge3/bin/python -I /tmp/r3_review_gemini/04_extra_checks.py
# 结果保存在 /tmp/r3_review_gemini/04_stdout.log

# 5. 相关单元测试复核（无缓存只读运行）
/opt/miniforge3/bin/python -I -m pytest -q -p no:cacheprovider \
  _common/tests/test_global_grid_r3.py \
  _common/tests/test_cells.py \
  _common/tests/test_swath_cross_cruise_qc.py
```
