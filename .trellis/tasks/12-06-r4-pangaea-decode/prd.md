# R3: PANGAEA 已完整下载数据集增量解码与跨档案覆盖评估

## 目标
对 `/mnt/data3/ship_raw/pangaea` 中**截至快照时刻已完整下载完毕**的 PANGAEA 数据集（仅处理完整数据集，绝不触碰仍在下载中的数据集），直接复用主仓标准 `ncei.swath run --archive pangaea` 生产管线完成增量解码、SHA-256 核验、许可核查、跨档案（NCEI + MGDS + PANGAEA）调查归组去重与相对正式 r3 / D4 NCEI 6 TB / T3 MGDS 的 1′ 海洋格净增覆盖核算，并排查潜在解码异常。

## 严格约束
1. **零干扰后台下载服务**：`ship-pangaea-slow-20261204.service` 正在持续写入 `/mnt/data3/ship_raw/pangaea/` 与 `/mnt/data3/ship_raw/pangaea_slow_20261204/pangaea_download_log.jsonl`。只读快照式拷贝该日志到工作目录后再筛选完整数据集，严禁修改 `/mnt/data3/ship_raw/` 下任何文件或重启下载服务。
2. **只读主仓**：绝不修改 `/mnt/data2/00-Data/ship` 下的任何代码或配置（若发现 `ncei.swath --archive pangaea` 存在任何通用适配缺口，如实记录在报告中留给代码重构分支，不在本地硬改或打补丁）。
3. **CPU 与 `/dev/shm` 隔离**：全部重计算绑定 `taskset -c 32-47`（`--workers 8`），`--scratch-root` 与 `TMPDIR` 全部放在 `/mnt/data3/ship_work/r4_pangaea_swath/_scratch`；若使用 `ncei.swath run`，参照 T3 经验使用 `bwrap` 将 `/dev/shm` 绑定到工作目录私有路径或确保零宿主机 `/dev/shm` 残留。
4. **可增量续跑**：输出目录 `/mnt/data3/ship_work/r4_pangaea_swath/` 必须保留 `--resume` 所需结构与冻结快照台账，便于后续 PANGAEA 下载完更多数据集后直接续跑增量解码。

## 具体步骤
1. 只读分析 `/mnt/data3/ship_raw/pangaea_slow_20261204/pangaea_plan.json` 与 `pangaea_download_log.jsonl`（先复制到工作目录快照），识别截至快照时刻所有文件已全部 `ok` 且落盘字节一致的完整 PANGAEA DOI 数据集；记录总数据集数、已完成数、下载中数、文件格式分布与许可元数据。
2. 使用标准命令 `python -u -m ncei.swath run --archive pangaea ... --output-root /mnt/data3/ship_work/r4_pangaea_swath/swath` 对全部已完成数据集执行生产解码与 SHA-256 核验。
3. 核查解码状态（`ok` / `mblist_crash` / `0 ping` / `unsupported` 等）；如有异常文件，保留原始 checkpoint 与逐件诊断表，输出候选处置/格式覆盖清单（无则明确记 0）。
4. 执行跨档案调查归组与覆盖统计（沿用 GEBCO_2024 8/16 海洋格掩码分母 `154,024,325`）：
   - 对比正式 `global_grid_1min_r3`；
   - 对比 `r3 + D4 NCEI 6 TB + T3 MGDS 130 调查` 并集，量化本批 PANGAEA 完整数据集的独立净增海洋格与跨档案重复情况（如德国科考船 RV Sonne / Maria S. Merian / Polarstern 航次是否与 NCEI/MGDS 重叠）。
5. 将简明、完整、可复现的报告写入 `/mnt/data2/00-Data/ship/.trellis/tasks/12-06-r4-pangaea-decode/result.md`。
