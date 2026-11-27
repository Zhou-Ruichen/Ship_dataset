# 非 NCEI 公开来源的 1′ 净新增估计（线 C）

日期：2026-11-27。分母：海洋近似格 154,024,325（GEBCO_2024 15″ 高程 <0 子格 ≥8/16，`coverage_union.py` 口径）。已持有 = r2 ∪ swath20261120（30,896,124 格）。净新增 = 来源足迹 ∧ ¬已持有 ∧ 海洋掩膜。

## 一、总表

| 来源 | 层/入口 | 几何 | 净新增海洋格 | 占海洋格 | 匿名下载 | 体量 | 许可 |
| --- | --- | --- | ---: | ---: | --- | --- | --- |
| IFREMER/SISMER | WFS `CAMPAGNES_BATHY_SISMER`（原始多波束） | 逐文件航迹（1,413 文件 / 850 航次） | 8,955,686 | 5.814% | 半匿名：WFS/目录匿名，文件走购物车+表单+验证码；抽样条目均标 "Accès protégé" | 无逐件枚举；31 件抽样中位 541 MB、均值 2.17 GB，全层量级 0.8–3 TB | etalab 开放许可（公开部分）；受限文件按 SISMER 条件申请 |
| IFREMER/SISMER | WFS `CAMPAGNES_BATHY_TRAITEE_GM`（处理后） | 逐文件航迹（10,707 文件 / 261 航次） | 2,226,067 | 1.445% | 同上 | 同上（与原始层 231/261 航次重叠） | 同上 |
| AWI/PANGAEA | DataCite 查询 raw multibeam（428 DOI） | 352 DOI 逐文件起止坐标（199,862 文件）；76 DOI 仅 bbox | 8,197,339 | 5.322% | 375 DOI 开放（textfile+文件直链，无登录）；44 DOI HTTP 401（禁运，如 SO320/2 至 2030-06-30） | 347 DOI 逐件字节合计 14.12 TB（230,262 文件）+ 17,382 件未标大小 ≈1.07 TB，开放部分合计 ≈15.2 TB | CC-BY-4.0（378）、CC-BY-NC-4.0（3）、47 条带受限标注 |
| Shom | INSPIRE WFS `LEVES_BATHY_*` | 调查多边形（2,024 个，479 个含多波束） | 1,280,228（全部）／485,790（仅多波束） | 0.831%／0.315% | 多边形与元数据匿名；点云经 diffusion.shom.fr 购物车（需账户），entrepot.data.shom.fr 匿名 403 | 11.80 G 声呐点（多波束 8.86 G、LiDAR 等 2.81 G）；字节量未知 | etalab 2.0（按产品核对） |
| MGDS/IEDA | marine-geo.org DOI | 逐 DOI 页面（GSF 处理数据） | 未枚举；与 GMRT/NCEI 高度重叠，不计入净新增 | — | 逐 DOI 可下载 | 逐航次 GB 级 | CC-BY-NC-SA 4.0（样本） |
| LINZ | 层 53388/53409 索引 | 调查多边形 | 未栅格化（几何需免费 LDS API key，注册制） | — | 否：索引 CC-BY 4.0；测深数据邮件申请（id/chart_no/serial_no） | 未知 | 索引 CC-BY 4.0 |
| KOPRI/KPDC | KPDC 数据集页 | 元数据页 | 只登记，不计入 | — | 否（Request required） | ARA08C 60.8 `Gb`、ARA16B 140.6 `Gb`（门户单位原样） | 申请制 |

合计（SISMER 原始+处理后 ∪ PANGAEA ∪ Shom 全部调查）：**16,484,424 格，10.702%**；仅原始多波束口径（SISMER + PANGAEA + Shom 多波束调查）：**16,155,232 格，10.489%**。源间重叠（净新增口径）：SISMER∩PANGAEA 1,210,237 格，SISMER∩Shom 647,073 格，PANGAEA∩Shom 233,364 格。JAMSTEC 已持有不查；KOPRI/LINZ 只登记。

## 二、方法与数据

