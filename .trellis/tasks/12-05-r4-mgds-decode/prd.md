# T3 任务书：MGDS 已下载完成调查的增量解码、跨档案归组与异常提前排查

派发：codex `cpr/gpt-6.2-sol`，thinking high，mode full-access。2026-12-05 起草。

你处于绝对安全的本机环境，不考虑 99% 情况下不会出现的边缘 bug；输出遵守格赖斯准则，简体中文，先结论。不要再派子代理。
主机 Precision-7920-Tower，仓库只读运行 `/mnt/data2/00-Data/ship`（当前 `main` 在 `e263ed5`，已含 A1 的多档案输入、survey-groups 与横向声束诊断）。

## 背景
- `ship-mgds-20261205.service`（由 D4 看护，你**严禁**重启、停止或修改其目录 `/mnt/data3/ship_raw/mgds_20261205/`）正在下载 168 个 MGDS 调查（1.15 TB）。目前已有约 **130 个完整调查（约 180 GB、26,000+ 文件）**已全部下载并通过大小/SHA-256 核验，其余约 38 个大包调查正在按 256 MiB 小包续下。
- 为了缩短 r4 关键路径并提前暴露 MGDS 原始文件中的解码异常（坏文件、0 ping `.all` 需转 MB56、声束/导航一致性失败等），现在对**已经 100% 下载完整的 MGDS 调查快照**启动可续跑（`--resume`）解码，产出的目录后续可直接给 r4 增量补齐剩余调查。

## 工作内容
全部计算、快照、scratch 与解码输出写在 `/mnt/data3/ship_work/r4_mgds_swath/`（不写 data5/data1，**不用 `/dev/shm`**，**严禁写入 `/mnt/data3/ship_raw/mgds_20261205/`**）。

1. **制作只读下载快照与完整调查筛选**：
   - 先将 `/mnt/data3/ship_raw/mgds_20261205/mgds_plan.json` 与 `mgds_download_log.jsonl` 复制一份只读快照到 `/mnt/data3/ship_work/r4_mgds_swath/snapshots/`（记录 UTC 时刻）。
   - 参考 A1 在 `/mnt/data3/ship_work/swath_multi_archive_20261205/` 的做法（先读 `.trellis/tasks/12-05-swath-multi-archive-inputs/result.md` 及对应脚本），从快照中筛选出 **100% 计划文件均为 `status == "ok"` 且磁盘文件存在、大小匹配** 的完整 MGDS 调查清单，生成冻结的快照台账 `mgds_complete_ledger.jsonl`（只包含完整调查，避免碰到正在下载中的不完整调查或 `.part` 文件）。

2. **增量可续跑解码（`e263ed5` `ncei.swath run`）**：
   - 使用 `taskset -c 44-47,60-63`（严格限定这 8 个逻辑核，与 D4 的 48 核及 T2 的 8 核完全隔离！）、`--workers 6`、`--resume`、scratch 放 `/mnt/data3/ship_work/r4_mgds_swath/_scratch`，运行 `python -m ncei.swath run` 解码所有完整 MGDS 调查到 `/mnt/data3/ship_work/r4_mgds_swath/swath/`。
   - **重要**：解码使用 `e263ed5` 生产代码，因此自动包含多档案元数据（`archive="mgds"`, `license`, `ship`, `sonar`, `sha256`）与横向声束诊断列；解码过程中若遇到失败航次/文件，**完整保留原始 checkpoint 与错误信息**，做只读诊断（区分：少数文件一致性失败、0 ping `.all` 实为 MB56、gzip 损坏、mblist 崩溃等），输出候选表 `mgds_candidate_file_dispositions.tsv` 与 `mgds_candidate_format_overrides.tsv`（供主代理审核后合入 `ncei/swath/config/r4_*.tsv`），不自行修改生产代码或原始下载文件。
   - **时间控制**：若全量完整调查解码预计超过 1.5 小时，请按 `mgds_greedy.tsv` 排名从高到低分批或通过后台脚本执行并在所有完整调查完成（或遇到需上报异常）后收尾；如使用 systemd user service 或后台运行，退出前必须确认任务终态或汇报准确进度。优先在合理时间内跑完所有已完整调查（~180 GB 在 6 worker 下预计约 30–60 分钟）。

3. **跨档案 `survey-groups` 归组与覆盖核算**：
   - 使用 `python -m ncei.swath survey-groups` 对：
     - 冻结 r3 NCEI（`/mnt/data2/00-Data/ship/ncei/derived/swath_rebuild_20261120`）
     - 已完成的 NCEI batch1 + 3TB（只读 `cruises.parquet` / `files.parquet`，从 `/mnt/data5/00-Data/ship/ncei/derived/swath_r3_batch1_20261129` 与 `swath_r3_6tb_20261204_3tb` 读取，不写入 data5）
     - 本次解码完成的 MGDS 调查（`/mnt/data3/ship_work/r4_mgds_swath/swath`）
     执行跨档案归组（配合 `mgds_surveys.tsv` 船名与处理版元数据），输出 `survey_groups_mgds_snapshot.parquet`。
   - 核算（基于正式 r3 全球格 `/mnt/data2/00-Data/ship/ncei/derived/global_grid_1min_r3` 与 GEBCO_2024 8/16 海洋掩膜，分母 154,024,325 格）：
     - 已解码 MGDS 调查的总 1′ 海洋格数、相对正式 r3 的净增海洋格数（与百分点）、去重（扣除与 NCEI 同组被替代版本）后的净增格数；
     - 按许可分拆：**CC BY 4.0** 与 **CC BY-NC-SA 3.0** 各自贡献的净增格数与独占格数（为后续“可分离来源层”提供精确基线）。

4. **输出报告**：
   - 报告写至 `/mnt/data2/00-Data/ship/.trellis/tasks/12-05-r4-mgds-decode/result.md`（仅写该任务目录，不改仓库其他文件）。

## 严格限制
- **CPU 隔离**：所有解码与计算进程必须 `taskset -c 44-47,60-63`（8 核，`--workers 6`，绝不占用 D4 的 `0-11,16-27,32-43,48-59` 或 T2 的 `12-15,28-31`）。
- **内存与临时盘**：**严禁使用 `/dev/shm`**；scratch 放 `/mnt/data3/ship_work/r4_mgds_swath/_scratch`，用完清理临时 scratch。
- **严禁触碰**：不修改 `/mnt/data2/00-Data/ship` 下任何代码、不修改 `/mnt/data3/ship_raw/mgds_20261205/`、不写 data5/data1、不停/重启 D4 的任何服务、不 commit、不 push。
