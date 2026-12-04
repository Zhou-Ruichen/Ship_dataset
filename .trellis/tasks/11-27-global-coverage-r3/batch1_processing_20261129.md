# NCEI 首批 34 航次：解码、文件质控和后续候选

**结果。** 相对正式 r3，解码后海洋净增 **495,591 格（+0.32176 点）**，TVU 后 **495,393 格（+0.32163 点）**，少 198 格。两个实测并集分别为首批中央几何估计 642,774 格（+0.417 点）的 **0.77102**、**0.77071** 倍。34 个航次均完成解码。

## 文件单元 TVU

固定清单、逐件下载计划、`status=ok` 台账及 data5 原始文件路径与字节一致：34 航次、15,217 件、194,923,302,546 字节，下载 `diff=0`。生产旗标、选版、归档 ESF、100 km/h 导航速度检查和已确认坏 ping 照常执行；精确 ping 表匹配 0 项。按受支持格式逐文件隔离 `mblist` 崩溃。
解码文件状态：`ok` 15,217、`mblist_crash` 0、`decoded_partial` 0、`failed` 0、`download_mismatch` 0、`source_gzip_corrupt` 0、`unsupported` 0；格式及状态见 `decode_formats.tsv`，错误文本、退出码、字节及失配证据见 swath `files.parquet`、`download_mismatches.parquet` 和工作目录 `decode_non_ok_files.parquet`。
TVU 使用留一航次等权中位数，要求至少 2 个其他 NCEI 航次；swath_qc_20261120_file_r3 中保留的同格航次作为冻结参照，当轮其他活跃新航次也参与，目标航次整组留出。冻结参照来自 600 个历史航次，含 453,760 个同格航次格。按历史原文件格减去历史 QC 移除行重算参考中位深度和中位 IQR/1.349，文件数和深度与历史保留航次格逐格相符。JAMSTEC 只作独立旁证，不作为整文件 TVU 排除的主参照。
生产参照限幅 TVU 倍率 2，重叠 ≥20 格、超限占比 ≥50% 排除整文件，最多三轮；保留和复核文件的留一超限格按现行规则移除。未截束或改正深度。
已有导航整文件、文件格、整航次规则在本批分别匹配 0、0、0 项。TVU 文件处置：`keep` 14,740、`review` 294、`exclude` 75；移除文件格：`inconsistent_cell` 6,327、`excluded_unit` 5,021。

| 轮次 | 有格文件 | 新排除文件 | 结束状态 |
| ---: | ---: | ---: | --- |
| 1 | 15,109 | 75 | `continue` |
| 2 | 15,034 | 0 | `stable` |

| 比较 | 样本 | 文件格数 | NMAD (m) | 绝对残差 P95 (m) |
| --- | --- | ---: | ---: | ---: |
| `loo` | `initial` | 184,092 | 15.09 | 196.27 |
| `jamstec` | `initial` | 77,532 | 22.88 | 173.00 |
| `loo` | `retained_recomputed` | 173,639 | 13.81 | 86.33 |
| `jamstec` | `retained_recomputed` | 77,274 | 22.78 | 167.35 |
| `loo` | `matched_initial` | 173,639 | 13.85 | 86.63 |
| `loo` | `matched_retained` | 173,639 | 13.81 | 86.33 |
| `jamstec` | `matched_initial` | 77,274 | 22.78 | 167.35 |
| `jamstec` | `matched_retained` | 77,274 | 22.78 | 167.35 |

全部文件格中，无冻结 NCEI 航次且无 JAMSTEC 旁证：解码后 725,185 格，TVU 后 724,151 格。计入同批其他航次后，无任何其他航次且无 JAMSTEC 旁证的文件格分别为 693,031、692,835；TVU 后这一类文件格涉及 527,604 个海洋地理格。无合格留一参照（少于 2 个其他航次）的文件格分别为 1,025,497、1,024,602。可比全样本的留一残差 P95 从 196.27 m 降到 86.33 m；同格配对的 P95 从 86.63 m 降到 86.33 m，主要变化来自移除格而非保留格的参照变化。海洋子集及地理格统计见 `batch_measurements.json`。

