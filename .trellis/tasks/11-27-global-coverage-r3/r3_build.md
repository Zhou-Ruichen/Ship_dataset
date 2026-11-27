# 全球 1′ 实测格 r3 构建

前文记录第一版候选及其溯源归档；按用户决定重建后的产物与对照见末节。

## 方法

- NCEI swath 输入为 `swath_rebuild_20261120` 的 2,004 个 `completed` 航次，其中 3 个无格。读入文件格后，按 `(cruise, filekey)` 排除 91 个文件，按 `(cruise, filekey, cell_id)` 排除 2,028 个文件格；其中超速规则对应 418 个地理格、419 个文件格。排除在计算留一参照之前，保留其他文件在同地理格的观测。沿用参照限幅 TVU：倍率 2，整文件不一致占比 ≥50%，重叠 ≥20 格，最多三轮。对照根 `swath_qc_20261120_file/` 不变。
- 严格多波束同格采用 JAMSTEC 主验证格的代表深度、层级与权重，swath 的同格深度与航次数保留在 `ncei_swath_median_depth_m`、`n_cruises_ncei_swath`。其他格采用质控后 swath 深度：航次内对文件格中位数等权取中位数，航次间再等权取中位数。沿用 JAMSTEC 07 的 A/B/C 分层框架及 1.0/0.7/0.4 权重，保留 C 层。旧 XYZ 只补两者均未占据的格；仅在已解码航次不存在同航次来源时使用。17 条旧 XYZ 航线对照 swath 航次台账，大写去非字母数字后未发现同号；历史目录交叉对照中两个同号 `AT27A`、`NF-10-01_02-CRER_RFR` 均不在本批台账。来源按 `source_provider` 记录为 `jamstec`、`ncei_swath`、`ncei_multibeam`（旧 XYZ）和 `ncei_singlebeam`。
- `regional-quality` 的偏差估计读取严格多波束，仍遵守六区冻结训练格的原成员表。六区 14,544 个训练格的 r2 参照均为 JAMSTEC，r3 按优先级保留其深度。`global-bias` 以严格多波束和单波束同格残差估计航线常数偏差；`global-disposition` 读取新偏差，重新计算改正后的交叉点差值与处置。`global-crossover` 的几何交叉事件及 NC 时标核查取自原始单波束点和航线清单，不读取严格多波束深度作为计算输入；全球及区域几何表复用，偏差后的证据重算。
- 对 r3 读取的旧格表检查分箱：`file_cells_1min` 单波束只有 `sub6672c__xyz` 一条航线有越界格；旧 XYZ 多波束文件格、JAMSTEC 主验证格、swath 质控前航次格均无越界格。北极 `lat=90°` 入 `lat_bin=10799`；`lon=180°` 与 `−180°` 入同格，最后一个合法经格内的舍入不越界。`sub6672c` 用同一批已核对点重算，270 个航线格中仅 4,183 m 的北极格改键，其他行逐值相同。
- 全球格主值多波束优先，其余位置取合格单波束航线格中位数，主表合并前排除接受航线中的非正或非有限深度及越界格；剔除表记录原因。最终单波束保留所有航线格和处置供审计。r2 最终单波束的接受航线有 282 个非正深度航线格，来自 6 条 `correct` 航线，涉及 276 个地理格；r2 的 163 格是经过单波束聚合及多波束优先后，全球表仍为非正深度的地理格。`vertical_datum_unharmonized` 标记 ≤200 m 的主值格；以 swath 为主值的格，若参与聚合的文件潮汐基准未知、未记录潮汐基准或缺处理元数据，即使深于 200 m 也标记。JAMSTEC 主值格不继承同格仅作旁证的 swath 标记。不统一改正潮汐或声速。GEBCO 仅用于报告格占据率和占据格面积比例。

## 运行记录

主机 `Precision-7920-Tower`；解释器 `/opt/miniforge3/bin/python`。工作树位于 `/mnt/data2/00-Data/`，运行数据位于主仓库 `ncei/derived/`；下列 `D` 为主仓库绝对路径，`O=$D/ncei/derived`。

