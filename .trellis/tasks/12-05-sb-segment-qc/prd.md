# 单波束格级与分段级筛选（r4 前置）

2026-12-05 用户批准。父任务 `11-27-global-coverage-r3`。执行：S1（codex `cpr/gpt-6.2-sol`，high，full-access）。

## 问题

r3 单波束只做整航线处置（`correct` / `keep_raw` / `revert_to_raw` / `reject` / `flag_large_unapplied_bias`）。航线内的历史典型错误不会被剔除：声速或单位错误造成的比例误差、模拟 PDR 记录换档造成的整档跳变（约 ±750 m / ±1,500 m，或等价英寻值）、成段垃圾数据。要回答：在接受航线内加格级与分段级筛选、加比例因子检测，能否在公平留出评估下降低粗差，同时不丢有用覆盖？结论决定 r4 单波束输入规则。

## 已有证据（主代理，2026-12-05）

- 判据 |SB 格中位 − 严格 MB| > max(500 m, 20% 水深)。r3 接受航线 4,837 条，1,674 条有 ≥10 个超限同格格，共 74,647 格；同格 ≥20 且超限比例 ≥5% 的 538 条（527 条 `keep_raw`），同格格 355,646 个中 36,537 个超限，另有 1,435,362 个无 MB 格进入单波束层。逐航线扫描表 `research/sb_gross_vs_mb.csv`（列 track, disp, n, n_col, n_big）。
- 样例（超限格中位比值 SB/MB）：si933007 1.89、erdc07wt 2.66（r3 处置为 `correct`，常数改正修不了比例误差）、ra172-11 1.55、gh7901 1.36；ch034l01、gh7901 残差集中在 ±1,300–2,000 m；pptu06wt `keep_raw`，1,088 同格格中 106 个约 +1,500 m（Liu et al. 2025 记为 PDR 走时错误，改正 1,500 m）。
- 可能的混杂：hly0602（约 76°N，比值 0.11）、scicex99（约 86°N）可能是极区 MB 或单波束本身的其他问题；陡坡上的定位误差也会产生大残差。以上未逐条核实。
- 文献：Liu, Hu & Jin (2025) *Marine Geodesy* 10.1080/01490419.2024.2442564，同一批 NCEI 单波束，34 条比例尺错误（Table 6 比值 0.75、1.875、0.547、0.533 及原因）、16 条走时错误；全文 `ncei/docs/On the accuracy evaluation and correction of global single-beam depths.pdf`。注意该文用 GEBCO 做比较，本项目不得这样做。Smith (1993) 为 PDR 走时模糊的来源。9 月方法调研 `ncei/docs/step10_screening_methods_survey.md`。

## 输入（只读）

- 点层：`ncei/derived/singlebeam/points_checked/`（含 `point_index_in_track`、`time`），入口清单 `ncei/manifests/bathymetry_entry_manifest.parquet`
- 最终格：`ncei/derived/singlebeam/file_cells_1min_final_r3/`；处置表 `ncei/derived/sb_track_quality_global_r3/track_quality.parquet`
- 严格 MB：`ncei/derived/validation_cells_1min_r3/strict_primary_multibeam_cells.parquet`（`representative_depth_m`）
- 交叉点：`ncei/derived/global_sb_crossover_audit/`、`ncei/derived/true_crossover_audit/`
- MGD77T 头记录改正与声速字段：`ncei/trackline/mgd77t_corrections.py` 及其产品 `ncei/derived/processing_revision_20261025/source_corrections/`
- 格编号用 `_common/cells.py`，格聚合复用 `ncei.trackline.file_cells.aggregate_points`

## 比较方案

同一份证据上并排：

- A：r3 原样（参考模型）。
- B：A + 比例因子检测。每条航线在同格上稳健拟合 SB = k·MB（过原点）；k 显著偏离 1 且与已知单位/声速比（由 MGD77 头记录声速单位、1463/1500 m/s、800 fm/s、1.8288 m/fm 等推出候选集）吻合时按比例改正后重评；不吻合且失配大时拒收。
- C：B + 分段筛选。点按航线顺序（有时间用时间）计算与同格 MB 的残差，超限点连成段整段剔除；沿航迹的整档跳变（进跳与回跳成对、跳幅接近换档值、两侧平滑）在无 MB 处也识别为段；无 MB 段再用交叉点佐证。限值随水深变化，形式与 swath TVU 规则一致（`ncei/swath/README.md` Cross-cruise quality control 节），单波束的 a、b 系数与倍数自定并做敏感性比较。
- 能区分时，单独报告 C 的格级规则与段级规则各自的贡献。

## 评估（必须公平）

- 严格 MB 按空间块留出（例如 1° 块，5 折）：筛选只用未留出的 MB，评估只看留出 MB 上 SB 最终格的超限率、NMAD、|残差| P95。
- 无 MB 区域的独立证据：筛选前后交叉点失配（交叉点不参与该折的筛选判定时才算独立，做不到就说明）。
- 代价：剔除格数，尤其是在全球格中只有单波束支撑的格；被改变处置的航线清单。
- 先诊断 hly0602、scicex99、ra172-11、erdc07wt、pptu06wt、gh7901、si933007 等头部航线，确认残差来自单波束本身，而非陡坡（MB 格 IQR、邻格梯度）或 MB 侧问题，再定规则。
- GEBCO 及任何卫星或模型地形不进入筛选、改正、拒收或参数选择。

## 交付

- 代码：`ncei/trackline/` 下新增一个模块和一个 `python -m ncei.trackline` 子命令，加一个最小测试（`_common/tests/`）。可在 main 提交，不 push。
- 输出：`/mnt/data3/ship_work/sb_segment_qc_20261205/`（点级、段级、格级判定表，各方案的最终格，评估表）。
- 结论：本目录 `result.md`，给出各方案指标表、推荐规则与参数、改变处置的航线和比例因子清单、剩余局限；在父任务 `prd.md` 末尾追加一条状态。

## 限制

- 不改 r3 产品和原始数据，不建 r4 全球格，不通知下游，不 push。
- 不碰 D4（paseo e8e560af）的范围：`/mnt/data5/00-Data/ship/ncei/_work/`、`swath_r3_6tb_*` 输出、固定工作树 `ship_r3_6tb_d77a443`、所有 systemd 服务。
- CPU ≤12 逻辑核（D4 占 48），内存 ≤150 GB；data2 只写代码和本任务记录。
- 留出评估下 C 不优于 A 或 B，就把阴性结果写进 `result.md` 并停止，不扩展方案。