## 实测海洋净增

从正式 r3 `lat_band_10deg=*/part-*.parquet` 读 18 个纬带，合计 30,876,431 个有效格，其中海洋 30,861,187 格。GEBCO_2024 1′ 格内至少 8/16 个 15″ 子格高程 <0。分母 154,024,325 格、球面格面积 362,054,563 km²。占据面积为格面积之和，不等于实际声束扫测面积。越界、单文件或单航次重复格、全批合并表重复键及非正或非有限深度均为 0。

| 阶段 | 文件格 | 航次格之和 | 地理并集 | 海洋格并集 | 占据面积比 (%) | 相对 r3 净增海洋格 | 净增格数 (百分点) | 净增面积 (百分点) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 解码 | 1,209,589 | 886,029 | 859,457 | 859,119 | 0.45871 | 495,591 | +0.32176 | +0.25696 |
| TVU | 1,198,241 | 879,252 | 855,206 | 854,870 | 0.45750 | 495,393 | +0.32163 | +0.25690 |

导航诊断：100 km/h 生产规则拒绝 74 个 ping；文件格没有 Unix 0 或缺失的 ping 起止时间。212 个原始文件的纬度跨度 >20°，这些文件的采用格最大跨度为 0.583°。`HLY2202` 两个 MB58 文件（`edc143cf7ed93227`、`7e41f0a0700f4fbe`）原始声束最大纬度分别为 90.006475°、90.009969°；生产坐标检查不采用越界声束。这两个文件全部采用格均合法，TVU 后并集 17,623 格，其中相对 r3 净增 1,629 个海洋格，合计占据格面积 6.03 km²。未新增导航排除规则。逐文件见 `navigation_diagnostics_files.parquet` 与 `navigation_raw_position_coverage.tsv`，后者可用工作目录的 `audit_raw_position.py` 复算。

| 航次 | 解码终态 | 件数 | 解码地理格 | TVU 地理格 | 解码海洋净增 | TVU 海洋净增 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `VANC30MV` | `completed` | 4 | 2,836 | 2,835 | 1,074 | 1,074 |
| `KOK0319` | `completed` | 1,404 | 2,649 | 2,625 | 1,150 | 1,150 |
| `MGLN02MV` | `completed` | 84 | 6,678 | 6,619 | 1,922 | 1,922 |
| `NBP1302` | `completed` | 1,098 | 48,901 | 46,867 | 35,592 | 35,525 |
| `PD19JT03` | `completed` | 31 | 893 | 893 | 754 | 754 |
| `NBP1201` | `completed` | 957 | 64,640 | 64,145 | 46,355 | 46,318 |
| `NBP0304C` | `completed` | 501 | 32,690 | 32,639 | 7,866 | 7,866 |
| `PD20MT05` | `completed` | 385 | 13,293 | 13,293 | 8,292 | 8,292 |
| `PD19JT02` | `completed` | 452 | 12,603 | 12,603 | 9,159 | 9,159 |
| `NBP0702` | `completed` | 1,054 | 76,323 | 75,764 | 46,971 | 46,916 |
| `KM0405` | `completed` | 195 | 7,954 | 7,927 | 3,088 | 3,088 |
| `NBP0402` | `completed` | 807 | 32,125 | 31,827 | 22,903 | 22,845 |
| `KN192-03` | `completed` | 9 | 874 | 874 | 214 | 214 |
| `SUM1004` | `completed` | 222 | 58,767 | 58,725 | 19,107 | 19,107 |
| `NBP0803` | `completed` | 394 | 28,077 | 27,271 | 17,366 | 17,301 |
| `NBP0801` | `completed` | 250 | 21,079 | 20,772 | 10,555 | 10,544 |
| `PD20IB01` | `completed` | 68 | 2,309 | 2,309 | 994 | 994 |
| `FK150117` | `completed` | 2 | 25 | 25 | 25 | 25 |
| `KN189-03` | `completed` | 10 | 506 | 501 | 167 | 167 |
| `MGL1602` | `completed` | 827 | 28,395 | 28,395 | 25,468 | 25,468 |
| `NBP0409` | `completed` | 228 | 18,801 | 18,198 | 11,482 | 11,428 |
| `NBP1701` | `completed` | 498 | 68,987 | 68,838 | 51,088 | 51,086 |
| `ZHNG08RR` | `completed` | 717 | 28,862 | 28,812 | 2,990 | 2,985 |
| `HLY2202` | `completed` | 681 | 94,970 | 94,225 | 48,623 | 48,623 |
| `RR1709` | `completed` | 928 | 67,203 | 67,122 | 42,005 | 42,005 |
| `KN172L07` | `completed` | 10 | 2,643 | 2,638 | 1,145 | 1,145 |
| `MSM88` | `completed` | 1,982 | 66,387 | 66,334 | 47,278 | 47,278 |
| `PD20CD02` | `completed` | 52 | 1,125 | 1,125 | 616 | 616 |
| `NBP1101` | `completed` | 329 | 17,845 | 17,610 | 10,870 | 10,866 |
| `KM1811` | `completed` | 129 | 50,354 | 50,228 | 13,507 | 13,507 |
| `FG190005` | `completed` | 13 | 1,556 | 1,556 | 1,423 | 1,423 |
| `RB0303` | `completed` | 290 | 1,917 | 1,917 | 1,229 | 1,229 |
| `U2016-025` | `completed` | 604 | 23,537 | 23,515 | 14,142 | 14,142 |
| `FS190006` | `completed` | 2 | 225 | 225 | 171 | 171 |

