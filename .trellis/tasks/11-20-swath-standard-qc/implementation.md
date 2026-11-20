# NCEI 多波束流式处理：选版与质量控制核对

本轮实现选版、读取修复、归档 ESF、可选 `mbclean`、导航速度检查和文件格。对照产品 `swath_rebuild_20261112` 只读。新增筛选关闭时，NT05-06、HNRO07RR、RR0913 的航次格原 23 列与该产品逐值相同。

## 改动清单

| 环节 | 实现与记录 |
| --- | --- |
| 版本选择 | `versions.py` 预读 MB-System 导航；按声呐身份、文件词干和源 ping 时间判定替代。跨格式时间重叠仍写入诊断，不阻断航次。`files.parquet` 记录 `version_role`、`n_version_replaced_pings`、`n_version_adopted_pings` 和同词干版本对审计；`cruises.parquet` 汇总各角色采用的 ping 数。 |
| 测深与导航读取 | `decode.py` 和 `_common/mbsystem.py` 识别负号 NaN；重复导航键按源记录顺序绑定 U3 和 U0。三者完全相同才去重；U0 非有限深度只排除对应声束。MB84 根据 XTF `NavUnits` 决定是否读取 `.prj`，米制仍要求来源投影。 |
| ESF 与 `mbclean` | `quality.py` 按 `mb_esf.c` 读取大端 ESF 版本、模式、编辑动作及重复 ping 编号。归档 `.par` 启用且指向同名 ESF 才应用，已编辑文件和全部被替代文件跳过。`--mbclean-arg` 可重复指定参数，默认不启用；仅对仍有采用 ping 的 `raw` 文件运行，解压副本或链接、归档编辑副本和生成的 ESF 均在临时目录。 |
| 导航速度与计数 | 在单文件中按连续有效定位及正时间差计算大圆距离速度；默认拒绝超过 40 km/h 线段的终点 ping。记录逐文件拒绝数、可计算线段数、P25/P50/P75/P95/P99 及最大速度。基础检查、原生质量、导航和既有人工例外的计数保持原义；分别追加版本替代、ESF/`mbclean` 剔除与恢复、速度剔除的声束计数。 |
| 分格、环境与重跑 | `aggregation.py` 复用 `ncei.trackline.file_cells`；航次格由所有采用声束直接计算，文件格独立计算。两级格都追加 `q25_depth_m`、`q75_depth_m`，文件格追加 `filekey`。`--mbsystem-environment` 可切换环境，`run_parameters.json` 记录环境及筛选参数，断点重跑核对同一参数。 |

## 版本选择规则

1. `p`/`pp`、`.ed`/`.ed.ed` 编辑版优先于明确处理版 GSF、无编辑标记的 MB57/MB59、原始版。相同编辑层级时 MB43 优先于 MB41。`p` 接在时间标记、`ShipName`、`.all` 或 `.rec` 之后可直接识别；任意其他词干末尾的 `p` 需要同目录对应的无 `p` 文件。
2. 同目录文件去掉 `.gz`、格式后缀、编辑后缀和 `_raw`/`processed_`/`_processed` 后词干相同，即认定为同一测线版本。低优先版只保留优先版首末 ping 区间外的 ping；每端额外放宽 1 s，由 `--version-interval-margin-seconds` 调整。默认值的依据是 CC_BlockA00 两个版本对首 ping 实测相差 203–312 ms。每对记录优先文件键、首末时间、低优先版到优先版最近 ping 的带符号时间差中位数和范围、区间内外 ping 数。
3. 不同词干仅在归档已表明同一声呐时以源 UTC 时间逐 ping 匹配，容差 1 ms，一对一且优先匹配精确时间。`em120`、`reson8101` 等声呐型号目录标识该目录内同一声呐。NA176 的 `level_00/..._RAW_EM302` 与 `level_01/..._PROCESSED_EM302_OET`、DG2301_Leg4 的 `..._RAW_EM124` 与 `..._PROCESSED_EM124_INKFISH` 提供两个处理层级为同一声呐的证据。声呐型号、归档主体或其他限定词不同的目录不合并。
4. 同名跨格式且无显式处理标记时，转换版须有处理证据才优先（`processed_evidence`）：原始版没有的 MBIO 人工或滤波旗标类型、GSF 处理参数指示潮汐或深度修正、非零潮汐改正量、GSF 整 ping 忽略位等。无这类证据的转换版标 `conversion`，低于原始文件。未采用固定格式偏好。

## 复现命令

从仓库根运行。以下命令的产物均写入 `standard_qc_20261120/`。

