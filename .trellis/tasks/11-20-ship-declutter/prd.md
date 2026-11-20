# Ship 仓库减负：共用格网/质控核心与清理

用户 2026-11-20：“该清理清理，该重构重构，现在该减负了，要增强可读性，模块化。”

## 现状（主代理 2026-11-20 量得）

- 代码：`ncei/trackline` 31 文件约 18,200 行，7 个模块超过 1,000 行（`quality_overlap.py` 1,839、`file_cells.py` 1,407、`quality_policy.py` 1,309、`supplementary_qc.py` 1,300、`entry_manifest.py` 1,164、`crossover.py` 1,101）；`jamstec/multibeam` 约 8,900 行；`ncei/swath` 约 1,560 行；`_common` 约 500 行。JAMSTEC 与 trackline 各有一套 file-cells / merge-cells / overlap / validation-cells；多波束标准质控（`11-20-swath-standard-qc` 第 8–11 项）若再写一套即第三份。
- 遗留：`ncei/code/` 4 个旧下载相关脚本（零估计池下载 11-14 已结束）；台账备份 857 个 102 GB；旧工作树 `ship_swath_rebuild_f1f82a4`；15 个失效 worktree 登记；README 多波束一行状态过时。
- 存储：data2 用 92%；`ncei/derived/mb_round2/` 1.8 TB（旧链 staging/L1）。

## 方向（主代理定）

1. 共用核心放 `_common/`：格编号、航线/文件格聚合、跨文件合并、重叠残差、稳健统计、文件处置框架、格分层、manifest 写出。trackline、JAMSTEC、swath 都改为调用它；差异保留为参数。每条链在小输入上与现行产品逐值对照，差异为零才算完成（沿用 11-12 规则）。多波束质控第二段直接建在该核心上。
2. 超大模块按计算 / 读写 / 报告拆开；只为已完成审计存在的分支和死代码删除，记入 `docs/code_archive.md`。
3. `ncei/code/` 归档；台账备份按用户先前同意只留最新一个与 `bak-20261029-063250`、`bak-20261030-211121`。
4. 派生产物与文档按盘点分类处理；冻结交付和已报告数字的证据不删；可释放空间大的删除项逐项报用户确认。
5. 不改 `ncei/swath/`、`_common/mbsystem.py`，直到 `11-20-swath-standard-qc` 的 P 完成阶段 1 并提交；共用核心替换 swath 聚合排在其后。

## 状态

