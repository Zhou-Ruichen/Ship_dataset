# 多波束源修复与标准质控

父任务：`11-12-swath-streaming-rebuild`（全量 L2 已完成，核对见其 `result.md`“全量产品核对”与 `spec_audit.md`）。用户 2026-11-20：修复处理不好的数据，质量控制按标准方式做。

## 问题

现行 L2（`ncei/derived/swath_rebuild_20261112/`）只用声呐/归档旗标、深度范围与导航坐标合法性选点，逐航次取 1′ 中位数。与公开汇编做法（Becker et al. 2009 SRTM30_PLUS；Tozer et al. 2019 SRTM15+；GMRT；Jakobsson et al. 2020 IBCAO v4；Dorschel et al. 2022 IBCSO v2；Le Deunf et al. 2020 综述）相比缺三类工作：源版本与旗标的正确读取、测深级自动清理与导航检查、航次/文件级跨源一致性核查。已确认的问题：同格式原始/`p` 处理版重复计入（约 25 航次）；GSF `GSF_IGNORE_PING` 不生效；原始 KMALL 按填充字节读旗标；78 failed 航次中有可修的读取错误；52 个 format_overlap 航次是同 ping 的原始/处理版；留一残差显示 44 个航次 NMAD > 100 m，局部千米级粗差（导航或时间错位形态）。

## 方法与设置（主代理 2026-11-20 定）

### 阶段 1：源修复（解码与选版）

1. **版本选择**取代 `format_overlap` 阻断。同一声呐的同一 ping 存在多个版本时只取一个，优先级：MB-System 处理输出（文件名 `p.mbNN`、`.ed`、MB57/MB59 处理格式）与明确的处理版 GSF（目录或文件名含 PROCESSED/level_01 等，按实际归档核实）> 原始采集文件。判定“同一 ping”用源 ping 时间（容差按 NA176 的 1 μs 实例取毫秒级以内）与声呐/目录身份，不按格式号整段丢弃；低优先级版本只保留优先版本未覆盖的 ping。双系统同步测量（不同声呐）不是重复。逐航次记录各版本被采用/被替代的 ping 数。
2. **旗标**：GSF 整 ping ignore 生效；KMALL 只有在文件含 MB-System 扩展/编辑数据报时才读填充字节旗标，原始 KMALL 按 detectionType/qualityFactor。两项在 MB-System 新环境中修补（见下 E）。
3. **读取修复**：`-nan` 文本；MB84 按 XTF 头 NavUnits 决定是否需要 `.prj`（度制不加载投影，米制无 `.prj` 仍失败）；导航键重复按源记录顺序绑定，测深、旗标、导航全同才去重；U0 单束非有限深度按束排除而非整文件失败；空测深记录不使整文件失败（`mblist` 修补或按记录跳过）。MB121 内存破坏：在 AddressSanitizer 构建上定位首个越界写，有可验证的最小修补才采用，否则保持 failed 并单列。
4. **归档编辑**：同名 `.esf` 且 `.par` 指明启用、对应的文件未被处理版替代时，按 (ping 时间, 束号) 施加 ESF 编辑；已有处理版时不重复施加。
5. **导航检查**（IBCSO v2 Stage A；mbclean `-Z/-P` 的同类检查）：除现有非有限、越界、(0,0) 外，增加相邻 ping 隐含速度检查，上限暂定 40 km/h（研究船航速 10–17 kn 之上留余量；导航跳点的隐含速度通常高出数量级）。逐文件记录被拒 ping 数与速度分布，阈值在试运行后按分布复核。
6. **测深级自动清理**（MB-System mbclean，编辑写入临时目录的 ESF，按 (ping 时间, 束号) 施加，不写原文件目录）。参数不凭经验拍定：用已有“原始/人工编辑”成对文件（NBP0001 MB41↔MB43 `.ed`、EW0202 MB183↔`p`、NA176 MB58↔处理版 GSF、DG2301_Leg4 KMALL↔GSF、AMAT02RR MB56↔MB57 等）作参照，比较 mbclean 在原始版上的剔除与人工编辑的一致程度（人工剔除束的召回、被误剔的 good 束比例）及对 1′ 格中位数的影响，选定一组深度分档参数后固定。处理版文件不再跑 mbclean。
7. **格值附加字段**：每个 (航次|文件, 格) 保留 q25/q75（或 IQR）、点数，供不确定度与分层使用（IBCSO 做法）。