航次净增按单航次相对 r3 计算，不能直接求和。`coverage_by_cruise.tsv` 含逐航次面积、百分点和按目录顺序去重的边际增量；`cruise_terminal_status.tsv` 含解码文件状态及 QC 计数。

## 后续 NCEI 候选

3 TB 清单：`/mnt/data5/00-Data/ship/ncei/_work/r3_ncei_batch1_processing/ncei_candidates_3tb.tsv`。同目录保留 5 TB 前缀、全排序 `ncei_ranked_candidates.tsv`、预算表 `ncei_budget_scenarios.tsv` 和全部条目处置 `ncei_candidate_dispositions.tsv`。未发送 HTTP 请求或启动下载。
先按原始树、成功台账、试点、本批、归一化航次号、MBBDB `ngdcId` 与已识别版本别名排除持有航次。仅排序已见现行解码器支持后缀的可用候选。以 r3、20 个试点 TVU 保留格和本批 TVU 保留格并集扣除模拟占据，随后逐航次重算中央情景边际格/GB。预算取不拆航次的最长排序前缀。体量为现有目录或 MBBDB 快照估计，非 HTTP 逐文件确切长度。
旧候选格缓存只保留原占据掩膜之外的条带；旧掩膜覆盖而当前仍未占据的 69,255 个海洋格不在本次候选估计中。
统一扣除 r3 和试点 TVU 保留格后，首批中央模型为 642,486 格，实测保留 475,157 格，其中 432,445 格与模型同格。同基准比值 0.740 用于下表本批折算。

| 预算 | 航次 | 十进制 TB（估计） | 窄幅 / 中央 / 宽幅格 | 中央 (点) | 本批 TVU 比值折算 (点) | 20 航次 TVU 比值折算 (点) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 3 TB | 240 | 2.988907 | 991,706 / 1,274,699 / 1,513,324 | +0.82760 | +0.61206 | +0.76980 |
| 5 TB | 370 | 4.999963 | 1,120,054 / 1,421,477 / 1,675,688 | +0.92289 | +0.68253 | +0.85844 |

