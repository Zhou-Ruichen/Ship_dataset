# T1 任务书：r4 生产链代码集成（单波束 B 比例筛选 + 多档案/可分离 MGDS 层 + `--round _r4`）

派发：codex `cpr/gpt-6.2-sol`，thinking high，mode full-access。2026-12-05 起草。

你处于绝对安全的本机环境，不考虑 99% 情况下不会出现的边缘 bug；输出遵守格赖斯准则，简体中文，先结论。不要再派子代理。
主机 Precision-7920-Tower。**你的唯一代码工作目录是隔离工作树 `/mnt/data2/00-Data/ship_r4_trackline_dev`（分支 `r4-trackline-integration`，基于 `46f5048`），不要修改 `/mnt/data2/00-Data/ship` 主工作树或 D4 的 `/mnt/data2/00-Data/ship_r3_6tb_d77a443`。**

## 背景与已定规则
1. **单波束默认采用 B 比例筛选**（`.trellis/tasks/12-05-sb-segment-qc/result.md`，代码 `7c37d44`）：
   - r4 默认采用 B（按 1° 空间块拟合 `SB = k × MB`，对显著偏离 1 且匹配常见声速/单位换算比并满足改进门槛的航线施加 `1/k` 比例改正，无法匹配且 A 粗差率 ≥50% 时整航线拒收）。
   - S1 的实现目前只在评估脚本 `ncei/trackline/sb_segment_qc.py` 中，尚未合入生产链（`global_bias.py` / `global_disposition.py` / `track_bias.py` / `disposition.py`）。
   - C（段级剔除）不进默认生产链，保留 `sb-segment-qc` 作复核证据。
   - **关键兼容要求**：生产模块不得在 `/opt/miniforge3/bin/python` 中因缺 `polars` 而导入失败（`_common/tests/test_sb_segment_qc.py` 若依赖 `polars`，测试中可用 `pytest.importorskip("polars")` 并在 `torch29` 环境跑通全部测试）。
2. **多档案严格多波束与可分离 MGDS / CC BY-NC-SA 来源层**（`11-27-global-coverage-r3/prd.md` 2026-12-05）：
   - 用户定：CC BY-NC-SA 用于非商业学术研究，记录署名，**MGDS 格在网格中作为可分离来源层，发布时是否纳入另行决定**。
   - A1 已完成 `ncei/swath/` 的多档案输入、`survey-groups` 跨档案去重与按调查组计票的 `qc`（`e5a7446`, `c1d19a2`, `e263ed5`, `46f5048`），但：
     - `ncei/swath/qc_products.py` / `qc.py` 的 `combined_cells_1min.parquet` 尚未携带档案来源/许可元数据或非 MGDS 备选深度；
     - `ncei/trackline/validation_swath.py` 仍硬编码 `source_provider="ncei_swath"`、`_r3`；
     - `ncei/trackline/global_bias.py`、`global_disposition.py`、`global_grid.py`、`global_grid_audit.py` 仅支持 `_r2`/`_r3`，不支持 `_r4`。

## 目标与交付物
在 `/mnt/data2/00-Data/ship_r4_trackline_dev`（分支 `r4-trackline-integration`）完成以下模块化实现与验证（注意可读性强、模块化、规则表驱动，不要形成补丁乐园）：

1. **单波束生产链集成 B 比例筛选（`--round _r4`）**：
   - 将 B 比例筛选抽成清晰、纯 pandas/numpy/pyarrow 的独立模块（如 `ncei/trackline/scale_screening.py`），规则参数以数据表/常量结构清晰表达（与 S1 `sb_segment_qc.py` 的参数完全一致，便于阅读与审计）。
   - 在 `global_bias.py`、`global_disposition.py` 中加入 `--round _r4` 支持：
     - `--round _r2` 和 `--round _r3` 行为 **100% 保持不变**（零回归）。
     - `--round _r4` 启用 B 比例筛选（按 S1 B 的精确口径执行比例拟合、比例改正与无法匹配的粗差航线拒收，并记录每条航线的 `scale_factor`、`scale_action`、`scale_reason` 到 `track_bias_summary.parquet` / `track_quality.parquet` 与 adjusted/final 单波束格）。
   - **确定性复算核对（不覆盖 r3！）**：在 `/mnt/data3/ship_work/r4_trackline_integration_verify/` 用冻结的 r3 严格 MB 与 r3 原始单波束输入试跑生产版 B 逻辑，逐航线对照 `/mnt/data3/ship_work/sb_segment_qc_20261205/comparison/scale_actions.csv`（S1 全量拟合 `fold=5`：44 条比例改正、`erdc07wt` 拒收），确认 100% 一致（如有任何差异说明精确原因）。