- 占据位图与海洋掩膜沿用 `coverage_20261127`（`occupancy_1min.npz`、`coverage_union.py`）；栅格化脚本 `nonncei_scripts/rasterize.py`，几何与位图在 `nonncei_geometries/`（`nonncei_footprints_1min.npz` 键 `sismer_raw/sismer_gm/pangaea_seg/shom_poly/shom_mb_only/nonncei_union/nonncei_netnew`，经向 packbits）。
- SISMER：WFS 2.0 `GetFeature` 全量分页（`startIndex`，JSON 输出）。`CAMPAGNES_BATHY_SISMER` 含 850 航次、1,413 个原始多波束文件（NetCDF CF `.mbg`、xsf、少量 `.s7k`），船队含 L'Atalante、Pourquoi pas ?、Marion Dufresne 等 21 艘，含少量外籍船（Melville、Polarstern、Sonne、Kaiyo 等 9 件文件）。`TRAITEE_GM` 为处理后层，261 航次中 231 与原始层同航次；`TRAITEE_DYNECO` 仅 4 件可忽略。下载路径：`campagnes.flotteoceanographique.fr` 购物车（`loadfiles`→`exportform`→`download`），需姓名/邮箱/机构/用途表单与图形验证码；抽样的 31+25 个文件条目全部标注 "Accès protégé"（受保护访问），匿名会话能否最终取到文件未验证到底。体量按 31 件随机抽样估计（中位 541 MB），不是逐件合计。
- PANGAEA：DataCite `prefix:10.1594 AND titles.title:("multibeam bathymetry raw data")` 共 428 DOI（Meteor 141、MSM 120、Sonne 97、Polarstern 46、Heincke 9、Alkor 3、其他 12）。逐 DOI 取 `?format=textfile`：375 个成功，其中 352 个含逐文件起止坐标表（共 199,862 个文件行，兼容三种表头：新式 Event/Binary、旧式无 Event、SURF 的 lon 在 lat 前）；44 个 HTTP 401（登录/禁运），9 个抓取失败。347 个 DOI 的表含逐件字节数，合计 14.12 TB。文件本体（`.all` 等）从各 DOI 页面直接可下，无需登录。
- Shom：INSPIRE WFS 四个年代层共 2,024 个调查多边形（EPSG:3857，需 `sortBy=pgid` 分页），属性含 `tecsou`（仪器）与 `sonde`（点数）。多边形填充用 matplotlib Path 在 1′ 格心判定。
- 条带宽度依据：EM12/EM122/Seabeam 取 150°，EM302/EM300/Seabat 140°，EM710/EM950/EM2040/ME70 130°，其余 140°；半条带 = GEBCO_2024 水深 × tan(半角)，上限 20 km，加 1 格船宽；沿线每 900 m 采样。深度取 GEBCO 15″ 最近邻。

## 三、上下界与不确定度

- 下界（仅中线，不含条带）：SISMER 原始层 824,645 格（0.535%）；PANGAEA 352 DOI 608,136 格（0.395%）。这是“航迹必然占据”的保底。
- 上界（本报告采用）：按上述深度—角度条带模型。SISMER 原始+处理后 ∪ PANGAEA ∪ Shom = 10.7%。条带模型在深水区（EM122，4× 水深）可靠，陆架浅水处偏保守（实际扇区常受限制）。
- PANGAEA 76 个无表格 DOI 的 bbox 并集对应 38.1% 海洋格量级，是元数据包络的上界（跨洋航次的 bbox 覆盖整个航渡区间），不作为估计使用；其中 44 个禁运 DOI 当前也拿不到。
- 与 NCEI 的重复：外籍船条目（Melville、Thomas Washington、Maurice Ewing、Polarstern、Sonne 等）通过已持有掩膜直接扣除，不需要逐航次比对。SISMER 足迹约 30%、PANGAEA 足迹约 28% 落在已持有格内，与法国/德国船队在北大西洋与 NCEI 库重叠的预期一致。
- MGDS 未枚举：refresh 报告已核 GMRT v4.5.0 的 1,643 个调查中 1,379 个与 NCEI 航次号匹配；MGDS 处理数据大量并入 GMRT，原始多波束多镜像于 NCEI，为避免与线 B（GMRT 掩膜对照）双计，本线不计其净新增。
- Shom 的净新增含单波束与 LiDAR 调查；只取多波束调查时为 0.315%。若按全部调查计，与 SISMER 在法国近海重叠 647,073 格。

## 四、对下载决策的含义（供线 D 参考）

按“净新增海洋格/体量”排序：PANGAEA 开放 DOI ≈ 8.20M 格 / 15.2 TB ≈ 539 格/GB，且匿名直链、CC-BY-4.0，是最优先的整体下载对象；SISMER 原始层量级 0.8–3 TB 对应 5.8%，比值更高（≈3,000–11,000 格/GB），下载需表单+验证码，适合逐航次按海区挑选后申请；Shom 点云需账户，近海浅水格对全球 1′ 产品贡献 0.3–0.8%，优先级最低；LINZ/KOPRI 走申请，只在需要特定海区时启动。
