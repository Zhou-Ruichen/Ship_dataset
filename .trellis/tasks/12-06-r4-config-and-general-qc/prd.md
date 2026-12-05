# R1: r4 声明式配置收口、通用质控泛化与仓库模块化审计

## 目标
在独立 git worktree `/mnt/data2/00-Data/ship_r4_config_qc_dev`（分支 `r4-config-and-general-qc`，起点 `9b13e13`）上，将 D4 与 T2 产出的全部 r4 处置证据以**纯粹声明式配置 + 通用算法**的方式落入生产代码库，同时审计并清理任何可能滑向“补丁宇宙”的特殊分支，保证仓库高模块化、可读性强、双环境单测全绿。

## 必须遵守的原则（用户硬性要求）
1. **反“补丁宇宙”**：严禁在 Python 代码里硬编码航次名（如 `EW0301`、`MV0909`、`NBP1408`、`CE05_04` 等）或文件名特判。所有文件/格式/声束/ping 级处置一律走 `ncei/swath/config/` 下的声明式数据表或标准 MB-System `.esf`/`.par` 目录，所有物理质控一律走通用几何/统计规则。
2. **对齐国际标准**：声束编辑沿用标准 MB-System `.esf`/`.par` 机制，导航跳变沿用通用时空速度/连续性筛查，跨档案 TVU 沿用多源交叉校验。
3. **绝对隔离**：只修改 `/mnt/data2/00-Data/ship_r4_config_qc_dev`；不改动 `/mnt/data2/00-Data/ship` 主仓，不改动冻结 r2/r3 产物，不改动 `/mnt/data1` / `/mnt/data3/ship_raw` / `/mnt/data5` 原始产物，不执行 `git push`。
4. **CPU 与临时目录**：一切较重命令绑定 `taskset -c 0-15`，临时文件写 `/mnt/data3/ship_work/r4_config_qc_verify/_scratch`，不占 `/dev/shm`。

## 具体任务

### 任务 1：统一 r4 声明式配置表（`ncei/swath/config/`）
1. 核对并补齐 `ncei/swath/config/r4_file_dispositions.tsv` 与 `r4_format_overrides.tsv`：
   - 核实 D4 报告（`/mnt/data2/00-Data/ship/.trellis/tasks/11-27-global-coverage-r3/ncei_6tb_processing.md`）中 `RC04` 与 `CE05_04` 合计 13 个隔离键是否已全部准确登记进 `r4_file_dispositions.tsv`（若缺 `CE05_04` 键则按统一表头补齐），并核实 `NBP1208` 122 件已完整登记在 `r4_format_overrides.tsv`。
   - 将 T2 建议的 2 件整文件排除（`/mnt/data3/ship_work/mb183_cross_track_r4/proposed_file_exclusions.tsv`：`EW0307` `5b0b705376ed904d`、`EW0302` `fe8f00d1f4561770`）按现有 schema 补齐准确 `file_ordinal`、`relpath`、`raw_bytes`、语义化 `disposition`（如 `excluded_cross_track_artifact` 或兼容现有约定）并登记。
2. 为 r4 的 **MB-System `.esf`/`.par` 声束编辑（T2 的 8 个文件）** 与 **r4 ping 排除表（冻结 19 + T2 `EW0301` 7 = 26 ping）** 建立清晰、可读、可复现的声明式入口：
   - 检查现有 `decode.py` / `exclusions.py` / `file_rules.py` / `cli.py` 是如何加载外部 `.esf` 与 `excluded_pings` 的；
   - 将 T2 验证通过的 8 组 `.esf`/`.par`（源自 `/mnt/data3/ship_work/mb183_cross_track_r4/proposed_beam_edits.tsv`）及其清单索引、以及 `r4_excluded_pings.tsv`（或标准表）规范收入 `ncei/swath/config/`（确认体积小且可读，避免把大二进制塞进 git；若 `.esf` 为二进制且体积过大，说明尺寸并评估最优存放/索引方案，小则直接纳入受控 config 目录并用清单校验 SHA-256）。
   - 确保 `ncei.swath run` 能通过简洁、无侵入的统一配置参数加载这些声明式编辑，不破坏任何既有 r3 重放接口。

### 任务 2：通用导航跳变质控泛化（解决 D4 暴露的 9 件漏网文件）
1. 读取 D4 证据：`/mnt/data5/00-Data/ship/ncei/_work/r3_ncei_6tb_processing/navigation_retained_span_followup.tsv`（7 件 MB41 + 2 件 MB58：`NBP1408`、`SKQ201505S`，均在 1–24 h 内出现 17°–55° 纬度跳变，留下 1–3 个飞点格）。
2. 审查现有导航质控代码（`ncei/swath/quality.py` / `qc.py` / `qc_evidence.py` 等），查明为何这 9 件未被现有规则捕获。
3. 以**通用、格式无关的物理/时空连续性原则**（例如不限 MB15/41/94 的跨纬度/超速离群点簇检测，或小孤立点簇相对主轨迹的时间-空间不可达剔除）泛化该规则，使它**不靠航次名特判**即可准确剔除上述 9 文件中的离群飞点（或对应文件格）。
4. **必做回归验证**：在 D4 的 9 件文件及冻结 r3 航次样本上验证——既能清除 17°–55° 物理不可达飞点，又不对正常高纬/长时航线产生误杀（给出精确受影响文件与格数明细）。

### 任务 3：多档案联合 TVU 架构检查（支持 JAMSTEC 参与交叉校验）
1. 检查 `ncei/swath/qc.py` 与 `qc_products.py` 当前是否已能无缝将 JAMSTEC（以及 MGDS、PANGAEA）作为联合 TVU 的参照档案共同参与文件级交叉校验（这是无需硬编码 `MV0909` 补丁、自动捕获 2× 多次回波误底的关键）。
2. 若已有清晰接口则验证并补充清晰文档/单测；若存在耦合障碍（例如硬编码只读 NCEI），以最小、最干净的模块化改造解除耦合（保持默认向后兼容 r3）。

### 任务 4：模块化与可读性审计 + 测试与提交
1. 检查本轮触及的 `ncei/swath/` 与 `ncei/trackline/` 模块，确保函数职责单一、配置与逻辑分离、文档（`ncei/swath/README.md`）同步更新，无“补丁宇宙”残留。
2. 在 Miniforge 与 `torch29` 双环境运行完整 `pytest _common/tests/` 并全绿（有理由的跳过需说明）。
3. 在 worktree `/mnt/data2/00-Data/ship_r4_config_qc_dev`（分支 `r4-config-and-general-qc`）形成干净的 git 提交（不 push），并将完整验证与架构审计报告写入 worktree 内的 `.trellis/tasks/12-06-r4-config-and-general-qc/result.md`。