| 阶段 | 工作树 / 代码 | 日志 |
| --- | --- | --- |
| swath 导航排除与 TVU | `ship_r3_qc_6ff8ec1` / `6ff8ec1e263c96f689a7e3727ad4dcaba420dc3c` | `coverage_20261127/r3_swath_qc.log` |
| 严格多波束、单波束与全球格 | `ship_r3_build_35c4f0e` / `35c4f0ec72dae72f6bae9755c6170f190e2d6057` | `coverage_20261127/r3_build.log` |
| 逐格、两源重叠与覆盖率的核对 | `ship_r3_audit_5a680c7` / `5a680c7a5c1bf456e45a92ec73919b0ba499287a` | `coverage_20261127/r3_audit.log` |

```bash
P=/opt/miniforge3/bin/python
Q="$O/swath_qc_20261120_file_r3"
prior="$O/swath_qc_20261120_file/diagnostics"
"$P" -m ncei.swath qc --data-root "$D" --input-root "$O/swath_rebuild_20261120" \
  --qc-output-root "$Q" --unit file --rule tvu \
  --exclude-files "$prior/r3_navigation_excluded_files.tsv" \
  --exclude-file-cells "$prior/r3_navigation_excluded_cells.parquet"
```

构建工作树用符号链接只读主仓库航线清单、单波束点层、未受极点影响的 5,364 个单波束原始航线格文件、区域及全球交叉点。用 `track_cells.aggregate_track_file` 的 `basic` 规则和原文件常量列重建 `sub6672c__xyz.parquet`。工作树里未带轮次的严格多波束输入路径指向 r3 严格表；区域质量、偏差、中间格和航线处置写在此工作树。

```bash
MB="$O/validation_cells_1min_r3"
SB="$O/singlebeam/file_cells_1min_final_r3"
G="$O/global_grid_1min_r3"
"$P" -m ncei.trackline validation-cells --swath-qc-root "$Q" \
  --swath-cruises "$O/swath_rebuild_20261120/cruises.parquet" --data-root "$D" --strict-output-root "$MB"
"$P" -m ncei.trackline regional-quality --overwrite --reuse-crossovers
"$P" -m ncei.trackline global-bias --skip-coverage
"$P" -m ncei.trackline global-disposition --final-output-root "$SB"
"$P" -m ncei.trackline global-grid --round _r3 --strict-mb "$MB/strict_primary_multibeam_cells.parquet" \
  --final-sb "$SB" --output-root "$G"
```

核对从单独的固定提交工作树执行，`W=/mnt/data2/00-Data/ship_r3_build_35c4f0e`。

```bash
"$P" -m ncei.trackline.global_grid_audit --r2 "$O/global_grid_1min_r2" --r3 "$G" \
  --ocean-reference /mnt/data2/00-Data/bathymetry/GEBCO/GEBCO_2024.nc \
  --strict "$MB/strict_primary_multibeam_cells.parquet" --swath-qc "$Q" \
  --r2-tracks "$O/sb_track_quality_global/track_quality.parquet" \
  --r3-tracks "$W/ncei/derived/sb_track_quality_global/track_quality.parquet" \
  --output "$O/coverage_20261127/r3_audit.json"
```

`ship-r3-pipeline-35c4f0e.service`（invocation `5dfcfef446db4757bd24d6c7eee80e3a`）在 swath 质控进程退出且产出 `run_parameters.json` 后执行构建。构建全部完成后，首个核对进程因 TVU 系数键名有误退出；改为调用质控使用的 `tvu` 函数，只重跑核对。最终提交的 `/opt/miniforge3/bin/python -m unittest discover _common/tests` 共 122 项通过。

## 导航排除前后的文件单元 TVU 质控