```bash
P=/opt/miniforge3/envs/torch29/bin/python
O=ncei/derived/swath_rebuild_check/standard_qc_20261120
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
export NUMEXPR_NUM_THREADS=1 POLARS_MAX_THREADS=1
invoke='import runpy,sys; runpy.run_path(sys.argv.pop(1),run_name="__main__")'

"$P" -B -m unittest discover _common/tests > "$O/unittest-final.log" 2>&1
"$P" -u -m ncei.swath run --workers 12 --cruises NT05-06 HNRO07RR RR0913 \
  --no-version-selection --no-archive-esf --no-file-cells --max-navigation-speed-kmh 0 \
  --output-root "$O/compatibility"
"$P" -u -m ncei.swath run --workers 12 --cruises NT05-06 HNRO07RR RR0913 \
  --no-version-selection --no-archive-esf --max-navigation-speed-kmh 40 \
  --output-root "$O/speed_current"
"$P" -B -c "$invoke" "$O/compare_cells.py" compatibility speed_current

"$P" -u -m ncei.swath run --workers 12 \
  --cruises AT43-02 steppingstones2005 DRFT04RR 2006_Amundsen \
  --output-root "$O/recovery_current"
"$P" -u -m ncei.swath run --workers 8 --cruises CC_BlockA00 \
  --output-root "$O/cc_current_final"
"$P" -B "$O/compare_xtf.py" "$O/cc_current_final"
"$P" -B -c "$invoke" "$O/check_samples.py" samples_current --workers 6
for check in esf_native_check esf_archive_check esf_mbclean_check; do
  "$P" -B -c "$invoke" "$O/check_samples.py" "$check" --workers 1
done
```

对照保留 2026-11-12 产品已有的人工例外规则。`--no-exclusions` 会移除这些例外，并非仅关闭本轮步骤。默认不运行 `mbclean`。`compare_cells.py` 按格坐标对齐，调用 `assert_frame_equal(check_exact=True)`；核对速度拒绝数与少选声束数、逐文件格点数和四分位顺序。`check_samples.py` 按归档词干取版本组，对重复键、负号 NaN 与 MB41 回归按 2026-11-12 产品失败文件键取样。

## 数值兼容与速度归因

现用 MB-System 环境：`5.8.3beta16-1d9a52ce+48093946`。93 项单测通过，包含同词干替代区间端点、不同词干 1 ms 匹配、重复记录、ESF 恢复、度制 XTF 包计数与短读排除及导航速度。

| 航次 | 无新增筛选格数 | 选入声束 | 原 23 列 | 超速 ping / 文件 | 少选声束 | 消失 / 变动的既有格 |
| --- | ---: | ---: | --- | ---: | ---: | ---: |
| NT05-06 | 86 | 1,262,339 | 逐值相同 | 5 / 5 | 472 | 0 / 13 |
| HNRO07RR | 18,268 | 36,433,396 | 逐值相同 | 45 / 16 | 3,719 | 78 / 82 |
| RR0913 | 17,181 | 23,801,097 | 逐值相同 | 84 / 21 | 34,424 | 0 / 387 |

三个航次开启速度检查均无新增格，少选声束数均等于文件台账的速度筛选计数。共有格的经纬网格、来源分类和人工复核标记不变；变化只涉及点数、去重比率及由剩余声束重算的深度统计。三个航次的表观最大速度分别为 50.815、14,637,571.879、1,052.789 km/h。逐列变动格数记录在 `compare_cells_current.log`；38、497、112 个文件格 Parquet 的点数按文件与 `n_selected` 一致。

## 归档样本

表中为采用数/替代数；`samples_current` 是现用环境定向试运行，非全航次总计。

| 航次与文件词干 | 低优先版本 | 选用版本 |
| --- | --- | --- |
| EW0202 `00020319074010` | 原始 MB183：0/40 | `p.mb183`：40/0 |
| AMAT02RR `0001_20060126_053603` | `_raw.all.mb56`、无 `p` MB57：各 0/166 | `p.mb57`：166/0 |
| NA176 `0013_20251002_084027` | EM302 `.all`（MB58）：0/14 | OET 处理 GSF：14/0 |
| NBP0001 `NBP0001.d055.22` | 原始 MB41、`.ed.mb41`：各 0/24 | `.ed.mb43`：24/0 |
| NBP0001 `NBP0001.d046.00` | 原始 MB41、`.ed.ed.mb41`：各 0/1,717 | `.ed.ed.mb43`：1,717/0 |
| DG2301_Leg4 `0038_20230821_010228` | EM124 KMALL：0/9 | INKFISH 处理 GSF：9/0 |
| RR0901 `0156_20090116_001927_ShipName` | `.all.mb56`：0/8 | MB57：8/0 |

