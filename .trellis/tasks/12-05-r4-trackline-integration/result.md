# T1 r4 生产链集成结果

T1 已完成。代码提交 `7dcf7afe54e4d3a97e22c7b54bc6ab73c021e5ad`，位于基于 `46f5048` 的 `r4-trackline-integration` 分支。冻结 r3 输入复算与 S1 全量拟合逐航线相等，44 条比例改正，`erdc07wt` 拒收。两套测试均通过。全球 r4 产物留待正式构建。

## 实现与 schema

| 文件 | 变更 |
| --- | --- |
| `ncei/trackline/scale_screening.py`、`sb_segment_qc.py` | S1 评估与生产共用 pandas、NumPy 和 PyArrow 比例筛选。每个 1° 空间块一票，候选比例和筛选门槛集中定义。 |
| `ncei/trackline/global_bias.py`、`global_disposition.py` | `--round _r4` 先求常数偏差处置，再按 B 规则应用 `SB / k` 或拒收整条航线。偏差表、质量表、调整格和最终格新增 `scale_factor`、`scale_action`、`scale_reason`；偏差表同时保留拟合比例、支持格数和改正前粗差率。 |
| `ncei/swath/qc.py`、`qc_products.py`、`source_layers.py` | 读取文件的 `archive` 和 `license`，历史 NCEI 缺列时采用 `ncei` 和 `public_domain`。QC 参照按调查组计票，输出前按格和调查组采用首选版本，过滤后可以切换到该组的合格备选版本。合并格添加 `source_archives`、`source_licenses`、`has_mgds`、`has_cc_by_nc_sa`。 |
| `ncei/trackline/validation_cells.py`、`validation_swath.py` | 各视图分别应用 JAMSTEC、可用 swath、旧 NCEI XYZ 的优先级。保留有效旧 XYZ 作为补充，增加 `swath_source_archives`、`swath_source_licenses` 和比例筛选用的 `mb_file_sigma_m`。 |
| `ncei/trackline/global_grid.py`、`global_grid_audit.py`、`__main__.py`、`README.md` | 保留 r3 全球格列，增加来源字段和独立纬带分区视图，清单记录直接输入、各视图输出的 SHA-256 和提交号。审计支持 r3 对 r4、来源过滤和单波束回退统计。 |
| `_common/tests/test_trackline_r4.py`、`test_sb_segment_qc.py`、`test_mb_round2_quality.py`、`test_swath_formats.py` | 覆盖比例拟合与处置、旧轮次入口、档案与许可过滤、覆盖回退及审计。无 Polars 时跳过 S1 航段测试。MB-System 格式样本从主工作树只读使用固定版本，MB84 单测使用系统 gzip。 |

`_without_mgds` 与 `_without_cc_by_nc_sa` 允许分别排除两类来源，也可使用两者的交集过滤。排除在文件格合并前生效。同格存在合格 NCEI、PANGAEA、JAMSTEC、旧 XYZ 或单波束输入时，视图保留覆盖。`_open_swath` 按文件台账的明确许可筛选 swath，JAMSTEC 继续作为独立输入，缺许可字段时标为 `unknown`。各视图使用传入的同一批最终单波束格。若发布版单波束的校准也须排除相应来源，可用对应的严格多波束表运行 `global-bias`，并输出至独立单波束目录。

## 冻结输入复算

输入来自主工作树的冻结 r3 原始单波束格、严格多波束、swath 与 JAMSTEC 文件格 IQR、头记录和交叉点。`verify_additive.py` 独立重算了常数偏差及处置。5,093 条航线有常数偏差估计，5,533 条航线的原始格数、处置、理由、偏差值与施加标记逐值等于冻结 r3 表。

`verify_scale.py` 读取 17,294,849 个原始单波束航线格，其中 5,909,111 格与严格多波束同格。5,533 条航线的动作、改正比例、拟合比例、支持块数、支持格数和 A 粗差率与 S1 `track_actions.parquet` 的 `fold=5` 逐值相等。`scale_actions.csv` 在该折记录的 45 条变更也逐行相等。

| 全量 B 动作 | 航线数 |
| --- | ---: |
| 保留 A 处置 | 4,792 |
| 延续 A 拒收 | 696 |
| 比例改正 | 44 |
| 无匹配比例且粗差率超限，拒收 `erdc07wt` | 1 |

复算进入隔离工作树后，以 `taskset -c 44-47,60-63` 运行 Miniforge Python，并将 `PYTHONPATH` 指向该工作树以加载脚本调用的模块。脚本、两份 JSON 核对记录、全量处置 Parquet 和测试日志在 `/mnt/data3/ship_work/r4_trackline_integration_verify/`。S1 参考表在 `/mnt/data3/ship_work/sb_segment_qc_20261205/comparison/`。

## 测试

| 命令 | 结果 | 日志 |
| --- | --- | --- |
| `/opt/miniforge3/bin/pytest _common/tests` | 147 通过，2 跳过，11.68 s | `pytest-miniforge.log` |
| `/opt/miniforge3/envs/torch29/bin/pytest _common/tests` | 148 通过，1 跳过，11.70 s | `pytest-torch29.log` |

两套环境都跳过缺少本地数据的 r2 分类器测试。Miniforge 另跳过需要 Polars 的 S1 航段测试，该测试在 `torch29` 通过。测试用小数据穿过全部 r4 入口，核对改正深度、来源回退、视图清单哈希和 r3 到 r4 的审计结果。测试绑定在 CPU 60–63，复算使用 CPU 44–47、60–63 范围内的核。