两张导航排除表逐键核对一致：91 个文件共 18,361 个文件格，逐格规则另排除 2,028 个文件格，合计 20,389 个。导航预排除只改变一个整文件的 TVU 处置集合：`A127L1L2/e4c0e96530641c0d` 原第一轮由 TVU 剔除，r3 改为由导航规则剔除。三轮 TVU 分别新剔除 1,445、11、2 个文件，无新增整文件 TVU 剔除。

| 数量 | 无导航预排除 | r3 | r3 − 对照 |
| --- | ---: | ---: | ---: |
| 进入 TVU 的文件格 | 38,442,499 | 38,422,110 | −20,389 |
| TVU 整文件剔除：文件数 | 1,459 | 1,458 | −1 |
| TVU 整文件剔除：文件格 | 105,634 | 105,056 | −578 |
| TVU 逐格剔除：文件格 | 239,722 | 239,426 | −296 |
| 保留文件格 | 38,097,143 | 38,077,628 | −19,515 |
| 保留航次格（两版均 2,000 航次） | 27,175,256 | 27,162,240 | −13,016 |
| 聚合后的地理格 | 19,821,341 | 19,808,874 | −12,467 |

| 留一残差样本 | 无导航预排除：NMAD / \|r\| P95 (m) | r3：NMAD / \|r\| P95 (m) |
| --- | ---: | ---: |
| 初始可比格 | 17.852 / 160.041 | 17.850 / 159.931 |
| 质控后保留的可比格，回取初始残差 | 16.508 / 100.250 | 16.507 / 100.250 |
| 质控后保留的可比格，重算残差 | 16.335 / 97.958 | 16.335 / 97.955 |

重算残差覆盖的文件格由 8,189,550 降为 8,189,522。导航排除减少 12,467 个聚合地理格，保留格的残差分布变化小于 0.004 m（NMAD 和 \|r\| P95）。

## 严格多波束与两源重叠

严格多波束共 21,654,024 个地理格，输出 `ncei/derived/validation_cells_1min_r3/strict_primary_multibeam_cells.parquet`。JAMSTEC 的 2,394,115 格与 r2 逐格核对，格键、深度、层级和权重完全相同。swath 与 JAMSTEC 重叠 550,466 格，swath 独有并作为主值的有 19,258,408 格。4,659 个旧 XYZ 严格格中 3,158 格已有 swath 主值，剩余 1,501 格保留。旧 XYZ 沿用已生效的 Trackline `quality-policy` 决策；swath 使用文件 TVU 质控和 A/B/C 分层，不套用旧 XYZ 分支的分类判据。

| 主值来源 | 高置信度 | 中置信度 | 低置信度 | 总计 |
| --- | ---: | ---: | ---: | ---: |
| JAMSTEC | 696,989 | 1,362,178 | 334,948 | 2,394,115 |
| NCEI swath | 3,858,630 | 13,469,609 | 1,930,169 | 19,258,408 |
| NCEI 旧 XYZ | 3 | 1,498 | 0 | 1,501 |

六区区域偏差表的 230 行与 r2 逐值相同。

同格差定义为 `NCEI swath − JAMSTEC`；以 JAMSTEC 深度 \(d\) 分档，容许差为 \(2\sqrt{2}\sqrt{1^2+(0.023d)^2}\) m。550,466 个同格中，15,114 格（2.746%）超过容许差；这些位置的 r3 主值仍是 JAMSTEC。

| JAMSTEC 深度 (m) | 同格数 | 中位差 (m) | NMAD (m) | \|差值\| P95 (m) | 超容许差格数 |
| --- | ---: | ---: | ---: | ---: | ---: |
| (0, 200] | 3,705 | −0.728 | 1.657 | 16.259 | 334 |
| (200, 1,000] | 11,104 | 0.025 | 13.082 | 131.768 | 2,336 |
| (1,000, 3,000] | 53,227 | 1.400 | 17.717 | 137.047 | 2,971 |
| >3,000 | 482,430 | 0.000 | 18.451 | 121.306 | 9,473 |
| 全部 | 550,466 | 0.00015 | 18.118 | 122.791 | 15,114 |