### 归档 ESF 和临时编辑

KN145L4 的 `sb199411191020.rec.mb41.gz` 对应归档 `.rec.par` 与 `.rec.esf`。仅提供原始文件时，不应用 ESF 选入 10,983 束；启用后，ESF 恢复 547 束、剔除 413 束，恢复中有 4 束在后续速度检查被剔除，净增 130，选入 11,113。加入 `sb199411191020p.mb41.gz` 时原始版 136/136 ping 被替代，不应用 ESF 或 `mbclean`。`-B10/500` 机制测试在同一原始文件从归档 ESF 后可用声束再剔除 11,221 束，选入 0；这个参数只验证临时 ESF 生成、读取与施加，不作为生产参数。

## MB84：CC_BlockA00

XTF 度制文件不加载 `.prj`。用解压后的文件头验证格式和 `NavUnits`，从 1,024 字节文件头后按 `FACE` 同步字和 `NumBytesThisRecord` 遍历完整记录，计数 `HeaderType=2` 测深数据包；将其与 `mblist -P1 -L0 -U3 -OMNXYzH` 的导航行数比较。只读出部分测深包时记 `decoded_partial`。文件台账提供 `n_xtf_bathymetry_packets`、`n_xtf_listed_navigation_pings`、`n_xtf_invalid_time_pings`、状态和版本替代数。

221 个 XTF 有 2,982,976 个完整测深数据包，`mblist` 列出 77,225 行导航（2.589%），其中两行时间无效。14 个文件的列表与数据包数相同，207 个短读；55 个文件列出 0 行，141 个只列出 1 行。归档包含测深包，现用 MB84 读取器为何截断尚未定位。`CC067-2250` 有 24,211 个包，唯一列表时间为 −0.208 s；`CC203-1721` 有 2,684 个包，列出 2,641 行，其中第 2 行时间为 −0.200 s。度制 XTF 的负时间记录仅保留在源顺序中用于对齐，标为 `invalid_source_time`；两个文件均记录 `decoded_partial`。短读文件只保留在文件台账，其可读声束不参与文件格、航次格，也不用于替代其他版本。

现用环境两个同词干版本对分别只从 XTF 解出首 ping。`CC061-1601` 有 9,232 个 XTF 测深包，GSF 也有 9,232 ping；最近的 GSF ping 晚 312 ms。两版没有 1 ms 内同 ping；最近时标的 8 束共同可用声束，GSF 减 XTF 的深差为 +0.03350 至 +0.09290 m，中位 +0.06325 m。`CC203-2052` 有 2 个 XTF 测深包和 2 个 GSF ping，首 ping 相差 203 ms；两个 GSF ping 都有 ignore 位，最近时标没有可比较的共同可用束。`CC232-1620` 有 715 个 XTF 测深包，现用 `mblist` 导航列表为 0 行。

前两份 GSF 均记录 `TIDE_COMPENSATED=YES`、`DEPTH_CALCULATION=CORRECTED`、`TIDAL_DATUM=UNKNOWN`；`CC061-1601` 的 `tide_corrector` 为 −1.19 至 −1.13 m，`CC203-2052` 为 −0.83 m，有人工旗标证据。两版深差不能反推潮汐改正量。GSF 取 `processed_evidence`，CC_BlockA00 以 GSF 为准，浅水格垂直基准仍未知。

应用两端各 1 s 后，`CC061-1601` 与 `CC203-2052` 各有 1 个 XTF ping 被替代、区间外保留 0；各采用 9,232 和 2 个 GSF 源 ping。`CC067-2250` 的 GSF 有 24,211 个 ping，等于配对 XTF 的数据包数；`CC203-1721` 的 GSF 有 2,684 个 ping，覆盖 XTF 列表中 2,640 个时间有效的 ping。采用计数在旗标和速度筛选前，不等于参与分格的 ping。

现用环境全航次 `completed`，218 个 GSF 全部判作 `processed_evidence`，采用 2,947,005 个源 ping，选入 230,534,341 束，生成 31 个航次格和 218 个文件格分区。XTF 覆盖匹配记 77,221 个替代 ping，其中 41,639 个来自完整解码文件；全部 XTF 的 L2 采用数为 0。218 个 GSF 都记录已做潮汐和深度改正、潮汐基准未知；共 693 个 GSF ping 头带 ignore 位。上述格数和选入数使用现用环境，尚未应用 `readfix` 的 GSF 整 ping 旗标修补。

## 读取恢复与仍失败项

