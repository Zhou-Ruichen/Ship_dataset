# R2: D4 偏深异常物理复核（2× 多次回波实证与跨档案 TVU 检出验证）

## 目标
针对 D4 NCEI 6 TB 后处理报告中遗留的开放科学问题（见 `/mnt/data5/00-Data/ship/ncei/_work/r3_ncei_6tb_processing/jamstec_mechanism.md` 与 `jamstec_retained_deep_followup.tsv`）：
1. 对 NCEI 相对 JAMSTEC 偏深 >1,000 m 的重点航次（`MV0909`、`MV1003`、`RR1205`、`MV1304`、`RR1309`、`SKQ202408S`、`SR1913`）进行**单 ping 原始声束剖面、深度比分布与物理机制复核**，判断它们究竟是 2× 多次回波误底、声纳底检/量纲失灵，还是真实海沟/陡坡地形差异；
2. 实证测试：若将 **JAMSTEC 纳入多档案联合 TVU 参照池**（通用标准算法，不做任何按航次打补丁），能否自动、干净地检出其中的真异常文件，且不误伤正常重叠航次。

## 严格约束
1. **只读主仓与只读原始数据**：绝不修改 `/mnt/data2/00-Data/ship` 下的任何代码或配置，绝不修改 `/mnt/data1`、`/mnt/data3/ship_raw`、`/mnt/data5` 下的任何既有文件。
2. **输出位置**：全部计算脚本、中间产物和表格写入 `/mnt/data3/ship_work/r4_deep_outlier_physics/`；最终报告写入 `/mnt/data2/00-Data/ship/.trellis/tasks/12-06-r4-deep-outlier-physics/result.md`。
3. **CPU 与临时目录**：所有解码/重计算命令一律绑定 `taskset -c 16-31`，设置 `TMPDIR=/mnt/data3/ship_work/r4_deep_outlier_physics/_scratch`，严禁使用 `/dev/shm`。
4. **科学严谨**：一切机制判定必须基于原始单 ping 声束提取（可用仓库现有 `ncei.swath` 解码/MB-System `mblist` 工具链提取水深、跨轨角、声束号、时间戳、质量标记等）和与 JAMSTEC / GEBCO_2024 的同格比对；找不到走时或底检证据的，不得臆测，如实给出不确定性边界。

## 核心输入参考
- D4 偏深汇总与清单：
  - `/mnt/data5/00-Data/ship/ncei/_work/r3_ncei_6tb_processing/jamstec_mechanism.md`
  - `/mnt/data5/00-Data/ship/ncei/_work/r3_ncei_6tb_processing/jamstec_retained_deep_followup.tsv`
  - `/mnt/data5/00-Data/ship/ncei/_work/r3_ncei_6tb_processing/jamstec_deep_file_cells.parquet`
- JAMSTEC 既有 1′ 格产品（从 `/mnt/data2/00-Data/ship/docs/数据产品规范与下游接入.md` 或 `ncei/trackline/` 定位正式路径）
- 正式 r3 / D4 NCEI 6 TB 合并格网与原始 NCEI 路径（定位自 D4 产物目录）

## 交付内容
1. `/mnt/data3/ship_work/r4_deep_outlier_physics/cruise_physics_summary.tsv`：7 个重点航次的深度比分布、单 ping 跨轨剖面特征、GEBCO_2024 独立参照对比与物理分类（如 `double_echo_2x`、`bottom_detect_failure`、`real_steep_terrain`、`inconclusive`）。
2. `/mnt/data3/ship_work/r4_deep_outlier_physics/cross_archive_tvu_simulation.tsv`：引入 JAMSTEC 参与文件级 TVU 交叉校验后的检出/误伤定量评估（给出检出的坏文件数、漏检数、对正常重叠文件的误伤数及 r3/D4 独占格影响）。
3. `/mnt/data2/00-Data/ship/.trellis/tasks/12-06-r4-deep-outlier-physics/result.md`：简明清晰的物理结论与 r4 通用质控建议（明确说明是否无需单航次补丁、仅靠通用跨档案 TVU 即可解决）。