下表按航次覆盖的同格超差数排序；一个地理格可由多个航次支持。第三列复核该航次自己的深度是否也超差，不把共享格的超差直接归因于每个航次。

| 航次 | 覆盖的聚合超差格 | 该航次也超差的格 |
| --- | ---: | ---: |
| RR2204 | 4,340 | 4,303 |
| MV1305 | 1,127 | 169 |
| EW9907 | 714 | 713 |
| EW0202 | 583 | 557 |
| EW0201 | 566 | 566 |
| MGLN04MV | 479 | 475 |
| TN168 | 475 | 451 |
| MV1102 | 420 | 375 |
| RR1412 | 408 | 324 |
| MV1205 | 400 | 369 |

## 全球单波束处置

全球至少有一格多波束参照的航线从 1,647 增至 5,093，同格航线格从 718,179 增至 5,912,688。偏差估计判为可施加改正的航线从 83 增至 173；结合交叉点与既有局部验证后，最终 `correct` 从 32 增至 84。新最终层 `ncei/derived/singlebeam/file_cells_1min_final_r3/` 写出 5,365 个文件、17,294,849 个航线格，保留拒收航线供审计。

| r2 \ r3 | keep | correct | reject |
| --- | ---: | ---: | ---: |
| keep | 4,710 | 53 | 27 |
| correct | 19 | 11 | 2 |
| reject | 43 | 20 | 648 |

5,533 条航线中，三类处置改变 164 条；按五种原始枚举比较改变 216 条。`keep` 包含 `keep_raw`、`revert_to_raw`、`flag_large_unapplied_bias`。r2 接受航线的 282 个非正深度航线格在 r3 中有 145 个恢复为正且航线获接受，36 个随航线拒收，101 个仍非正。r3 的接受航线共有 569 个非正深度航线格，来自 9 条航线，最小 −203.61745 m。全球格合并不使用这些航线格。

## 全球格

`ncei/derived/global_grid_1min_r3/` 共 30,907,171 格，分 18 个 10° 纬度带。单波束有 13,420,535 个合格地理格；4,167,388 格已有多波束，单波束中位数保留作旁证。

| `source_layer` | `source_provider` | 主值格数 |
| --- | --- | ---: |
| `multibeam_strict` | `jamstec` | 2,394,115 |
| `multibeam_strict` | `ncei_swath` | 19,258,408 |
| `multibeam_strict` | `ncei_multibeam` | 1,501 |
| `singlebeam_final` | `ncei_singlebeam` | 9,253,147 |

`_diagnostics/rejected_sb_cells.parquet` 记录 569 个 `nonpositive_final_depth` 航线格。北极合法格 `1min_10799_13800` 的主值是 swath 的 4,234.20495 m，单波束诊断值为 4,183 m。`product_manifest.json` 的轮次为 `_r3`，覆盖全部 5,366 个直接输入的 SHA-256；严格多波束输入摘要与严格多波束产品清单一致，18 个分区的行数与 Parquet 元数据一致。

第一版候选相对 r2 新增 15,693,618 格，消失 31,676 格，净增 15,661,942 格。消失的格中，31,354 格只剩拒收航线，321 格仍有接受航线，其深度均非正，1 格为北极越界键迁入合法格。两版共有 15,213,553 格，主水深变化 3,854,435 格；3,636,435 格从单波束主值变为多波束。r2 的 163 个非正深度主值格中，89 格保留为正深度单波束，14 格由多波束替代，60 格不再出现。r3 全表分箱越界、主深度非正或非有限、地理格重复均为 0；≤200 m 主值格全部标注垂直基准未统一。

| 共有格深度差（r3 − r2） | 格数 | 中位数 (m) | NMAD (m) | P05 / P95 (m) | \|差值\| P95 (m) |
| --- | ---: | ---: | ---: | ---: | ---: |
| 全部 | 15,213,553 | 0.00 | 0.00 | −16.67 / 47.00 | 76.00 |
| 非零差 | 3,854,435 | 6.10 | 29.80 | −98.60 / 178.46 | 242.02 |

