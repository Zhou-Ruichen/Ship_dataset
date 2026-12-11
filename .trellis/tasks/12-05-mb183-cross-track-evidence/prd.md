# T2 任务书：全量 38 个 MB183 航次横向声束逐文件诊断与 EW0301 专项复核

派发：codex `group/gpt-6.1-sol`，thinking high，mode full-access。2026-12-05 起草。

你处于绝对安全的本机环境，不考虑 99% 情况下不会出现的边缘 bug；输出遵守格赖斯准则，简体中文，先结论。不要再派子代理。
主机 Precision-7920-Tower，仓库只读参考 `/mnt/data2/00-Data/ship`（当前 `main` 在 `e263ed5`，已含 A1 实现的横向声束诊断字段）。

## 背景（已定决策）
- A2 完成 50 航次外侧声束测量（`.trellis/tasks/12-05-swath-outer-beam-bias/result.md`）：r4 不做全局截束或横向加权；但 MB183（r3 中共 38 个航次，全部来自 Maurice Ewing 2001–2005，合计 95,928 文件、46.16 GB）横向形变跨航次复现且方向不一（EW0310 外缘偏浅 2.54%，EW0409 偏深 1.20%），因此决定 **r4 先产生全量 38 航次的逐文件横向诊断证据再定具体编辑**。
- `EW0301` 文件 `0301ds2.d104.mb183.gz`（filekey `8501ff1749e0908a`，r3 平坦格 |残差| P95 361.59 m）列为 r4 重点复核项。
- A1 已在 `e263ed5`（`.trellis/tasks/12-05-swath-multi-archive-inputs/result.md` 末尾"r4 横向声束诊断"节）实现了 `ncei.swath run` 记录横向距离 `D` / 几何角 `G` / `min_abs_cross_track_fraction` / `n_points_abs_u_gt0p75` / `n_points_central15` / `median_depth_central15_m`，以及 `ncei.swath qc` 输出 `file_cross_track_diagnostics.parquet`，并已验证 `EW0207/EW0310/EW0409`。

## 工作内容
全部计算与产物写入 `/mnt/data3/ship_work/mb183_cross_track_r4/`（不写 data5/data1，**不用 `/dev/shm`**，scratch 放 `/mnt/data3/ship_work/mb183_cross_track_r4/_scratch`）。

1. **全量 38 个 MB183 航次重解码（只读生产代码 `e263ed5`）**：
   - 从冻结 `/mnt/data2/00-Data/ship/ncei/derived/swath_rebuild_20261120/files.parquet` 精确提取全部 `mb_format == 183` 的 38 个航次清单。
   - 使用 `taskset -c 12-15,28-31`（严格限定这 8 个逻辑核，与 D4 的 48 核完全隔离！）运行 `python -m ncei.swath run --workers 8 --resume --exclude-pings /mnt/data2/00-Data/ship/ncei/derived/swath_rebuild_20261120/excluded_pings.parquet --output-root /mnt/data3/ship_work/mb183_cross_track_r4/swath --scratch-root /mnt/data3/ship_work/mb183_cross_track_r4/_scratch`（先参考 A1 在 `/mnt/data3/ship_work/swath_multi_archive_20261205/cross_track/check.py` 的 exact 参数与核对方式，确保 100% 沿用冻结 20261120 的输入口径）。
   - **确定性核对**：核对全部 38 航次的文件格与航次格的原 25 列与冻结 `swath_rebuild_20261120/` 逐值一致（最大中位水深差 0 m）；如有任何文件差异，精确列明原因。

2. **逐航次、逐文件横向诊断证据生成**：
   - 利用冻结 r3 严格非 MB183 参照（优先利用 A2 已构建的平坦非 MB183 中央束参照 `/mnt/data3/ship_work/swath_outer_beam_20261205/` + 冻结 r3 `swath_qc_20261120_file_r3` 非 MB183 航次格作为广覆盖参照，两种参照口径分开统计、不混淆），运行 `ncei.swath qc --unit file --rule tvu`（同时沿用 r3 的导航排除表与整航次排除表）生成全量 38 航次的 `file_cross_track_diagnostics.parquet`。
   - 汇总产出：
     - `mb183_cruise_summary.tsv`：38 航次逐航次的年份、文件数、可比文件数、平坦格数、外侧(`|u|>0.75`)−中央(`|G|≤15°`)残差中位差（m 与 % 水深）、外侧残差 P95、纯外侧覆盖格数（`min_abs_u > 0.75`）、r3 独有贡献格数（该航次对 r3 严格 MB 的独占格数，评估若剔除/截束的覆盖代价）。
     - `mb183_file_anomalies.tsv`：按横向畸变幅度（如 `|外侧−中央| > 1.5% 水深` 或 `> 50 m` 且有足够样本支持）排序的异常文件清单，含起止 UTC 时间、可比格数、方向（偏浅/偏深）与 r3 独占格数。

3. **EW0301 文件 `8501ff1749e0908a`（及 Top 异常文件）深度复核**：
   - 用 `ncei.swath points`（或 A2 的逐声束提取脚本，只读）重提 `EW0301` `0301ds2.d104.mb183.gz`（filekey `8501ff1749e0908a`）的逐 ping / 逐声束残差剖面：定位异常是否集中在特定时间段、特定侧舷（左/右舷）或特定离轴角，评估 r4 对该文件的建议处置（整文件排除 / 时段排除 / 保留并复核）。
   - 给出全量 38 个 MB183 航次的 **r4 可执行处置建议分类**（数据表格式，供主代理提交用户拍板）。

4. **输出报告**：
   - 报告写至 `/mnt/data2/00-Data/ship/.trellis/tasks/12-05-mb183-cross-track-evidence/result.md`（仅写该任务目录，不改仓库其他文件）。

## 严格限制
- **CPU 隔离**：所有解码与计算进程必须 `taskset -c 12-15,28-31`（8 核，绝不占用 D4 的 `0-11,16-27,32-43,48-59` 或 T3 的 `44-47,60-63`）。
- **内存与临时盘**：**严禁使用 `/dev/shm`**；scratch 放 `/mnt/data3/ship_work/mb183_cross_track_r4/_scratch`，用完清理临时 scratch。
- **不改生产代码与数据**：不修改 `/mnt/data2/00-Data/ship` 下的任何 `.py` 文件、不 commit、不 push、不碰 data5/data1、不碰 D4 的任何服务或目录。
