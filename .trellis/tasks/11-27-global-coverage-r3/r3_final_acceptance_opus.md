# r3 最终验收（Opus，2026-11-28）

## 结论

verdict = **可交付**（候选可正式化）。尚未推送、未更新下游规范、未通知下游；通知须用户另行确认。

对象：`ncei/derived/global_grid_1min_r3/` 及其上游 `_r3` 产物，代码提交 `45a2f97269a1cb0395c81246120a021c83a95aca`。

## 核验摘要

依据 `r3_build.md` 末节、`r3_rebuild_audit.json`、`r3_candidate_comparison_45a2f97.json`、重建日志，以及本次对全球格和三份清单的只读读取。

| Gemini 阻塞项 | 现状 | 证据 |
| --- | --- | --- |
| 1. `flag_large_unapplied_bias` 先于 `reject`，19 条超限航线入格 | 已修复 | `ncei/trackline/disposition.py` 的 `crossover_disposition_rules` 首条为 `reject`；19 条指定航线全部为 `reject`，`elt18`、`elt19` 保留为 flag（比值 0.6612、0.9921）；首版相对新版消失格中 15,171 格归因于这些拒收航线，与 Gemini 量化一致 |
| 2. 清单缺提交与哈希、路径指向临时工作树 | 已修复 | 全球格、最终单波束、swath 质控三份清单均记 `45a2f97…`，含 `ship_r3_` 的路径 0 处；全球格清单有 `input_sha256` 与 `output_sha256`；`r3_check_45a2f97.log` 记 16,157 项 SHA-256 全部匹配 |
| 3. `vertical_datum_unharmonized` 语义与文档不符 | 已统一为元数据驱动并写入 README 与构建记录 | `ncei/swath/qc_products.py` 取 `is_shallow` 或任一 `DATUM_FIELDS`（潮汐基准未知、未记录、缺处理元数据）；`ncei/trackline/README.md` 与 `r3_build.md` 方法节的表述与此一致 |

全球格实测 30,876,431 行：`jamstec` 2,394,115、`ncei_swath` 19,240,238、`ncei_multibeam` 1,501、`ncei_singlebeam` 9,240,577，与构建记录一致。GEBCO 海洋格占据率 20.03657%，面积比例 22.13551%。越界、非正或非有限主深度、重复格均为 0。RR2204 保留航次文件 0，首版由其独占的 16,041 格已移除。r2 目录未改动。重建与核对服务均以 0 退出。

## 剩余风险

1. **swath 深水格的垂直基准标记全为 True。** 深于 200 m 的 18,791,605 个 swath 主值格全部为 `True`，原因是参与文件的潮汐基准或处理元数据均缺失；其他三源深水格全为 `False`。下游若按 `vertical_datum_unharmonized == False` 过滤，会丢掉全部深水 swath。必须在下游规范里写明该列按来源的含义。
2. **下游规范仍是 r2 版。** `docs/数据产品规范与下游接入.md` 第 2 节的路径、输入和列表只描述 r2，没有 `source_provider`、`ncei_swath_median_depth_m`、`n_cruises_ncei_swath`、`vertical_datum_unharmonized`、`_diagnostics/` 以及目录读取方式（根目录 `product_manifest.json` 导致整目录读取报错，应读 `lat_band_10deg=*/part-*.parquet`）。
3. **其他航次仍有同格超差。** JAMSTEC × swath 同格超 \(2\sqrt{2}\,\mathrm{TVU}\) 的格为 11,117，前列为 EW9907（922 格航次自身超差）、EW0201、EW0202、MGLN04MV、TN168。同格处主值为 JAMSTEC；这些航次在 JAMSTEC 区外的独有 swath 格未经外部参照复核，属已知限制，留给后续 swath 质控。
4. **`elt18`、`elt19` 以原始深度入格**，全球格中无处置列可区分；按规则设计保留，规模约 1.1 万格。
5. **任务记录未入库。** `.trellis/tasks/11-27-global-coverage-r3/` 整个目录未跟踪，`11-20-swath-standard-qc` 有未提交改动；复现 r3 数字所需的说明目前只在工作区。

## 建议的正式化步骤

1. 更新 `docs/数据产品规范与下游接入.md`：第 2 节加入 r3 路径、输入（`validation_cells_1min_r3`、`file_cells_1min_final_r3`）、新增列与 `vertical_datum_unharmonized` 按来源的含义、`_diagnostics/` 和推荐读取方式；单波束最终层指向 `_r3`。
2. 提交任务记录与规范改动，与现有 6 个提交一起推送到 origin（需用户确认推送）。
3. 由用户决定是否删除四棵固定提交工作树（`ship_r3_qc_6ff8ec1`、`ship_r3_build_35c4f0e`、`ship_r3_audit_5a680c7`、`ship_r3_rebuild_45a2f97`）；产物和清单已不依赖它们。
4. 用户确认后通知下游，通知中给出轮次 `_r3`、全球格清单的 SHA-256 与第 1 项风险的过滤说明。
