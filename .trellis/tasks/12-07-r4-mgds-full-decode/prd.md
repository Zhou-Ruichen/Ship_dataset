# r4 全球 1′ 测深网格的 MGDS 全量输入与跨档案 TVU

## 目标与顺序

1. 通过 `/mnt/data3/ship_raw/mgds_20261205/fetch_mgds.py` 的 ≤256 MiB / ≤128 件小包，仅重试 TN374 的 625 件和 FK210409 的 518 件失败 UID 一次。原有成功件分别为 521/1,146 和 586/1,104。若仍在发起请求时立即断连，单件试 1–2 个 UID，证据入下载台账和报告后继续。改下载器之前先备份。
2. 用 `main` 的 `e1354f6` 和 R1 声明式 `ncei/swath/config/r4_processing.json`，照 T3 冻结台账和标准 `ncei.swath run` 入口，在 `/mnt/data3/ship_work/r4_mgds_swath_full/` 解码 168 个调查。下载失败件保留逐 UID 终态，部分完整调查使用可用文件。按 `ncei.swath survey-groups` 归组，测量相对正式 r3 及 `r3 ∪ D4 NCEI 6 TB ∪ PANGAEA 已解码` 的海洋净增格和百分点，按 CC BY / CC BY-NC-SA 拆分，并解释相对 T3 130 调查的变化。
3. 解码开始时冻结一次 PANGAEA 下载快照，作为 r4 截止点。用 R3 `/mnt/data3/ship_work/r4_pangaea_swath/resume.sh` 增量解码快照中新下齐的 DOI。剩余约 4.75 TB 按约 40 GB/天需数月，r4 按快照继续。
4. 按 `/mnt/data3/ship_work/r4_cross_decision_20261207/decision.md` 修订 TVU。等待代理 `1f151193-2bfc-4a7f-af66-885d571dfbfa` 在 `r4-deep-artifact-dispositions` 完成 7 个焦点航次的声明式处置和重解码。用 `/mnt/data3/ship_work/r4_deep_dispositions/swath/` 产品替换 D4 联合输入中对应的航次，再构建参照池。

## TVU 方案与判定

- A 使用 r3/D4 参照池。B 加入 JAMSTEC、全量 MGDS 及 PANGAEA 快照，按独立调查组留一。A、B 使用生产 `--rule tvu`、`min_other_groups=2`、`tvu.min_overlap=20`，多轮至 `stable`。JAMSTEC 直接残差只判 review。C 使用 B 参照池，`tvu.min_overlap=30`。
- ΔE 为 B 硬剔除而 A 未硬剔除的文件。另运行不含 MGDS 的 B，对 ΔE 中有独立 MGDS 同格参照的文件，以配对残差中位数和对应 TVU 容限中位数作仲裁。与 MGDS 一致的文件比例 ≤5%。
- ΔE 中 `abs(loo_median_m)` ≤50 m 的文件比例 ≤5%。ΔE 造成的净独占海洋格损失 ≤15,402 格。三条全满足建议 B。有违例则列出逐文件证据供单 ping 复核，保持参数。仅当 B 违反前两条之一且 C 全通过才提请改用 C。
- D4 `jamstec_deep_file_cells.parquet` 中 `stage=tvu` 的 29 个未复核航次经源表核对为 80 文件 / 227 文件格，作为留出异常集。报告 A/B/C 去向和 B 未标记清单，ZHNG08RR 优先。167 个焦点文件只作回查。
- R2 的 `pooled_jamstec20_500` 是在生产 TVU 决策之外追加单源规则。反例 `SKQ201819S/007fa0cf088e117b` 的 LOO 55 格中位 −1.18 m，JAMSTEC 中位 +563 m。本轮验收按 ΔE 和留出集执行。

## 已定口径