沿用 `coverage_union.py`：GEBCO_2024 15″ 子格 16 个中至少 8 个高程 <0 时，记为一个 1′ 海洋格；共 154,024,325 个，格面积合计 362,054,563 km²。面积按格界纬度的正弦差加权。面积比例是占据格面积比例，不是声束测绘面积比例。

| 主值层 | 占据海洋格 | 格数比例 | 占据面积 (km²) | 面积比例 |
| --- | ---: | ---: | ---: | ---: |
| r2 | 15,236,206 | 9.892% | 41,033,359 | 11.333% |
| r3 | 30,891,410 | 20.056% | 80,227,660 | 22.159% |
| r3 严格多波束 | 21,647,209 | 14.054% | 55,839,658 | 15.423% |

海洋格净增加 15,655,204 个，格数比例增加 10.164 个百分点，面积比例增加 10.826 个百分点。全量统计和五类航线转移矩阵见 `ncei/derived/coverage_20261127/r3_audit.json`。`data2` 剩余约 3.8 TiB，高于 300 GB 停止线。未覆盖旧产品，未更新下游规范，未通知下游。

## r3 产物归档与校验和

下列路径均相对于主仓库 `ncei/derived/`。复制后逐文件核对来源和副本的 SHA-256，再更新清单。未重算数据、改变处置规则或覆盖 r2。

| 固定提交工作树 | 已由主仓库保存的内容 |
| --- | --- |
| `ship_r3_build_35c4f0e` | `singlebeam/file_cells_1min_r3/` 与 `singlebeam/file_cells_1min_adjusted_r3/` 各 5,365 个文件，前者含北极格修正后的 `sub6672c__xyz.parquet`。`sb_track_bias_global_r3/` 含偏差表和清单；`sb_track_quality_global_r3/` 含航线处置表、六区对照表和清单，`reports/` 含两份运行报告。`sb_track_quality_1min_r3/` 含 6 张区域处置表；`sb_track_bias_1min_r3/` 含 1 张区域偏差表、30 张控制表和冻结配置副本。航线来源清单、原始单波束点、交叉点、r3 严格多波束、最终单波束和全球格已在主仓库。 |
| `ship_r3_qc_6ff8ec1` | `swath_qc_20261120_file_r3/` 保存质控产物和与构建时相同的 `cross_cruise_qc.json`；`coverage_20261127/r3_swath_qc.log` 保存日志。 |
| `ship_r3_audit_5a680c7` | `coverage_20261127/r3_audit.json` 和 `coverage_20261127/r3_audit.log` 自运行时即保存在主仓库；工作树没有独有的核对数据。 |

单波束偏差清单记录 5,367 项输入及 5,366 项输出哈希；处置表和最终格共用同一份清单，记录 10,747 项输入及 5,374 项输出哈希。全球格清单补记 18 个纬带分区和 1 个诊断表的 `output_sha256`，5,366 项输入哈希与原记录一致。swath 质控参数记录补记配置、JAMSTEC 参照、来源台账、导航排除表及 `combined_cells_1min.parquet` 的哈希；`file_cells_input_sha256.tsv` 逐文件记录 653,152 个上游文件格分区，与 `files.parquet` 的分区路径完全一致。严格多波束清单仍核对构建时参数的原始字节，路径改指 `swath_qc_20261120_file_r3/run_parameters_at_build.json`；现行参数记录为 `run_parameters.json`。

代码提交 `62360c8` 使 `global-disposition` 从独立工作树执行时默认读写主仓库轮次目录，`global-grid` 解析产品链接并拒绝只存在于临时工作树的路径。两者均记录实际执行的代码提交及输入、输出哈希。`/opt/miniforge3/bin/python -m unittest discover _common/tests` 共 127 项通过。三棵工作树均保留，是否删除由主代理决定。