### 阶段 2：文件/航次级跨源质控

8. 流式运行在航次格之外写**文件格**（filekey × cell，与 JAMSTEC `file_cells_1min` 同类），以便按文件处置。
9. 逐文件计算与“其他航次”留一中位数、与 JAMSTEC 主验证格的重叠残差：中位数、均值、NMAD、std、|r| P95、实测对参照斜率与相关系数、重叠格数（Becker et al. 2009 p.363 的斜率/均值/std 三项为文献依据）。GEBCO 及任何全球模型不进入筛选（项目规定）。
10. 处置沿用 JAMSTEC 05→06a→06b 的结构：统计生成 exclude/review 候选，规则表定案，`exclude` 文件不进入质控后航次格；迭代至候选集稳定（Becker 约五轮，本项目上限两到三轮）。阈值的出处与取值在实施前由主代理写入本文件，不由实现代理自定。
    草案（主代理 2026-11-20，阶段 2 数据出来后按分布复核再定稿）：尺度取 IHO S-44 6.1.0 Order 2 的 95% 垂直不确定度 TVU(d) = √(1² + (0.023·d)²) m（4,000 m 约 92 m，1,000 m 约 23 m）。两套独立测量差值的 95% 容许为 √2·TVU(d)。
    - (文件, 格) 级：与 ≥2 个其他航次的留一中位数相比 |r| > 2√2·TVU(d) 的文件格标记为不一致，不进入质控后格值（对应 Becker 逐点标记，约 1.4% 的规模）。
    - 文件级：重叠 ≥ 20 格时，|中位 r| > TVU(d) 为系统偏差候选；不一致格占比 ≥ 50%（中位数崩溃点）为整文件排除候选；介于 5%（两套 Order 2 数据的期望不一致率）与 50% 之间且集中成段者列待审，按时间段给出证据图。
    - JAMSTEC 现行 500 m/50 m 常数与深度无关，对 RR2301 一类局部粗差（中位 11 m、P75 1,056 m）不敏感，故不直接沿用；在同一数据上并列报告两套规则的结果。
11. 格级分层与权重沿用 JAMSTEC 07 的 A/B/C 定义。

### 阶段 3：接入交付

12. 质控后航次格并入多波束分支格（新轮次目录），`quality-policy`、`validation-cells` 生成带轮次标签的严格多波束层，`global-grid` 生成 `global_grid_1min_r3`，manifest 记输入 SHA-256，按 `docs/数据产品规范与下游接入.md` 第 6 节通知登记的下游（通知前与用户确认）。

声速重算、吃水/升沉、潮汐：深水 1′ 验证用途下量级为米到十米（spec_audit.md 表），不统一施加；逐源记录可得的处理元数据（如 GSF TIDE_COMPENSATED），≤200 m 格标注垂直基准未统一。

### 运行

阶段 1–2 代码定稿后全量重跑（全部受支持航次，新输出根 `ncei/derived/swath_rebuild_<date>/`，不覆盖 20261112 产品），从固定提交的独立工作树运行，32 workers，估 5–7 天；data2 余量 300 GB 停止线不变。

## 分工

| 负责人 | 范围 | 写入 |
| --- | --- | --- |
| E（pi k3.1-pro） | 第 2 项与第 3 项中的 MB-System 部分（GSF ignore ping、KMALL 旗标来源、mblist 空测深记录、MB121 ASan 定位） | `ncei/derived/mbsystem_environments/<新版本>/`、本目录 `mbsystem_patch.md` |
| P（codex） | 第 1、3（Python 部分）、4、5、7、8 项及 mbclean 的调用与 ESF 施加机制（默认关闭，参数由研究定） | `ncei/swath/`、`_common/mbsystem.py`、`_common/tests/` 中 swath 测试、`ncei/swath/README.md`、本目录 `implementation.md` |
| 主代理 | 第 6 项参数研究、第 9–12 项规格与阈值、验收、全量启动、记录 | |

