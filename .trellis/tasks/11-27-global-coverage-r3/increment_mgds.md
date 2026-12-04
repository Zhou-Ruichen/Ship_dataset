# GMRT 多波束调查可从 MGDS 补 755,724 个海洋格

2026-12-04。**复核 238 个调查，235 个属于本次目标。207 个有 MGDS 匿名文件清单，共 60,447 件、1.244 TB。** 其中 195 个在扣除正式 r3、NCEI 两批、PANGAEA 和 SISMER 后仍有净增，合计 1.165 TB。按边际格/GB 选取 193 个调查、1.165 TB 即覆盖这批的并集，**755,724 个 1′ 海洋格（+0.4907 个百分点）**。

原先在 NCEI 快照匹配到调查号但无文件的 31 个调查中，3 个已核实公开。`FKt240224` 和 `NBP1208` 已列入实际 3 TB 批，扣除两批后净增为零。`RR2305` 的 NCEI 目录现有 216 件 KMALL，列示约 6.842 GB，条带还有 372 个净增格。三项保留在审查表。 [RR2305 公开文件目录](https://data.ngdc.noaa.gov/platforms/ocean/ships/roger_revelle/RR2305/multibeam/level_00/RR2305_RAW_EM124/)

**建议首批取现行解码器可读的前 10 个调查。** 目录体量 16.504 GB，GMRT 条带净增 275,048 格（+0.1786 个百分点）。前五项依次为 `VANC07MV`、`IN2016_V01`、`IN2023_V01`、`KM0911` 和 `SO259-3`，共 8.373 GB、208,051 格。两条 `IN` 调查为 CC BY 4.0 的 GSF，合计 6.138 GB，按首批排位共增加 163,271 格。其余首批调查的许可见排序表。

| 贪心前缀 | 调查 | GB | 条带净增格 / 百分点 | ×0.932 格 / 百分点 | ×0.216 格 / 百分点 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 首批，现行解码支持 | 10 | 16.504 | 275,048 / 0.1786 | 256,345 / 0.1664 | 59,410 / 0.0386 |
| 扩至 20 个 | 20 | 35.562 | 329,935 / 0.2142 | 307,499 / 0.1996 | 71,266 / 0.0463 |
| 扩至 30 个 | 30 | 97.733 | 446,579 / 0.2899 | 416,212 / 0.2702 | 96,461 / 0.0626 |
| 现行解码支持的完整前缀 | 168 | 1,149.676 | 729,034 / 0.4733 | 679,460 / 0.4411 | 157,471 / 0.1022 |
| 全格式完整前缀 | 193 | 1,165.096 | 755,724 / 0.4907 | 704,335 / 0.4573 | 163,236 / 0.1060 |

0.932 来自 NCEI 20 航次试点，0.216 来自 PANGAEA `M68/2` 同文件比较。两列分别把条带净增乘以对应比例，代表两档情景。各航次的解码、质控和实际入格率仍待测。 [试点报告](pilot_20261127.md)

## 未发布调查和其他来源

- 28 个 Fugro 调查的 MGDS 数据集均标 `released=false`。文件元数据列示 952 件、110.727 GB，MGDS 公开搜索无同号测深数据集，NCEI 对应调查目录均返回 404。它们的条带在扣除 r3、两批 NCEI、PANGAEA 和 SISMER 后并集为 38,191 格。DataCite 命中的三份 NOAA 声呐记录为水柱数据。所列测深文件需由存档方或提供方放行。逐调查入口在 `mgds_alternatives.tsv`。 [MGDS 公开数据搜索接口](https://www.marine-geo.org/tools/new_search/searchinfo.php)
- PANGAEA 已登记的同调查 DOI 和新查到的 `SO259/2`、`SO259/3` 航渡条目列在替代来源表。两条航渡的列表分别给出 150 件、5.932 GB 和 281 件、11.836 GB，文件名缺明确的解码后缀。MGDS `SO259-3` 的 285 件 GSF 合计 1.265 GB，进入首批。 [SO259/2 航渡](https://doi.org/10.1594/PANGAEA.892784) [SO259/3 航渡](https://doi.org/10.1594/PANGAEA.892785)
- `IN2016_V01` 和 `IN2023_V01` 同时有 CSIRO/AusSeabed 格网产品。`FK200930` 和 `FK210409` 可追到 Geoscience Australia 和 R2R 数据集。BODC 同号条目是航次报告。各调查按与 GMRT 条带对应的 MGDS 测深文件计价，替代来源不重复累加。 [IN2016_V01](https://doi.org/10.25919/jw5f-ad35) [IN2023_V01](https://doi.org/10.25919/gtnf-mj45) [FK200930](https://doi.org/10.26186/149720) [FK210409](https://doi.org/10.26186/145473)
- SISMER 原始与处理后足迹在本次目标内合计重叠 **119,961 个尚缺海洋格**（相对 r3、NCEI 两批和 PANGAEA）。已从所有排序扣除，逐调查列在 `sismer_overlap`。例如 `PP0722T` 的 7,064 个剩余条带格全部落在 SISMER 足迹内。SISMER 文件另走申请，非 NCEI 来源报告记录了流程。 [SISMER 目录与申请口径](increment_nonncei.md)

## 解码与计价

现行流程可直接识别主要的 GSF（MB121），以及列表中 MB32、41、57、59、94、261 和 `.rec`。净增为正的公开调查另有 16 个需要增加 MB14、MB54 或 MB71 支持，4 个需要把 `.m41`、`.m15`、`.a00/.a01/.r00/.r01` 映射到现有 MB41 或 MB15。清单还见到 MB88，所在调查扣除 SISMER 后净增为零。全格式与现行解码前缀的覆盖差为 26,690 格，包含暂缓的 NCEI 同航次。可以先验证 MB71，`SO98-2` 单调查即有 11,785 个独立净增格。 [现行 swath 解码说明](../../../ncei/swath/README.md)

文件数、字节和许可取 MGDS 数据集的 XML 文件列表。`data_file_size` 是目录中的存储字节，和网页显示的解压尺寸不同。格式以文件名和元数据的 MB 格式号核对。匿名状态要求数据集发布、文件标 `PUBLIC` 且列表完整。通过表内 `dataset_url` 打开 **Data Files** 后选择 **Download Selected File(s)**。源元数据保留逐文件 UID。此次只查元数据和文件列表，测深文件下载量为 0。 [MGDS Web Services](https://www.marine-geo.org/tools/web_services.php) [JC228 逐文件 XML 示例](https://www.marine-geo.org/services/xml/datafileservice.php?data_set_uid=32547)

## 净增格怎么计算

1. 沿用 1,638 个 GMRT 条带要素的 NCEI 匹配定义。222 个未匹配要素对应 207 个调查；NCEI 目录无文件或既有公开树核查找不到文件的匹配组对应 32 个要素、31 个调查。对每个要素用 `ENTRY_ID` 和 `SURVEY_ID` 找回具体 MGDS 数据集，共核对 254 个数据集。一个调查有多套声呐时，合并它们的条带和文件计价。未匹配标记沿用初筛，另列补查出的 NCEI 航次别名、已下载文件和实际队列命中。 [原 GMRT 和 NCEI 缺口分析](increment_ncei_gmrt.md)
2. 将条带按任意触及栅格化为 1′ 经纬网。海洋格为 GEBCO_2024 高程小于 0 的 15″ 子格 ≥8/16，分母 154,024,325。正式 r3 Parquet 占据 30,861,187 个海洋格。局部栅格化和原全图栅格化比对，222 个要素并集只差一格，位于 `KN182-12` 条带边缘。
3. 用实际清单中的 234 个 3 TB 批调查和 175 个 3→6 TB 批调查，按 `increment_survey_cells/` 的中央情景足迹重合并，减去与 r3 重叠后共扣 1,490,376 格。`AT11L14` 使用同一 NCEI 文件集的 `AT11L12` 足迹。`increment_ncei_masks.npz` 保留早期预算前缀，5 TB 位图含实际两批以外的 1,180,308 格。PANGAEA 用 `nonncei_footprints_1min.npz` 的 `pangaea_seg`，对应有逐文件导航的开放 DOI；再扣 SISMER 的 `sismer_raw ∪ sismer_gm`。
4. 逐调查独立净增是条带扣除以上掩膜的剩余格。按单位目录字节的边际格数选取下一调查，每步扣除已选调查再计算比值。`anonymous_sized` 含所有已发布、体量已知的正收益格式。`supported_unqueued` 限制为现行格式全支持，并暂缓与 NCEI 下载队列同号或同别名的调查。两条排序各自去重，已下载 NCEI 原始文件的别名和数量随逐调查表保留。

## 文件和复算

`ncei/derived/coverage_20261127/mgds_inventory/` 中：

- `mgds_surveys.tsv` 逐调查记录 GMRT 要素、文件清单、格式、字节、许可、NCEI 别名、替代来源、独立净增及 SISMER 重叠。
- `mgds_greedy.tsv` 为两条逐步边际排序，`mgds_alternatives.tsv` 为逐来源记录。`mgds_metadata.json.gz` 和 `alternative_metadata.json` 保留用于复算的来源元数据。
- `mgds_net_masks.npz` 含全审查集、本次目标、匿名可取、贪心前缀、SISMER 重叠及扣除参考位图。各键形状为 `(10800, 2700)`，与 `occupancy_1min.npz` 一致，纬度自南向北，经度按 `np.unpackbits(mask, axis=1)` 从西向东展开。`summary.json` 列并集格数和参考口径。

从仓库根离线复算。PANGAEA 文件元数据取 `/mnt/data3/ship_raw/pilot_20261127/pangaea_format_files.parquet`。两批清单取 data5 同项目 `_work/` 下 `r3_ncei_3tb_20261129/catalog.tsv` 和 `r3_ncei_3to6tb_20261201/catalog.tsv`。

```bash
python -m ncei.derived.coverage_20261127.mgds_inventory.generate
```

如需更新目录快照，可先运行下面两条元数据命令。两条命令均按请求启动间隔 ≥1 s 获取元数据。

```bash
python -m ncei.derived.coverage_20261127.mgds_inventory.catalog --refresh
python -m ncei.derived.coverage_20261127.mgds_inventory.alternatives
```