| 航次 | 全航次状态 / 选入声束 / 格数 | 历史失败文件重核 |
| --- | --- | --- |
| steppingstones2005 | `completed` / 10,915,502 / 29,876 | 4/4 文件恢复，分别为 57、63、62、81 个 ping。 |
| 2006_Amundsen | `completed` / 569,069,570 / 42,090 | 5/5 文件恢复，删除 6 个 U3、U0、导航全部相同的重复 ping，同键内容不同者保留；另外一份归档 gzip 与源台账一致且仍损坏，两个文件仍不支持。 |
| DRFT04RR | `completed` / 23,031,279 / 14,519 | 17/17 文件恢复，删除 14 个三者完全相同的重复 ping。 |
| AT43-02 | `completed` / 25,109,808 / 6,449 | `0083_20210721_235304.kmall` 的 184 ping、294,400 U3 束均读出；非有限 U0 不导致文件失败。 |
| KN161L06 | 历史失败文件定向试运行 `failed`，无 L2 | `sb200005132201p.mb41.gz` 读出 244 ping / 38,572 束，其中原生 good 27,121 束，速度检查后选入 27,119 束；其余 9 个 `mblist` 退出码为 9，报 `Bathymetry data not available`。 |

MB121 内存破坏的 ASan 定位与结论见同目录 `mbsystem_patch.md`。本轮 Python 不将 C 解码器异常转作成功。

## 待正式 MB-System 环境核对

计划环境为 `ncei/derived/mbsystem_environments/5.8.3beta16-1d9a52ce+48093946+readfix/`，由用户创建。`mbsystem_patch.md` 已记录临时构建的 C 层核对。正式环境建立后，用 `--mbsystem-environment` 复查以下端到端结果：

| 核对 | C 层证据与流式核对目标 |
| --- | --- |
| DA0301 `BM00-66000.mb121.gz` | 8 个设置 `GSF_IGNORE_PING` 的 ping 保留导航和 U3，从 U0 移除 1,350 束。 |
| DG2301_Leg4 原始 KMALL | 4,608 束旗标等于原始 `detectionType`/`qualityFactor` 判定，U0 由 4,288 改为 4,295 束；处理 GSF 仍替代匹配 ping。 |
| KN161L06 | `sb200005100320.mb41.gz` 在 C 层恢复 244→254 条导航记录；还有 8 个报退出码 9 的文件待核对，之后确认全航次状态。 |
| NMC2023 `0016_20230519_154011.gsf.mb121.gz` | 纯振幅文件有 615 条源导航和 0 个测深声束；不把无测深导航写入格。 |
| CC_BlockA00 | 在 218 个 GSF 中核对带 ignore 位的 ping 对选入声束与格值的影响。 |
| 兼容对照、AT43-02 | 重复三个航次 23 列核对；独立记录原始 KMALL 旗标变化对 AT43-02 的影响。 |

```bash
E=ncei/derived/mbsystem_environments/5.8.3beta16-1d9a52ce+48093946+readfix
"$P" -B -c "$invoke" "$O/check_samples.py" samples_readfix --workers 4 --environment "$E"
"$P" -u -m ncei.swath run --workers 12 --cruises KN161L06 AT43-02 \
  --mbsystem-environment "$E" --output-root "$O/recovery_readfix"
"$P" -u -m ncei.swath run --workers 8 --cruises CC_BlockA00 \
  --mbsystem-environment "$E" --output-root "$O/cc_readfix"
"$P" -u -m ncei.swath run --workers 12 --cruises NT05-06 HNRO07RR RR0913 \
  --no-version-selection --no-archive-esf --no-file-cells --max-navigation-speed-kmh 0 \
  --mbsystem-environment "$E" --output-root "$O/compatibility_readfix"
"$P" -u -m ncei.swath run --workers 12 --cruises NT05-06 HNRO07RR RR0913 \
  --no-version-selection --no-archive-esf --max-navigation-speed-kmh 40 \
  --mbsystem-environment "$E" --output-root "$O/speed_readfix"
"$P" -B -c "$invoke" "$O/compare_cells.py" compatibility_readfix speed_readfix
```

## 未决

- 并列最高优先级的两版尚无归档证据支持任取其一；目前不互相替代。其他跨目录别名和缺乏明确同声呐证据的测线同样保留。
- 相邻速度检查判结束点，不插值、不尝试恢复；孤立导航跳点的返回线段也可能超速。40 km/h 保留规格暂定值，生产阈值由主代理根据分布决定。
- `mbclean` 参数及其相对人工编辑的取舍、浅水垂直基准标注，以及文件/航次邻域残差处置由后续阶段决定。CC_BlockA00 的短读留在台账，不修改 MB84 读取器。