- 正式 r3 位于 `ncei/derived/global_grid_1min_r3`。GEBCO_2024 的 16 个 15″ 子格中至少 8 格高程 <0 m 判为海洋，分母 154,024,325。
- D4 NCEI 停在 6 TB，联合 TVU 后相对 r3 净增 1,962,506 个海洋格。T3 的 130 个 MGDS 调查归组采用后净增 517,154 格。R3 的 2 个 PANGAEA DOI 在该联合参照上再净增 51,292 格。
- r4 构建前需联合 TVU、覆盖复算和独立评审。单波束默认方案 B（比例因子检测），r4 不做全局截束。MGDS 的 CC BY-NC-SA 为可分离来源层，发布时是否纳入另定。最终参数和 r4 构建由独立评审把关，本次不另开交叉决策会议。
- 2026-12-07 00:04 CST 下载状态为 MGDS 166/168 个调查完整、51,708/52,851 件、1,078.8 GB `ok`，PANGAEA 203 个 DOI 中 6 个完整、5,391 件、103 GB，`ship-pangaea-slow-20261204` 继续运行。

## 范围和交付

- 计算用 `taskset -c 0-47`、`/opt/miniforge3/bin/python`，scratch 在 data3，48–63 号核留给下载及宿主。
- 写入 MGDS 新根、PANGAEA 增量根、R2 新模拟子目录和本任务目录，完成后向父任务 `11-27-global-coverage-r3/prd.md` 追加一条进展。原生产代码、配置、r3 产品和旧 T3 根保持冻结，解码器若必须修则报告。PANGAEA 下载继续运行。禁止构建 `global_grid_1min_r4`、安装依赖、Git commit 或 push。
- `result.md` 记录补下载结果、168 调查终态、逐文件 SHA-256 和许可核对、`mblist_crash` / 0 ping / 有 ping 无采用声束 / 候选格式覆盖、分许可覆盖、与 T3 的差异、PANGAEA 快照增量以及 TVU 对比表和建议。

## 运行记录