## 完成核对

- 阶段 1：所列失败类别逐类在样本上恢复或给出保持 failed 的证据；EW0202、AMAT02RR、NA176、NBP0001、DG2301_Leg4、DA0301、CC_BlockA00 的版本/旗标结果符合规格；不受新规则影响的航次（NT05-06、HNRO07RR、RR0913）L2 与 20261112 逐值相同或差异逐项归因；`python -m unittest discover _common/tests` 通过。
- 阶段 2：文件处置表、质控前后对照（格数、残差分布），尾部航次（RR2301、KIWI07RR、M32L5、KN155、MB15 航次）的处置有记录。
- 阶段 3：严格层与 r3 manifest 齐全。

## 状态

- 2026-11-20：任务创建，规格如上。
- 2026-11-20：派出 E = paseo agent 512775b3（pi k3.1-pro）做 MB-System 修补，P = paseo agent 1b02c467（codex gpt-6.2-sol，full-access）做 `ncei/swath` 改动；工作区 wks_2e2040b3fe9c7d48。第 10 项阈值草案写入。下一步：E/P 回报后主代理核对，P 的 mbclean 机制就绪后主代理做第 6 项参数研究，然后定稿全量重跑。
- 2026-11-20 选版规则（答复 P）：同目录同 ping，`p` 版 > 非 p；`.ed` 层数多 > 少；AMAT02RR `stemp.mb57` > `stem.mb57` > `stem_raw.all.mb56`。同名跨格式且无处理标记（CC_BlockA00 XTF↔GSF）：转换版有编辑/改正证据（人工或滤波旗标、GSF 处理参数或 tide_corrector）则取转换版（`processed_evidence`），否则取原始声呐文件（转换版记 `conversion`）；CC_BlockA00 为浅水，按两版同 ping 深度差与 GSF 元数据实测后定。不同声呐/目录不合并。新一轮显式 `--output-root`。
- 2026-11-20 P 回报：读取修复、选版、ESF、速度检查与格产品已接入，现用环境兼容核对进行中（NT05-06 86 格）。按 P 的提示向 E 补充要求：GSF ignore ping 只把声束置为已标记，ping 记录、时间与导航必须保留在导航与 U3 列表中，否则选版会用原始版补回被编辑排除的 ping；DA0301 8 个 ignore ping 为核对样本。
- 2026-11-20 P 实测 CC_BlockA00：`CC203-2052.gsf` 为 TIDE_COMPENSATED=YES、DEPTH_CALCULATION=CORRECTED、TIDAL_DATUM=UNKNOWN，tide_corrector −0.83 m，含人工 F=5，判 processed_evidence。该航次为浅水且潮汐基准未知，交付时须标注垂直基准未知。mbclean CLI 已接通（`--mbclean-arg` 可重复；参数研究配 `--no-version-selection --no-archive-esf --max-navigation-speed-kmh 0`），第 6 项研究待 P 阶段 1 核对完成、代码固定后开始。
- 2026-11-20 P：三个对照航次关闭新增筛选后 23 列逐值相同；选版样本 EW0202 40/40、AMAT02RR 166/166、NA176 14/14、DG2301_Leg4 9/9、NBP0001 24/24、RR0901 8/8 通过；KN145L4 归档 ESF 可施加，MB41 样本净选入 10,983→11,113；mbclean 临时 ESF 可施加。CC_BlockA00 的 XTF/GSF 同 ping 时间差 200–312 ms，1 ms 规则未能去重。主代理定：同目录同词干文件即为同测线版本，低优先版落在优先版首末 ping 区间内的 ping 视为被替代；不同词干仍按逐 ping 时间匹配。
- 2026-11-20 P：CC_BlockA00 两例 XTF 各只解出首 ping，比 GSF 首 ping 早 203/312 ms，严格区间下各留 1 ping。主代理定：同词干替代区间两端各放宽 1 s（CLI 参数，默认 1 s）；要求统计 221 个度制 XTF 的解出 ping 比例，读不全者不计为恢复，该航次以 GSF 为准。KN145L4 ESF：恢复 547、剔除 413、速度剔除 4，净增 130。KN161L06 p 文件读回 27,121 good，其余 9 文件待 E 的空测深记录修补。
- 2026-11-20 E 完成（`mbsystem_patch.md`）：GSF ignore ping 保留记录与导航、DA0301 U0 移除 1,350 束；KMALL 无 #XMB 时按厂家字段，DG2301 4,608/4,608 一致；无测深记录不再退出 9（KN161L06 导航 254 行，NMC2023 零声束）；12 样本 48/48 逐字节相同。MB121 在 ASan 下完整解码、未定位越界，不纳入修补，相关文件保持 failed。正式环境 `+readfix` 的创建命令先后对 E 与主代理被权限层拒绝，待用户执行 `/tmp/claude-1001/-mnt-data2-00-Data-ship/62cb49ef-24ee-4f16-adf1-6405a78a1032/scratchpad/make_readfix_env.sh`（克隆现用环境、复制 /tmp/claude-mbsystem-patch/work 源码、构建、回归）。P：Python 88 项测试通过；现用环境恢复 AT43-02 6,449 格、steppingstones2005 29,876 格、DRFT04RR 14,519 格；等正式环境做最终核对。
- 2026-11-20 P：CC_BlockA00 221 个度制 XTF 共 2,982,976 个 type-2 测深包，现用 mblist 只解出 77,225 行导航（2.589%；55 文件 0、141 文件 1、14 文件完整、207 文件短读），两行负时间标无效排除，状态 decoded_partial。主代理定：decoded_partial 文件的声束不进入 L2，该航次以 GSF 为准（CC061-1601 采用 9,232、CC203-2052 采用 2 个 GSF ping，1 s 放宽下各替代 XTF 1 ping）。92 项单测通过。
- 2026-11-20 P 阶段 1 完成（现用环境），主代理复跑 93 项测试通过，代码提交见下条 git log。开启速度检查：NT05-06/HNRO07RR/RR0913 超速 ping 5/45/84，HNRO07RR 表观最大速度 1.46e7 km/h、78 格消失（仅由跳点导航放入的格）。待 +readfix 环境后补 DA0301、DG2301_Leg4、KN161L06（9 文件）、NMC2023 端到端核对；CC_BlockA00 218 GSF 全为 TIDAL_DATUM=UNKNOWN、693 个 ignore ping。
- 2026-11-20 派 Q = paseo agent 5fc13682（codex gpt-6.2-astra，full-access）：第 6 项 mbclean 参数研究（原始↔编辑版成对样本的召回、误剔与格中位数影响）与第 5 项速度阈值（约 30 航次分布、与留一残差尾部粗差对应），输出 `ncei/derived/swath_rebuild_check/standard_qc_20261120/param_study/`，报告 `param_study.md`。
- 2026-11-20 Q 中间发现：AMAT02RR 原始 MB56 上单独 `mbclean -Q10` 退出 −6、无有效 ESF（现用环境）。含 -Q 的组合暂不作生产默认，待 Q 按格式核实。
- 2026-11-20 Q 指出主代理 result.md 中 RR2301/KIWI07RR/M32L5 分位数用的是 ≥1 个其他航次口径，与留一表的 ≥2 口径不同；已在 result.md 注明两套口径（RR2301 ≥2 口径 234 格、中位 +2,171.59 m）。RR2301 86,270 个相邻 ping 段最高 29.44 km/h，粗差与导航速度无关。
- 2026-11-20 Q 中间结果后主代理定（提交见 git log）：速度单段剔除阈值默认 100 km/h（40/60/100 对 5,516 个 |r|>1 km 格效果相同，均清空 1,072 格；30 航次越限 17,008/11,078/10,457 ping；RR0913 40–100 km/h 段位移中位 1.82 m，为短间隔抖动）；纬度恰为 −90° 的导航记为 south_pole_navigation 无效（RC2614/RC2711 MB15 与同时刻 trackline 相差中位 12,507/7,059 km）。94 项测试通过。
- 2026-11-20 Q 完成（`param_study.md`）。主代理定第 6 项：不对原始文件统一运行 mbclean，`--mbclean-arg` 保持默认关闭。依据：12 对测线 646,010 个原始 good 束中，`-M3 -C2` 只召回 17.7% 的归档剔除束，其剔除的束 85.1% 被归档编辑保留；对 1′ 格差的影响方向不一（同为深水 MB56，一对 P95 3.33→2.47 m，另一对 0→352.54 m）；`-Q` 在 AMAT02RR MB56 上退出 −6。测深级编辑改由已有人工编辑（处理版、归档 ESF）承担，未编辑数据的粗差由第 10 项（文件, 格）级与文件级留一处置承担（Becker et al. 2009 的逐航次核查做法）。速度：40 km/h 只作提示（文件清单已记速度分位数），100 km/h 自动剔除（已提交 359cea6）。未解释粗差三类：RC2614/RC2711 南极点占位导航（已修）、M32L5 连续近二倍水深段、RR2301 连续条带偏深（速度最高 29.44 km/h），留给第 10 项。
- 下一步：R1 完成并合并 `declutter-20261120` 后，按第 8–11 项在 `_common` 核心上实现文件级质控；`+readfix` 环境建成后补 P 的四项核对；然后定稿全量重跑。
- 2026-11-20 派 X = paseo agent 87a88ae2（codex gpt-6.2-sol，full-access）：第 8–11 项 `python -m ncei.swath qc`，TVU 与 JAMSTEC 两套规则并列、迭代 ≤3 轮，先在 20261112 产品上以航次为单元预演，报告 `cross_cruise_qc.md`。派 W = paseo agent 4086575e（pi k3.1-pro）改写文档（根 README 多波束行、`docs/多波束船测数据处理流程.md` 降为历史报告、`ncei/docs/README.md` 索引、JAMSTEC docs 过时句）。
- 2026-11-20 答复 X：授权 X 在文件格加 ping_time_start_us/end_us（加列，NT05-06/HNRO07RR 23 列核对）；参照为先航次内文件等权、再航次间等权，排除同航次；TVU 单元排除需 ≥20 重叠格，偏差与成段聚集为 review；JAMSTEC 规则只剔整单元；JAMSTEC 主验证格作旁证，NCEI 证据不足 20 格而 JAMSTEC 重叠 ≥20 格且 |中位 r|>TVU 时为 review。
- 2026-11-20 W 完成文档改写（1457c13）。W 指出 `docs/数据产品规范与下游接入.md` 两处与现状不符：§1.1/§1.3 仍把 round-2 写成 `ncei_mb58`/`ncei_mb21` 待合并提案；§1 要求 L1/L2/L3 三层落地，而用户 2026-11-12 已定多波束流式链 L1 按需由 `python -m ncei.swath points` 从原文件与固定提交重提。主代理定：在第 12 项交付新一轮时一并修订规范（多波束 L1 改为“可按需重建的点层”，记原文件根、代码提交与 MB-System 环境；L3 来源片段改为新一轮 `cruises.parquet` 的格式标签），交付前不改。
- 2026-11-20 X 中间：代码提交 8eb26ea，110 项测试通过；文件格已加 ping_time_start_us/end_us。20261112 全量预演（1,873 航次、24,760,619 航次格）第 1 轮：TVU 规则排除 45 航次，JAMSTEC 规则排除 5 航次；迭代与最终分布待报告。
- 2026-11-20 X 完成阶段 2（8eb26ea、aec0f76，`cross_cruise_qc.md`）。20261112 预演（航次单元）：TVU 排除 45 航次、另剔 249,968 格，保留 97.73% 航次格，留一 NMAD/|r|P95 15.62/152.88 → 13.75/75.03 m；JAMSTEC 规则排除 5 航次，保留 99.74%。两套共同排除 EW9907、FKt230508、M32L5、RC2614、RR2301；KIWI07RR 仅 TVU 排除。TVU review 709 航次（693 为空间成段），review 不剔除整单元。问题：不一致格占比 ≤200 m 15.1%、200–1,000 m 21.3%、>3,000 m 2.9%，TVU 未计 1′ 格内地形差异。主代理要求 X 加格内离散项 tolerance = k·√(2·TVU² + σ_own² + σ_ref²)，σ = IQR/1.349，在预演上与原规则对照。生产规则（TVU 加离散项 / 原 TVU / JAMSTEC）待用户定；review 定义为保留并标记，不要求逐航次人工复核。
- 2026-11-20 X 的格内离散口径（主代理认可）：航次预演用各航次 iqr_depth_m；文件模式每轮由保留文件重建参照，参照 σ = 同格保留文件 IQR/1.349 的中位数再取航次间中位数；JAMSTEC 主验证格无格内 IQR，σ_ref = 0。默认配置仍为原 TVU，两种设置分别重跑。
- 2026-11-20 X 的 IQR 变体（代码 6ee5587，报告 4914238）：不一致格 5.72%→3.07%（200–1,000 m 且格内极差 >200 m 38.30%→9.52%）；排除航次 45→16；多保留 188,117 航次格。但 KIWI07RR 198 个 |r|>1 km 格不再超限（σ_own 被自身粗差抬高）。主代理要求第三变体 σ_own→min(σ_own, σ_ref)，σ_ref 缺失时只用 TVU，三列并排报告。
- 2026-11-20 X 参照限幅变体（代码 7c9905e，报告 5b10403）：原 TVU / 不限 IQR / 参照限幅 = 首轮不一致 5.72% / 3.07% / 3.65%；陆坡陡格 38.30% / 9.52% / 14.07%；排除航次 45 / 16 / 19；整航次/逐格剔除 311,944/249,968、242,922/130,873、281,768/154,028；|r|>1 km 格仍标记 100% / 92.58% / 98.54%。参照限幅重新标记 KIWI07RR 全部 198 格并整航次排除。主代理推荐参照限幅为生产规则，待用户定。
- 2026-11-20 用户定生产规则：TVU + 参照限幅格内离散（tolerance = 2·√(2·TVU² + min(σ_own, σ_ref)² + σ_ref²)，σ = IQR/1.349）。主代理把 `ncei/swath/config/cross_cruise_qc.json` 默认改为 `use_cell_iqr=true`、`cap_own_sigma_at_reference=true`，README 同步；测试中原 TVU 对照改为显式设置，113 项通过。正式阈值（2·√…、≥50% 排除、≥20 重叠格）在阶段 1 修复后的文件格上复核分布后再定稿，不沿用预演排除名单。
- 2026-11-20 `+readfix` 正式环境建成并通过回归（见 `mbsystem_patch.md` 末节）；交 P 做四项端到端核对与兼容对照。
- 2026-11-20 P 完成阶段 1 收尾（4e0efb2、f7e1227）：`+readfix` 为默认环境；DA0301 1,350 束不入格且原始版不补回；DG2301_Leg4 4,608 束旗标一致；KN161L06 806 文件全部解码（75,621 格）；NMC2023 记 ok、零声束；CC_BlockA00 693 个 GSF ignore ping 少选 40,529 束，31 格保留、10 格中位数变化最大 3 mm；NT05-06/HNRO07RR/RR0913 新增步骤全关时 23 列不变；114 项测试通过。
- 2026-11-20 17:20 CST 全量重跑启动：主机 Precision-7920-Tower，systemd 用户单元 `swath-rebuild`（invocation 7c69e048f931441381d0d35f68aba4ea），工作树 `/mnt/data2/00-Data/ship_swath_rebuild_f7e1227`（f7e1227），输出 `ncei/derived/swath_rebuild_20261120/`，32 workers，全部台账 platforms_tree ok 航次，选版、归档 ESF、速度 100 km/h 开启，mbclean 关闭，写文件格。日志 `swath_rebuild.log`。首航次 RR0913 completed：23,800,665 选入（20261112 为 23,801,097），17,181 格，109.85 s。续跑：同一命令加 `--resume`，在该工作树执行（命令见本条与 11-12 result.md “全量运行”的 launch_swath 结构）。全量结束后：`python -m ncei.swath qc --unit file --rule tvu`（默认参照限幅），复核 file 单元分布后定稿阈值，再做第 12 项。旧工作树 `ship_swath_rebuild_aec71cc` 可删。
- 2026-11-20 18:05 CST 用户要求多用计算资源。实测原运行 64 核 95% 空闲：逐文件格写出与航次分区聚合在主进程串行。提交 8811e62：二者改入进程池，新增 `--concurrent-cruises`（worker 池用 forkserver）；RR0913、2003_Amundsen 航次格 25 列与 604 个文件格文件与原运行逐值相同，2003_Amundsen 682→404 s。停原单元（已完成 RR0913、18-cruise 等 3 个标记），在新工作树 `/mnt/data2/00-Data/ship_swath_rebuild_8811e62` 以 `--resume --workers 16 --concurrent-cruises 4` 续跑，同一单元名 `swath-rebuild`（invocation acdf668079924571ae5d4bd97190af4a）、同一输出根；启动 1 分钟后负载 53。续跑命令同上条，工作目录与参数换为本条。工作树 `ship_swath_rebuild_f7e1227` 已无运行，可删。
- 2026-11-20 18:53 CST 第二次切换：4×16 运行 40 分钟后 iowait 61%（每个源文件解压到 data2 `_tmp` 后被 mblist 读四遍）。提交 34791d0 加 `--scratch-root`，解码临时文件放 tmpfs；RR0913 航次格与 112 个文件格逐值相同。新工作树 `/mnt/data2/00-Data/ship_swath_rebuild_34791d0`，`--resume --workers 12 --concurrent-cruises 6 --scratch-root /dev/shm/swath_rebuild_20261120`，invocation 63a951cf62a841f9ab2b3ee09d222c8f；2 分钟后 CPU 用户态 55%、iowait 25%、/dev/shm 用 12 GB。已删工作树 `ship_swath_rebuild_f7e1227`、`ship_swath_rebuild_8811e62`。
- 2008_Amundsen 再次 failed：3 个 MB56 文件（0021_20081012_025901、0024_20081012_042901、0140_20081015_082618）`mblist` 导航列表 SIGSEGV（退出 −11），与 20261112 相同；按现行规则整航次（1,570 文件）不出 L2。待用户定：受支持文件解码失败时是否剔除失败文件、其余文件照常出 L2（状态单列）。