2. **多档案严格 MB 与可分离 MGDS / CC BY-NC-SA 来源层（`ncei/swath/qc*` + `validation_swath.py` + `global_grid.py` + `global_grid_audit.py`）**：
   - 设计原则：**无损可分离**——发布时若决定剔除 MGDS 或仅剔除 CC BY-NC-SA，必须能无损回退到同一格的非 MGDS 严格 MB（JAMSTEC / NCEI / PANGAEA）或单波束深度，而不会丢失原本该格应有的覆盖！
   - 具体实现（保持简洁、可读、模块化）：
     - 在 `ncei/swath/qc_products.py` / `qc.py` 中：从 `files.parquet` 读取 `archive` 与 `license`（历史 NCEI 缺列时默认 `archive="ncei"`, `license="public_domain"`），在 `combined_cells_1min.parquet` 中保留来源归属列（如 `source_archives`, `has_mgds`, `has_cc_by_nc_sa`）；并支持写出无 MGDS / 仅开放许可的严格合并格视图（或清晰的可分离层产物），确保不含破坏性覆盖。
     - 更新 `validation_swath.py` 支持 `--round _r4`（支持多档案 `source_provider` / `source_archives` / `has_mgds` / `has_cc_by_nc_sa`，保留 JAMSTEC > 多档案 swath > legacy XYZ 优先级，支持可选 `--exclude-archives` / `--exclude-licenses` 或输出可分离非 MGDS / MGDS 层，`_r3` 完全不变）。
     - 更新 `global_grid.py` 与 `global_grid_audit.py` 支持 `--round _r4`（保留 `_r3` 全部列并增加档案/可分离层字段，输出完整 `product_manifest.json` 含 SHA-256 与提交号；支持 r3 vs r4 审计对比）。
     - 在 `ncei/trackline/README.md` 简明记录 r4 新增选项、schema 变化与可分离 MGDS 层用法。

3. **测试与提交**：
   - 在 `_common/tests/` 补充单元测试覆盖：B 比例筛选规则、`--round _r4` 路径与向后兼容、多档案与可分离 MGDS/CC BY-NC-SA 层过滤与合并、audit 对比。
   - 在 `/opt/miniforge3/bin/pytest _common/tests` 与 `/opt/miniforge3/envs/torch29/bin/pytest _common/tests` 两个环境下均通过（处理 `test_sb_segment_qc.py` 在无 polars 环境下的 `importorskip`）。
   - 在 `r4-trackline-integration` 分支干净 commit（不合并进 main，不 push）。
   - 写简明结果报告至 `/mnt/data2/00-Data/ship_r4_trackline_dev/.trellis/tasks/12-05-r4-trackline-integration/result.md`（先结论、列出修改文件、schema 变化、S1 B 复算核对结果、测试输出）。

## 严格限制
- CPU：跑验证/测试时限 `taskset -c 44-47,60-63` 或轻量单核，不占用 D4 的 `0-11,16-27,32-43,48-59`；不用 `/dev/shm`。
- 磁盘：临时验证产物只写 `/mnt/data3/ship_work/r4_trackline_integration_verify/`；不写 data5、不写 data1、不改任何 r2/r3 生产目录。
- Git：只在 `/mnt/data2/00-Data/ship_r4_trackline_dev` 的 `r4-trackline-integration` 分支提交；不碰 `/mnt/data2/00-Data/ship` 主工作树、不 merge main、不 push、不启动全球格重建。