- MGDS 单次重试由新根中的 `retry_downloads.py` 调用原下载器的分包、下载和台账函数。冻结的重试 UID 列表在 `snapshots/mgds_retry_uids.json`，过程证据在 `retry_downloads.log`，新台账记录使用 round 3，单件诊断若发生使用 round 4。
- 后续作业为 `ship-r4-mgds-full-20261207.service`（invocation `3b921198f4304a41803d9bbceeedb301`）。等补下载终态后由 `run_processing.sh` 冻结 MGDS 台账和 PANGAEA 快照，完成新根解码、PANGAEA 增量、调查归组和覆盖，写入 `coverage.exit`。运行日志和脚本在 `/mnt/data3/ship_work/r4_mgds_swath_full/`。
- MGDS FKt230918 的下载计划聚合两项数据集许可。按发布页和计划的 `data_set_uid` 核对，32943（`10.60521/332943`，EM712）198 件为 CC BY 4.0，32300（`10.60521/332300`，EM124）282 件为 CC BY-NC-SA 4.0。冻结台账保留原始聚合许可，同时写入逐 UID 核对许可。该调查逐文件格测量许可覆盖。
- TVU 脚本为 `/mnt/data3/ship_work/r4_deep_outlier_physics/20261207_full_reference/run_tvu.sh`。等 `coverage.exit=0` 和另一个代理交付都核实后才启动。外部调查格参照按参照池分别归组，四个方案使用同一份 D4 文件格输入。计算覆盖时将 TVU 编码的 21,601 经向步长转换为海洋掩膜的 21,600 列格号。
- Paseo 半小时看护 `8fe76183`。完成后核对 `processing.exit`、新 `result.md` 和父任务追加条目，再关闭看护。若解码阶段出现用户规定的生产解码器阻塞，保留已经冻结的快照和完成标记并报告。
- MGDS 单次补下载已结束。TN374 恢复 625 件，完整 1,146/1,146。FK210409 恢复 152 件，738/1,104；剩余 366 件中本地代理 `ProxyError / Errno 111` 拒绝连接 362 件、响应提前结束 4 件。该批出现的是代理拒绝和中途传输结束，剩余失败件已入账。冻结 MGDS 台账包含 168 调查的 52,485 件、1,119,087,138,768 B；正式解码已启动。PANGAEA 截点 `20261206T182711Z`，完整 7 DOI、4,190 件、97,380,585,467 B，均为 CC BY 4.0。
- 7 个焦点航次的处置交付已核对。分支 `r4-deep-artifact-dispositions`，配置提交 `d970583`，报告提交 `2c3268b`，工作树 `/mnt/data2/00-Data/ship_r4_deep_dispositions_dev`。生产清单七航次均 `completed`。167 件有唯一去向，72 整文件、19 声束编辑、18 ping 排除、40 交 `final_cells`、18 待定。MGDS 解码继续使用 `e1354f6`。18 个待定文件单列 A/B/C 文件去向及其 122 个重解码后偏深文件格的移除和保留计数，逐件见 `inconclusive_18_files.tsv`。
- 用户授权对 FK210409 冻结时未下齐的 366 个 UID（30,588,458,584 B）改走 2089 和 2090 各一条队列，按原分包重试一次。原下载器保持不变，使用 `retry_fk210409.py` 调用并按实际端口写入原下载台账（round 5）。作业 `ship-r4-fk210409-retry-20261207.service`，invocation `50ffc390ff564f7fa7681c2fc40882ea`。
- 固定选择在主 MGDS 解码结束后、覆盖与调查归组前，保留首版冻结台账并把 round 5 成功件增补到同路径台账。用 `e1354f6`、相同 R1 profile 和正常入口 `--rerun-cruises mgds:FK210409` 重解码至同一根。该入口只替换点名调查的完成标记、检查点和格产品。其它 167 个调查保留首次解码，PANGAEA 仍用原快照。没有恢复件时沿用首次 FK210409 产品。过程和逐端口终态见 `retry_fk210409.log`、`snapshots/fk210409_round5_ledger.jsonl` 和 `redecode_fk210409.log`。
- FK210409 下载端口限定为 2085/2091。旧作业在 2089 收到 8,601,945,705 B、2090 收到 1,207,425,123 B，含中止时盘上的两份未完成 TAR，未计代理协议开销。已成功 129 件保留，剩余 237 个 UID 改走允许端口，继续使用原 unit 名和 round 5 台账，供归组和覆盖前的单调查重解码读取。
- 第二轮交叉决策更新 TVU 输入。等待 `1f151193` 的新提交、报告、7 个焦点航次及 MB183 修订产品。确认交付后在模拟根写 `revised_replay_inputs.json`，字段 `report` 为报告路径，`products` 为列有 `root`、`decode_commit`、`cruises` 的产品列表。TVU 启动须同时具有此清单和 `coverage.exit=0`。首轮 `d970583` 仅保留作历史记录。固定首次的 58 个 final_cells/inconclusive 文件和其中 18 件待定标签，用修订产品重算去向。
- JAMSTEC 参照格 `sigma_m=iqr_depth_between_file_cells.fillna(0)/NORMAL_IQR`。新增剔除判据保持原值。另报告排除 JAMSTEC 的留一调查交叉残差，以及 B 保留格与任一其他船测调查组（含 JAMSTEC）的绝对残差 >1,000 m 的统计。58 个文件、29 个留出航次与 7 个焦点航次的非焦点文件分别按航次记录，单航次至少 5 个不同地理格列为聚集。`jamstec_*` 单列为池内诊断。聚集只报告，处置由后续发布决定。
- 当前 Paseo 半小时看护 `ec1258ac`（第二轮），已替换 `8fe76183`。
- 第二轮交付的预告配置提交为 `f58128022b7e9f2a3cef5f26a7bd53060286d7bd`。最终交接后，`revised_replay_inputs.json` 中 `/mnt/data3/ship_work/r4_deep_dispositions/swath/` 的七个焦点航次标记 `role=d4_targets`。EW0206、EW0213、EW0302、EW0307、EW0401、EW0403、EW0409 来自 `/mnt/data3/ship_work/r4_deep_dispositions/swath_mb183/`，标记 `role=r3_external`。七个 EW 只替换冻结 r3 外部参照表对应行，源表其余航次不变，修订外部表供全部方案使用。两个原始回查样本均从 `revision1/disposition_plan.tsv` 提取。
- FK210409 换端口续补结束。366 个 UID 的终态台账已落盘，恢复 303 件、26,058,954,596 B，累计 1,041/1,104 件；剩余 63 件均在 2091，62 件连接重置、1 件响应提前结束。切换后 2085 恢复 121 件，2091 恢复 53 件。主解码完成后按原计划同根单调查重解码。
- MB183 正式交付范围更新为九条 `r3_external` 航次，原七条加 EW0301、EW0408；产品根仍为 `swath_mb183`。九航次在 `f581280` 清单中均 `completed`，均在冻结外部参照中且不在 D4 联合输入，旧外部表对应 13,883 行。生产核对见 `/mnt/data3/ship_work/r4_deep_dispositions/mb183_revision/production_comparison/summary.json`（14,730 件，源文件差异 0，42 个编辑结果逐格核对一致）。TVU 等焦点七航次的最终交付。
- 最终 TVU 交付 manifest 改为三项，逐项核对 `decode_commit`。焦点七航次为 `d4_targets`、`f581280`；其余八个 MB183 航次为 `r3_external`、`f581280`；EW0307 单列 `r3_external`，采用带 `ecca216f8b9cd540` 定点 ESF 的后续提交及独立产品根。保持等待最终 manifest 后再启动全量 TVU。
- 已读取并核对最终交付 `second_round/revised_replay_inputs.json`，报告提交 `36fc301`。三份产品逐项和 `run_parameters.json` 一致，7 个 D4 航次与 8 个外部航次为 `f581280`，EW0307 独立根为 `d4c2bfc`，16 个航次均 `completed`。已复制到 TVU 入口指定路径。RR1309 两个有 RR1402 交叉测线支持的残留位置已与修订文件格水深匹配，TVU 后逐格回查 A/B/C 去向。只待 `coverage.exit=0` 再启动。
- 第二轮交付的 167 件与原调查、文件键完全一致，现为整文件 79、声束编辑 14、精确 ping 73（1,436 个 ping 键）、按船测证据保留 1。B 方案的 >1,000 m 聚集回查改为这 167 件中所有 B 保留格，其余两组仍为 29 个留出航次和七个焦点航次的非焦点文件。原 18 个待定文件的回查表继续按首次标签追踪，此标签只标明历史样本成员。
- 覆盖作业已返回 `coverage.exit=0`：MGDS 168 航次 completed，52,788 件进入文件清单，52,773 件 `ok`、15 件 `mblist_crash`。PANGAEA 7 DOI 已完成。采用 112 个 MGDS 版本后相对 r3 净增 961,887 个海洋格，相对 `r3 ∪ D4 ∪ PANGAEA 快照` 净增 932,048 格。已用核对后的三份修订产品启动 `ship-r4-tvu-20261207.service`（invocation `2271ad22e7f7490db7c786dea2cd3db7`）。日志在模拟根 `tvu.log`，CPU 0–47。
- 四组 TVU 已稳定并写出逐文件决策：A 第 3 轮、B 第 3 轮、C 第 2 轮、不含 MGDS 的 B 第 3 轮。首次作业在残差聚集的参照名称映射处结束，已修复索引名依赖。报告续跑 `ship-r4-tvu-report-20261207.service`（invocation `41b15c2a95bf415c9448e9ea1431c23f`，模拟根 `tvu_report.log`）读取已保存的四组稳定决策及参照，重建 A/B/C 的最终格保留状态并逐文件核对保留格数，复用不含 JAMSTEC 的交叉指标。
- 已核对报告续跑 `processing.exit=0`、四组稳定轮次、ΔE 文件身份、留出集计数及 B 保留残差聚集。B 两项残差判据未通过，C 三项通过，按预注册规则提请独立评审采用 C。31 个航次的保留残差聚集仍需发布前归因。结论和复核文件见 `result.md`。