## 全量完成与失败航次补跑

- `swath_rebuild_20261120` 首轮台账：2,259 个航次，1,982 `completed`、254 `no_usable_files`、23 `failed`。Opus 5.5 与 GPT-6-Astra（`0ff6c3a`）均建议方案 B，用户确认按文件隔离。317 个失败均来自 `mblist` 导航列表（−6：264；−11：53；MB121：313，MB56：3，MB58：1），不能据此判定测深质量不合格。原规则阻断同航次 16,862 个成功解码文件、518.367 GB；旧规则下的约 59.96 亿候选声束含跨版本重叠，不作为独立新增测深量。Astra 核对：10 个 EX 航次有 GSF/KMALL 双版本，4,760 对双方有选入测深，4,758 对实际 ping 时间区间有重叠，92 个失败 GSF 有成功且有选入测深的 KMALL 孪生。EX2205、EX2302 各有连续失败，台账无失败文件的 ping 坐标和实际起止时间，不能据此给出缺测格数。
- 选版修复：识别 `level_01` 的 `_OER` 后缀；EX EM304 在同一声呐身份内按归档测线编号和文件名起始时刻归并，处理 `_EM304` 和 EX2202 的 KMALL 文件名 `EX2201` 别名。用实际 ping 时间执行选版；保留既有处理版优先级、同测线区间规则与不同测线 1 ms 匹配。失败版不提供替代区间，采用的 KMALL 保留原始版身份。实际源清单核对 10 个双版本航次与 92 个失败孪生，与交叉验证一致。
- `files.parquet` 以 `mblist_crash` 单列上述崩溃，记录 `mblist_returncode` 与错误详情；`cruises.parquet` 写 `n_mblist_crash`。失败文件的部分输出不入 L2；`decoded_partial` 仍不入 L2，`download_mismatch` 与其他故障仍阻断航次产出。`AVON12MV` 仅有一个 MB58 文件（−11），沿用旧 `failed` 记录，不补跑、不产 L2。其余航次的成功文件照常选点，存在崩溃的航次格、文件格携带 `has_mblist_crash`，QC 从实存格读取并传到处置表、保留航次格及合并格。该字段标注航次输入不完整，不估计逐格缺测，也不改变参照限幅 TVU 规则或分层。质控须基于补跑后全体文件格重算留一参照，不能只处理补跑航次后拼接旧结果。
- 核对：`python -m unittest discover _common/tests` 118 项通过。真实源文件对照各取两对测线：EX2202/EX2303 崩溃 GSF 分别为 −6/−11，成功 KMALL 分别保留 213/68 个 ping；成功双版本对按 GSF 优先，分别替代 KMALL 375/457 个 ping。RR0913 以原生产参数加 `--no-isolate-mblist-crashes` 重跑，结果在 `ncei/derived/swath_rebuild_check/isolation_rr0913.l0NQlA/`：17,181 格的航次表和 112 个文件格分别与 20261120 首轮逐值、逐列和数据类型一致。
- 2026-11-26 18:25:56 UTC，Precision-7920-Tower 启动 `swath-rebuild.service`，invocation `ed8d8c3f477040a1b738149ad1509047`。固定工作树 `/mnt/data2/00-Data/ship_swath_rebuild_isolation_7ca65be`（代码快照 `7ca65bebbdd6393fdc85d5c7e6611a3e7e6604da`）。从原台账 23 个 `failed` 中排除 `AVON12MV`，`--rerun-cruises` 指定其余 22 个（20 EX、`2008_Amundsen`、`HI-05-03`，全部 ID 见 `run_invocations.jsonl`）；输入台账、原始根和输出根沿用 `34791d0`，`--resume --workers 12 --concurrent-cruises 6 --scratch-root /dev/shm/swath_rebuild_20261120`。原输出根 `ncei/derived/swath_rebuild_20261120/`，日志 `swath_rebuild.log`。启动后单元为 `active/running`，首批六个航次已进入处理，`_tmp/` 开始写入候选声束分片。运行结束后核对重跑清单、隔离计数与最终 L2，再用文件格重算跨航次质控。
- 2026-11-27 线 A 完成（`file_qc_20261127.md`）：22 个补跑航次产出 375,657 航次格、隔离 316 个崩溃文件；全体 653,152 文件重算两套质控，产品在 `ncei/derived/swath_qc_20261120_file/` 与 `ncei/derived/swath_qc_20261120_file_jamstec/`。TVU 保留 99.24% 航次格，留一 `|r|` P95 160.04 → 97.96 m，与 r2 并集 30,853,341 海洋格（20.031%）。建议保留默认倍率 2、整文件 ≥50%、重叠 ≥20 格，待主代理定稿。主代理已定的 r3 导航排除表在 TVU 根的 `diagnostics/r3_navigation_excluded_files.tsv`（91 文件）与 `diagnostics/r3_navigation_excluded_cells.parquet`（2,028 文件格），未应用于本次质控产品。