## 排除 RR2204 与调整单波束拒收顺序后的重建

按 2026-11-28 决定，RR2204 的 EM124 原生 KMALL 中部分声束拾取较晚回波，测深偏深 1–3 km，证据见 `rr2204_diagnosis.md`。`ncei/derived/swath_qc_20261120_file/diagnostics/r3_cruise_excluded.tsv` 列全航次 981 个文件，其中 980 个有文件格，合计 111,534 条文件格。以 `late_return_bottom_detection` 为理由，与原导航排除在留一参照计算前生效。文件 TVU 参数不变，JAMSTEC 仍只作旁证。

单波束先判交叉点超限拒收，再判 `flag_large_unapplied_bias`。全球处置以至少 10 个交叉点且改正后绝对差与逐事件阈值之比的中位数大于 1 为拒收条件；已拒收的航线不因六区个案处置恢复。`flag_large_unapplied_bias` 仅用于交叉点未超限、偏差未施加的航线。重算区域质量、全球偏差和处置，复用交叉点几何及 NC 时标；最终格按新处置重新合并。

第一版候选的十个 `_r3` 目录整体移至 `/mnt/data3/ship_archive/r3_candidate_20261127/`，保留原目录层次，`audit/` 存首版日志及核对。首版清单所列 10,761 项输出的归档副本均通过 SHA-256 核对；核对时把清单原路径的 `ncei/derived/` 前缀换成归档根。新版仍写入主仓库 `_r3` 目录。北极改键后的原始单波束文件格从归档复制到新版输入；5,365 个文件与首版偏差清单逐一核对 SHA-256 一致。未移动 r2 或删除工作树。

固定提交 `45a2f97269a1cb0395c81246120a021c83a95aca`，主机 `Precision-7920-Tower`，工作树 `/mnt/data2/00-Data/ship_r3_rebuild_45a2f97`。执行脚本与日志为 `ncei/derived/coverage_20261127/r3_rebuild_45a2f97.sh`、`ncei/derived/coverage_20261127/r3_rebuild_45a2f97.log`；命令为 `/bin/bash "$O/coverage_20261127/r3_rebuild_45a2f97.sh" "$D" /mnt/data3/ship_archive/r3_candidate_20261127`。顺序为文件 TVU 质控、严格多波束、区域质量、全球偏差和处置、全球格、覆盖率与逐格核对。重建服务为 `ship-r3-rebuild-45a2f97.service`（invocation `332ddd4dcaf74112b7d5b3b1afa7f8d1`）；候选对照脚本与日志为 `r3_check_45a2f97.py`、`r3_check_45a2f97.log`，同在 `coverage_20261127/`。129 项单测通过。

### 文件 TVU 质控

| 指标 | 首版候选 | 新版 |
| --- | ---: | ---: |
| 导航整文件排除 | 91 | 91 |
| RR2204 整文件排除（台账） | 0 | 981 |
| TVU 整文件排除 | 1,458 | 1,441 |
| 整文件排除合计（仅有文件格） | 1,549 | 2,512 |
| 保留文件格 | 38,077,628 | 37,971,720 |
| 保留航次格 | 27,162,240 | 27,084,811 |
| swath 合并地理格 | 19,808,874 | 19,779,677 |

RR2204 台账中有 1 个文件本来没有文件格；计入该文件的新版整文件排除合计为 2,513。新版 TVU 剔除文件全在首版的 TVU 剔除名单内。首版多出的 17 个文件中，8 个转为随 RR2204 整航次排除，9 个其他航次文件不再被 TVU 剔除。

### 航线处置

| 首版候选 → 新版 | `keep_raw` | `revert_to_raw` | `flag_large_unapplied_bias` | `correct` | `reject` |
| --- | ---: | ---: | ---: | ---: | ---: |
| `keep_raw` | 4,718 | 0 | 0 | 0 | 0 |
| `revert_to_raw` | 0 | 33 | 0 | 0 | 0 |
| `flag_large_unapplied_bias` | 0 | 0 | 2 | 0 | 19 |
| `correct` | 0 | 0 | 0 | 84 | 0 |
| `reject` | 0 | 0 | 0 | 0 | 677 |