旧 +1.48/+1.59 点用试点 TVU 前 430,233/461,795 的标定比，乘相对 r2 ∪ swath20261120 的旧 3/5 TB 全格式曲线。新表排除已持有航次、扣实测占据，仅选已见受支持后缀的候选；试点灵敏度列使用 TVU 后 429,543/461,795 = 0.930。区间与折算都是情景，不能解释为将获得的覆盖收益。

## 运行、证据与恢复

- 工作目录 `/mnt/data5/00-Data/ship/ncei/_work/r3_ncei_batch1_processing`，计算时间记录 `2026-11-28T22:53:02+01:00`。生产分箱修复 `4095678` 保留；解码提交 `1d9907c9321fca56cb7bb7973ffcf141be6f2aa1`（移植 `f3422bc`），最后续跑提交 `ba616eac12118730c1472028268477e011105705`，QC 提交 `ba616eac12118730c1472028268477e011105705`。解释器 `/opt/miniforge3/bin/python`，MB-System `5.8.3beta16-1d9a52ce+48093946+readfix`。
- 固定原始树 `/mnt/data5/00-Data/ship/ncei/raw_round2/platforms_tree`；只读台账 `/mnt/data2/00-Data/ship/ncei/manifests/round2_download_log.parquet`；精确坏 ping 表 `/mnt/data2/00-Data/ship/ncei/derived/swath_rebuild_check/reference_final/excluded_pings.parquet`；导航排除表 `/mnt/data2/00-Data/ship/ncei/derived/swath_qc_20261120_file/diagnostics`。海洋定义源 `/mnt/data2/00-Data/bathymetry/GEBCO/GEBCO_2024.nc`；正式基准 `/mnt/data2/00-Data/ship/ncei/derived/global_grid_1min_r3`；历史冻结参照输入 `/mnt/data2/00-Data/ship/ncei/derived/swath_qc_20261120_file_r3`、`/mnt/data2/00-Data/ship/ncei/derived/swath_rebuild_20261120`。
- 解码调用 `bash /mnt/data5/00-Data/ship/ncei/_work/r3_ncei_batch1_processing/run_swath.sh 16 3`（先用 8 worker × 1 航次，完成 NBP1302 断点后续跑为 16 worker × 3 航次，`--cruises` 按 `input_catalog.tsv` 列出全部 34 项）。服务 `ship-r3-batch1-process-20261129.service`，初始 PID `3159049`，invocation `0a2bda07f86f447bbe99883338e376c0`；最近 PID `3184950`，invocation `f20d2e4862ac451b914cbd96a2fd24c1`，日志 `swath.log` 及 `swath_cutover.log`。输出 `/mnt/data5/00-Data/ship/ncei/derived/swath_r3_batch1_20261129`；scratch `/dev/shm/swath_r3_batch1_20261129`。同一命令自动加 `--resume`，跳过已完成航次。
- 后处理调用 `bash /mnt/data5/00-Data/ship/ncei/_work/r3_ncei_batch1_processing/run_finish.sh`，服务 `ship-r3-batch1-qc-20261129.service`，启动 PID `3185846`，invocation `76c66c2dadeb42a2885488d5b0a4f91a`，日志 `finish.log`。实际 QC 命令在日志中展开：`python -m ncei.swath qc --unit file --rule tvu`，输入为本批解码格、冻结航次格和匹配后的导航表。后续顺序为 `measure_batch.py`、`prepare_candidates.py`、`write_report.py`。输出 `/mnt/data5/00-Data/ship/ncei/derived/swath_qc_r3_batch1_20261129` 含保留文件格、逐轮证据、移除与处置表、航次格和本批合并格。`coverage_reference.log` 记录 GEBCO 核算。
- 复算如遇未完成的 QC 输出目录，应先将该次本批 QC 目录改名保存，再重跑后处理命令；已完成 QC 的恢复入口跳过再次质控。未改正式 r2/r3、原始树、生产台账或其他下载。
