# 多波束外侧声束系统偏差测量

2026-12-05 用户批准。父任务 `11-27-global-coverage-r3`。执行：A2（codex `cpr/gpt-6.1-sol`，high，full-access）。

## 问题

声速剖面误差会让条带呈 smile/frown 形变，外侧声束深度系统偏深或偏浅，GMRT 把它列为常规修正项。r3 的跨航次 TVU 规则在深水的容限约为水深的 6.5%（S-44 Order 2，2√2 × 2.3%），1–3% 的外侧束系统偏差抓不到；深水里一个 1′ 格常只被某一航过的外侧束覆盖，格中位会带上全部偏差。要回答：r3 swath 的外侧束系统偏差有多大，随声呐型号、年代、格式、水深怎样变化，对 1′ 格中位影响多少，r4 是否需要按横向位置加权或截束。

已有线索：试点 EW0204 外侧束截断主要靠移除只被外侧束覆盖的格降低长尾，同格中位残差离散度只略变（`.trellis/tasks/11-27-global-coverage-r3/pilot_20261127.md` “EW0204 外侧声束”节）；`param_study.md`（`.trellis/tasks/archive/2026-12/11-20-swath-standard-qc/`）以束号定义中央 50% 与两舷各 25%。

## 方法要求

- 参照必须独立于被测声束：同一 1′ 格内用其他航次的中央束（或近垂直束）深度作参照，不用本航次自身；GEBCO 或任何模型地形不参与。
- 横向位置用 MB-System 输出的横向距离或声束角（查固定环境 `ncei/derived/mbsystem_environments/5.8.3beta16-1d9a52ce+48093946+readfix/` 中 `mblist` 的可用字段），按条带宽度或角度归一化；束号只作对照，不同声呐束数不同。
- 地形会混淆：坡上外侧束与中央束天然深度不同。用局部平坦格（参照格邻格高差小）为主样本，并报告随坡度的变化。
- 样本：从 r3 swath 中选有重叠的航次对，覆盖主要格式（MB56/58/59、MB121、MB261、MB41/43、MB94、MB183 等）和年代，以深水为主，约 30–50 个航次。只解码选中的文件。
- 量化两层影响：逐声束残差随横向位置的曲线（中位数与分位数，按声呐和深度分组）；按 r3 现行选取规则形成的 1′ 格中位，在“只被外侧束覆盖”的格上偏差多大、这类格占 r3 swath 格多少。
- 给出 r4 建议：不处理 / 按横向位置加权 / 某角度以外截束 / 只对特定声呐或年代处理。建议要有数字支撑，并说明对覆盖的代价。

## 输入（只读）

- r3 swath：`ncei/derived/swath_rebuild_20261120/`（`files.parquet`、`cruises.parquet`、`file_cells_1min/`），质控 `ncei/derived/swath_qc_20261120_file_r3/`；原始文件根 `ncei/raw_round2/platforms_tree` 与 `/mnt/data1/pub/ship/ncei/raw_round2/platforms_tree`（data1 只读）。
- 解码约定见 `ncei/swath/README.md`；可复用 `ncei.swath.decode`、`python -m ncei.swath points`（含 `beam_index`）。
- 严格 MB：`ncei/derived/validation_cells_1min_r3/strict_primary_multibeam_cells.parquet`。

## 交付与限制

- 分析脚本放本任务 `research/`，大输出放 `/mnt/data3/ship_work/swath_outer_beam_20261205/`；结论写本目录 `result.md`，父任务 `prd.md` 追加一条状态。
- 不改 `ncei/swath` 等生产代码：A1（`12-05-swath-multi-archive-inputs`）正在改它。若 r4 需要新的解码字段，在 `result.md` 写明字段与理由，由主代理转交 A1。
- 不碰 D4 的范围：`/mnt/data5/00-Data/ship/ncei/_work/`、`swath_r3_6tb_*` 输出、固定工作树 `ship_r3_6tb_d77a443`、所有 systemd 服务。
- CPU ≤8 逻辑核，`/dev/shm` ≤40 GiB，内存 ≤100 GB；data2 只写任务记录，data1 不写。
- 测出系统偏差在 1′ 格中位上小于 TVU 的一小部分且不随声呐聚集，就写阴性结论并停止，不扩展样本。

## 补充比较（2026-12-05，主代理授权）

保持 EW0207/EW0309 既定补解码，另取 3–5 个其他 MB183 航次，优先其他船或其他年份；只解码与已有独立中央束参照有平坦同格重叠的文件，沿用相同方法，区分声呐共性与个别航次声速剖面问题的证据。资源限制不变。