5,533 条航线中仅指定的 19 条由 `flag_large_unapplied_bias` 转为 `reject`，包括 `02580`、`ra188-16`。`elt18`、`elt19` 仍为 `flag_large_unapplied_bias`，交叉点绝对差与阈值之比分别为 0.6612、0.9921（中位数）。没有交叉点达到 10 个且该比值大于 1 的航线进入接受层。

### RR2204 地理格

新版质控动作表没有 RR2204，保留航次格目录没有 `RR2204.parquet`。新版严格多波束只从这次 QC 合并格读取 NCEI swath，旧 XYZ 来源也没有该航次；全球格从新版严格多波束读取主值及 swath 旁证，RR2204 在两层的贡献均为 0。

| 格号 | 首版深度（NCEI swath，m） | 新版深度（NCEI 单波束，m） | 新版支持航线数 |
| --- | ---: | ---: | ---: |
| `1min_7194_19034` | 5,632.24585 | 4,470.5 | 4 |
| `1min_7212_18893` | 6,944.67920 | 4,674.0 | 3 |

JAMSTEC 与 swath 同格从 550,466 降至 539,439，超出 \(2\sqrt{2}\,\mathrm{TVU}(d)\) 的格从 15,114 降至 11,117。新版 `swath − JAMSTEC` 全深度中位差为 −0.00005 m，NMAD 17.717 m，绝对差 P95 为 108.301 m；分档与航次前十见 `ncei/derived/coverage_20261127/r3_rebuild_audit.json`。JAMSTEC 仍优先作为主值。

### 全球格和海洋覆盖率

| 主值层与来源 | 首版候选 | 新版 | 变化 |
| --- | ---: | ---: | ---: |
| `multibeam_strict`（合计） | 21,654,024 | 21,635,854 | −18,170 |
| `jamstec` | 2,394,115 | 2,394,115 | 0 |
| `ncei_swath` | 19,258,408 | 19,240,238 | −18,170 |
| `ncei_multibeam`（旧 XYZ） | 1,501 | 1,501 | 0 |
| `singlebeam_final` / `ncei_singlebeam` | 9,253,147 | 9,240,577 | −12,570 |
| 全球合计 | 30,907,171 | 30,876,431 | −30,740 |

以同一 GEBCO_2024 海洋掩膜及格面积计算：

| 轮次 | 占据海洋格 | 格数比例 | 占据面积 (km²) | 面积比例 |
| --- | ---: | ---: | ---: | ---: |
| r2 | 15,236,206 | 9.89208% | 41,033,359 | 11.33347% |
| 首版候选 | 30,891,410 | 20.05619% | 80,227,660 | 22.15900% |
| 新版 | 30,861,187 | 20.03657% | 80,142,616 | 22.13551% |

新版比首版少 30,223 个海洋格，格数比例下降 0.01962 个百分点，面积比例下降 0.02349 个百分点。新版比 r2 新增 15,662,878 格；共有 15,213,553 格，其中 3,848,147 格的主深度有变化，非零差的中位数为 +6.10 m，NMAD 为 29.75 m，绝对差 P95 为 238.90 m。

相对首版，新增 472 格，消失 31,212 格。消失格中，16,041 格原由 RR2204 独自提供多波束主值，15,171 格原由现在拒收的单波束航线提供；另有 2,681 格从多波束主值转为单波束，80 格反向转为多波束。两版共有 30,875,959 格，50,861 格主深度变化。

相对 r2 消失的 31,676 格与首版相同，归因为：31,354 格的所有航线均被拒收；321 格仍有接受航线，其深度均非正；1 格是越界的北极旧键 `1min_10800_13800`，迁入合法键 `1min_10799_13800`。这 31,676 格在 r2 均为单波束主值。