- 2026-11-20：派 R0 = paseo agent fec26217（pi glm-5.3）代码重复与拆分盘点 → `research/refactor_inventory.md`；C0 = paseo agent 381d5e4c（pi glm-5.3）派生产物、文档、任务盘点 → `research/cleanup_inventory.md`。均只读。
- 2026-11-20：主代理执行台账备份删除（854 个，清单 `/tmp/claude-1001/-mnt-data2-00-Data-ship/62cb49ef-24ee-4f16-adf1-6405a78a1032/scratchpad/bak_delete.txt`）、旧工作树移除与 `git worktree prune` 时被权限分类器拦截，待用户执行或放行。
- 2026-11-20 10:44：R0、C0 因 GLM-5.3 额度冷却（至 10:43）中断，冷却结束后在原会话续跑，要求逐节写入报告。若再次因额度失败，改派 pi k3.1-pro。
- 2026-11-20 C0 完成（`research/cleanup_inventory.md`）。主代理核对下游引用：14-seamounts 7 个脚本只读 `mb_round2/_runs/`；11-swot `cross_region_bathymetry.py` 只读 `mb_round2/*/file_cells_1min/`。94 航次 `points_raw`+`points_checked` 合计 1.2 TB 无下游读取，已被 `ncei.swath points` 取代，建议删除（待用户确认）；`_staging` 558 GB 暂留（HNRO14RR 敏感性表等历史连接依赖）；JAMSTEC `points_raw/points_qc` 169 GB 是现行链 L1，保留。归档任务 09-03-global-grid-r2、10-25-ship-processing-repair、10-21-repo-reorganization（task.py 自动生成本地提交 6ae61c5、28093ea、841843e，未推送）。11-12-swath-streaming-rebuild 留到子任务 11-20-swath-standard-qc 完成；10-21-mb-round2-quality-revision 留着，因欠 14-seamounts 的 RR0913 通知，改在标准质控新一轮 L2 完成后发。
- 2026-11-20 R0 完成（`research/refactor_inventory.md`）：格编号两线逐值相同；JAMSTEC 04b/06c 合并核逐行重复；MAD 7 处、两族（有/无 1.4826）；处置与分层各一套；超大模块主因是报告文本；死代码 3 函数 + 8 份 markdown_table 副本 + AUV Sentry 报告节；trackline 无单元测试，等价靠产品对照。主代理采纳其步 1–7。
- 2026-11-20 派 R1 = paseo agent 0aaa55f9（codex gpt-6.2-sol，full-access）：步 1–7，在独立 worktree `/mnt/data2/00-Data/ship_declutter`、分支 `declutter-20261120` 实施（P 运行中，主工作树 trackline 不能变），产品对照写 `ncei/derived/declutter_check_20261120/`，逐步提交不合并，报告 `research/refactor_result.md`，归档条目 `research/archive_entries_R1.md`。派 D2 = paseo agent 8620a7d6（pi k3.1-pro）：零估计池下载记录、`ncei/code/` 归档与说明更新，条目 `research/archive_entries_D2.md`，一个提交。步 8–9（swath 切到核心、多波束质控阶段 2）待 P 提交后。
- 2026-11-20 R1：worktree `ship_declutter`（841843e）已建。盘点有误：`stratified_sample` 被 `ncei/trackline/quality_policy.py:838` 的 `build_rule_evidence` 调用，保留；JAMSTEC `overlap.estimate_only` 是 `quality --estimate-only` 的公开功能，保留。
- 2026-11-20 D2 完成，提交 e76d075：`ncei/code/` 6 个文件删除，README/AGENTS/`ncei/download/README.md` 更新；零估计池记录 `ncei/derived/mb_round2/_runs/zeropool_download_record.md`（186 航次、366,371 文件、1,833.0 GB；剩 CC_BlockA00 一个 href 含 `&amp;` 的文件，现行 `ncei/download/inventory.py:48` 已 html.unescape，可用 `ncei.download run` 补下；data1 余 2.897 TiB）。主代理把条目并入 `docs/code_archive.md` 并提交。
- 2026-11-20 R1 进度：步 2–4 共享核心在 worktree 完成。trackline 文件格 1,437/308/2,295,535 与三分支合并格 124,550/5,960/9,019,383 逐值一致；JAMSTEC 06a 留一对照 22,378 行一致，05–06d 15 张发布样表精确匹配。多波束质控用接口 `_common/overlap_residuals.py: leave_one_group_out_residuals(file_cells, value_col, group_col, *, reference=None, cell_col='cell_id', min_other_groups=0)`，返回 reference_median、residual、n_other_rows、n_other_groups；≥2 其他航次用 min_other_groups=2。正在做步 5–7。
- 2026-11-20 R1 完成，分支 `declutter-20261120`（e6b2115）已由主代理合并为 d69564a。对照 841843e：trackline 19 命令 468 文件、JAMSTEC 9 命令 85 文件无差异；合并后 104 项测试通过；swath NT05-06 新增步骤全关时 86 格 × 23 列与 20261112 相同。代码行数：trackline 18,184→18,220，JAMSTEC 8,894→8,554，`_common` 493→920；最大模块由 1,839 行降到 699 行。归档条目并入 `docs/code_archive.md`，`_common/README.md` 补六个核心模块与测试。剩余：worktree `/mnt/data2/00-Data/ship_declutter` 与分支待删；`ncei/swath/aggregation.py` 已经经 `ncei.trackline.file_cells` 间接使用核心（步 8 实际无需改动，可在多波束质控时直接导入 `_common.cells`）；文档改写（根 README 多波束一行、`docs/多波束船测数据处理流程.md` 降为历史报告）。
- 2026-11-20 用户授权后主代理执行：移除 worktree `ship_declutter`（先删其中 8,337 个指向主仓库的符号链接）与 `ship_swath_rebuild_f1f82a4`，删分支 `declutter-20261120`，`git worktree prune` 清 15 个失效登记；台账备份删 854 个，保留 bak-20261114-112645、bak-20261029-063250、bak-20261030-211121，`ncei/manifests` 102 GB → 680 MB；删 `ncei/derived/mb_round2/*/points_raw` 与 `*/points_checked`（94 航次 188 目录，约 1.2 TB；删除前复核无下游读取），`_runs`（18 GB，14-seamounts 交付）、`_staging`、56 个 `file_cells_1min`（11-swot 读取）保留。data2 可用 1.2 TB → 2.4 TB（用 92% → 83%）。点表可用 `python -m ncei.swath points` 重提。`+readfix` MB-System 环境构建在后台运行。
