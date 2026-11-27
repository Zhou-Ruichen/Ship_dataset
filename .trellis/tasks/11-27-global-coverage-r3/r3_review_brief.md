你是子代理，不得再派生子代理。你做独立复核，只读。另有一位复核者用不同模型做同一件事，你们彼此看不到对方的结论。

## 背景

仓库 `/mnt/data2/00-Data/ship`。先读 `AGENTS.md`、`README.md`、`docs/数据产品规范与下游接入.md`。Python 用 `/opt/miniforge3/bin/python`。

产品 `ncei/derived/global_grid_1min_r3/` 是全球 1′ 船测实测格的新一轮，按 `lat_band_10deg` 分区，共 18 个 parquet 分区，另有 `product_manifest.json` 和 `_diagnostics/`。它要取代 `ncei/derived/global_grid_1min_r2/`，交付后下游会切换输入。

构建者的报告与记录：
- `.trellis/tasks/11-27-global-coverage-r3/r3_build.md`
- 全量统计 `ncei/derived/coverage_20261127/r3_audit.json`
- 任务记录 `.trellis/tasks/11-27-global-coverage-r3/prd.md` 状态节
- 代码提交 `6ff8ec1`、`35c4f0e`、`5a680c7`，用 `git show` 查看

上游质控：
- 报告 `.trellis/tasks/11-20-swath-standard-qc/file_qc_20261127.md`
- 规格 `.trellis/tasks/11-20-swath-standard-qc/prd.md`
- 导航排除表在 `ncei/derived/swath_qc_20261120_file/diagnostics/`
- 导航排除后的质控输出 `ncei/derived/swath_qc_20261120_file_r3/`

r2 的已知问题见 `ncei/derived/mbbdb_value_ranking/coverage_audit_20261127.md` A 节。

## 已定规格

这些是用户和主代理已经定下的，不重新讨论；你要查的是实现是否符合它们：

1. **多波束质控：** 文件单元 TVU 参照限幅规则。倍率 2，整文件不一致占比 ≥ 50% 时排除，至少 20 个重叠格。
2. **导航排除：** 91 个文件整文件排除，2,028 行文件格逐格排除。两者都在质控前移除。
3. **JAMSTEC 与 NCEI swath 同格：** JAMSTEC 主验证格优先，保留其代表深度、层级和权重，不平均两源。swath 的值作附加字段保留。
4. **swath 独有格：** 按航次等权取中位数，沿用 JAMSTEC 07 的 A/B/C 分层与权重。
5. **单波束：** 以新的多波束层为参照，重算航线偏差与处置。
6. **合并：** 多波束优先，接受的单波束补其余格。
7. **r2 已知问题的修正：** 修正极点分箱越界；最终层重新检查正深度，不合格格另表保存。

## 要回答的问题

就每一项给出判断：符合、有问题、或无法判断，并附证据（文件:行号、可复现的计算与数字）。

1. **代码：** 三个提交是否正确实现上述规格？重点看同格优先级、分箱修正对其他产品的影响、单波束处置重算的输入是否确实换成了新多波束层，以及导航排除是否在质控前生效。
2. **产品：** 自行重算以下各项，与构建者报告对照：
   - 行数、`cell_id` 是否唯一、分箱范围、非正或非有限深度格数
   - 按 `source_layer` / `source_provider` 的格数
   - 与 r2 逐格比较的新增、消失、深度变化
3. **抽样逐格追溯：** 每类至少 20 格，追到上游输入，判断结果是否符合规格。
   - r2 → r3 消失的 31,676 格
   - 164 条处置发生变化的单波束航线
   - JAMSTEC 同格中超出 2√2·TVU 的 15,114 格
   - 旧 XYZ 多波束保留的 1,501 格
4. **manifest：** 能否据它固定并复现输入，包括输入 SHA-256、代码提交和轮次标签。
5. **交付前必须修的问题，与可以记为已知限制的问题，分开列出。**

## 约束

- 只读。不修改仓库代码、产品、台账，也不提交 git。
- 唯一允许写入的是你自己的报告文件（路径见下）。临时脚本放 `/tmp/r3_review_<你的标识>/`。
- 读取产品用 `python -I`，从 `/tmp` 下运行。
- 不停止任何运行中的进程。后台正在跑 `ship-pilot-*` 服务，不要动它们。
- 计算控制在单机合理负载内：workers ≤ 8，内存峰值 < 100 GB。

## 交付

报告用中文，先给结论：可交付、修正后可交付、或不可交付，以及判定依据。然后是逐项判断表，最后是证据与复现命令。完成后简短回报报告路径和结论。