### 完整性与溯源

越界格、非正或非有限主深度格、重复地理格均为 0。全球格清单的轮次为 `_r3`，包含 5,366 个直接输入与 19 个输出（18 个纬带分区和 1 个诊断表）的 SHA-256。QC、严格多波束、全球偏差、航线处置与全球格清单均记录 `45a2f97269a1cb0395c81246120a021c83a95aca`，路径均为主仓库路径。五份清单合并去重后的 16,157 项输入与输出 SHA-256 逐项匹配，含 QC 的 `combined_cells_1min.parquet` 与上游 653,152 个文件格分区的哈希索引。新版严格多波束的 QC 输入、全球格的多波束输入，分别与上一级输出哈希一致。

两项服务均以状态码 0 退出。逐格、海洋掩膜、深度分档与航线处置核对见 `ncei/derived/coverage_20261127/r3_rebuild_audit.json`、`ncei/derived/coverage_20261127/r3_candidate_comparison_45a2f97.json`。

## 正式化与清理（2026-11-28）

本地正式产品为 `45a2f97` 构建的 `_r3`。按下游规范的分区读法取得 18 个纬带、30,876,431 行和预期的来源列。构建提交与正式化文档提交分开；不变更产品字节，不推送或通知下游。

**工作树报告。** `reports/candidate_35c4f0e/` 原样保存首版候选的两份 Step 10 报告，逐文件与 data3 候选归档相同。`reports/final_45a2f97/` 保存重建工作树的六区报告和正式产品目录生成的全球报告。前者与产品目录的六区副本相同。首版全球 677 条拒收、21 条标记，正式版为 696 条拒收、2 条标记；不用首版报告覆盖正式版，也不改写 `ncei/docs/` 的 r2 历史报告。

重建六区报告有一处内部冲突：规则说明和 `Named tracks` 后的文字仍描述旧顺序，表格已经更新。原件保留，不拼接两份报告。核对 `sb_track_quality_1min_r3/track_quality_lon021_lat010.parquet` 与 `sb_track_quality_global_r3/track_quality.parquet`：`elt18`、`elt19` 在该区域表均为 `reject`，全球表均为 `flag_large_unapplied_bias`。全球产品按全球表取数。

**四棵固定工作树已移除。** 对照 `4905aaf` 中的原件后，只还原三份已保存的工作树改动。首版构建树另有 5,406 个数据文件与 data3 归档逐字节相同；与归档整理版不同的两份原始清单和两次交叉点跳过日志保存到主仓库 `ncei/derived/coverage_20261127/worktree_records/`。逐树检查固定提交和 `git status --porcelain -uall` 为空，再用不带 `--force` 的 `git worktree remove` 移除 `ship_r3_qc_6ff8ec1`、`ship_r3_build_35c4f0e`、`ship_r3_audit_5a680c7`、`ship_r3_rebuild_45a2f97`。四树移除前合计占用 1,017,692,160 字节；移除前后 data2 可用空间差为 +1,018,150,912 字节。主仓库、试点工作树和三棵 `ship_swath_rebuild_*` 工作树仍登记在册。

**航次暂存目录。** 主线 `ncei.swath` 以 raw 和 `extraction_manifest.parquet` 识别源文件。新输出目录的 `pipeline.prepare_run` 会无条件调用 `exclusions.write_sensitivity`：它从 `_runs` 的诊断表取 11 个文件键，再读 `HNRO14RR/_staging` 生成敏感性声束表。完整保留该航次暂存目录（146 个文件，623,140,864 字节占用）。其余 93 个航次的 `_staging` 含 25,690 个普通 Parquet 文件，无硬链接共享，移除后 data2 可用字节从 4,146,390,220,800 增至 4,744,256,344,064，释放 **597,866,123,264 字节**。213 个航次提取清单、56 个同级 `file_cells_1min*` 条目及 `_runs` 保留；未动原始文件、r2、正式产品或首版归档。
