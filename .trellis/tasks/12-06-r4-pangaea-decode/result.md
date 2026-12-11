# PANGAEA 完整数据集解码与 1′ 海洋覆盖

两条 Maria S. Merian 航次的 1,136 件原始测深文件全部通过字节和 SHA-256 核验，两个 DOI 均完成生产解码。航次格并集覆盖 **67,045** 个 1′ 海洋格，相对正式 r3 净增 **52,407 格（+0.03403 个百分点）**，相对 `r3 + D4 NCEI 6 TB + T3 MGDS 130 调查` 并集净增 **51,292 格（+0.03330 个百分点）**。两个调查均采用 PANGAEA 版本。数据许可均为 CC BY 4.0。

## 下载快照与许可

日志快照截点为 `2026-12-05 17:37:58 UTC`（`18:37:58 CET`），末条记录为 `17:33:45.392605 UTC`。先按文件长度复制追加日志，再读取计划。按 DOI 和文件 URL 取快照末条记录，要求 DOI 的全部计划件均为 `ok`，落盘字节与日志相同，且日志有 SHA-256。生产入口复算 SHA-256，事后以 URL 逐件核对冻结台账和生产清单中的 DOI、字节、摘要及许可，1,136 件全部匹配。

- 候选清单 216 个 DOI。下载计划覆盖其中 203 个，含 144,546 件 `.all`、2,966 件 `.kmall`。快照内 2 个 DOI 已齐，3 个部分到齐，198 个尚无成功文件记录。13 个未纳入此下载计划的 DOI 均为 Polarstern 的 `.s7k`，候选清单共列 3,304 件；当前生产管线将 `.s7k` 标为不支持。
- 三个部分到齐的 DOI 是 `957925`（1,000/1,225）、`958969`（1,335/1,450）和 `972142`（1/556）。本次只读取两个完整 DOI 的原始测深文件。
- 完整以下载计划中的测深文件为单位。`939822` 的元数据另列 2 件 `.asvp` 和 1 件 `svp.zip` 声速剖面附件。`956743` 是工作区原始数据集，DOI `956744` 是元数据列出的关联处理版。两份 DOI 发布者 textfile 已随快照保存，保留引用、许可链接和航次元数据。

| PANGAEA DOI | 航次 | 文件 | 字节 | 格式 | 许可 |
| --- | --- | ---: | ---: | --- | --- |
| `10.1594/PANGAEA.939822` | MSM58/2 | 719 | 16413194084 | Kongsberg EM 122 `.all` / MB58 | CC BY 4.0 |
| `10.1594/PANGAEA.956743` | MSM82/2 | 417 | 8,221,196,514 | Kongsberg EM 122 `.all` / MB58 | CC BY 4.0 |
| 合计 | 2 | 1,136 | 24,634,390,598 | MB58 | CC BY 4.0 |

## 覆盖与调查归组

GEBCO_2024 掩膜以 16 个 15″ 子格中至少 8 格高程小于 0 m 判定 1′ 海洋格，分母为 **154,024,325**。从正式 `global_grid_1min_r3` 的 18 个纬带读得 30,861,187 个海洋格。联合参照采用 D4 首批、3 TB、3→6 TB 三批联合 TVU 保留格和 T3 全部 130 个调查的生产格。两者各自覆盖 4,078,245 和 1,911,637 个海洋格，与 r3 取并集后为 33,327,775 格（21.63799%）。D4 改用联合 TVU 前的解码格时，本批净增仍为 51,292 格。

| 航次 | 海洋格 | 相对正式 r3 净增 | 相对联合参照净增 |
| --- | ---: | ---: | ---: |
| MSM58/2 | 43,687 | 35,624 | 35,331 |
| MSM82/2 | 23,358 | 16,783 | 15,961 |
| 并集 | **67,045** | **52,407** | **51,292** |

PANGAEA 与 r3、D4、T3 分别同格 14,638、248、2,076 格。D4 和 T3 在 r3 覆盖之外合计再扣除 1,115 个 PANGAEA 海洋格。加入本批后，联合参照覆盖 33,379,067 格（21.67130%）。

使用 `ncei.swath survey-groups` 对 r3 的 NCEI 解码清单、D4 三批、T3 和本批共 2,834 个档案航次归组。以同字节数和 SHA-256，或同船、同声呐且 UTC ping 时段相交，相连的航次归为一组。两个 PANGAEA DOI 各自单独成组，跨档案重复组为 0。船名清单另核对到 14 个 NCEI Maria S. Merian 航次，其 ping 时段与本批两条航次均无交集，T3 无该船。Sonne 在 NCEI 和 T3 分别有 10 和 5 个调查记录，Polarstern 在两套解码清单的船名核对中均无记录。Sonne 的 SO273 在 PANGAEA 仅完成 1/556 件；PANGAEA 的 Sonne、Polarstern 均无完整 DOI 进入本批归组。逐调查证据见 `german_vessel_reference_surveys.tsv` 和 `pangaea_survey_groups.tsv`。

## 解码与异常

生产命令于 `2026-12-05 17:39:49–17:50:47 UTC` 执行。代码提交 `9b13e13cc517523d29b0ef65da7de62217fb41cc`，MB-System `5.8.3beta16-1d9a52ce+48093946+readfix`，CPU `32-47`，8 个 worker，沿用 T3 的坏 ping 排除表和生产选择规则。两个调查共解码 295,007 个源 ping，采用 109,298,938 个声束。文件状态为 `ok` 1,136，`mblist_crash`、`failed`、`unsupported` 及下载核验差异均为 0。

- 4 个 `ok` 文件有 0 个源 ping。PANGAEA 对这些文件均标注 `file possibly corrupted`。逐件从文件头读至末尾，均可按原生数据报长度完整分帧，包含 `0x50` 导航数据报，`0x44` 和 `0x58` 测深数据报均为 0。4 件均产出 0 格。有源 ping 且无采用声束的文件为 0。
- 另有 38 件的生产 ping 数比发布元数据多 1–3 个，合计多 50 个。逐件计数原生测深数据报，与生产 ping 数全部一致。
- 候选文件处置 **0** 件，候选格式覆盖 **0** 件。原始检查点在 `diagnostics/original_checkpoints/`，逐件证据见 `decode_exceptions.tsv`、`diagnostics/flagged_em122_datagrams.tsv` 和 `diagnostics/archive_ping_count_datagrams.tsv`。

## 产物与增量续跑

工作根为 `/mnt/data3/ship_work/r4_pangaea_swath/`。`snapshots/20261205T173758Z/` 保留冻结计划、日志、完整 DOI 台账和两份许可元数据。`swath/` 保留逐文件清单、航次格、文件格、运行参数和 `_completed/`。`analysis/20261205T173758Z/` 保存覆盖计算、调查组和逐调查表。分箱范围、格唯一性、正深度、海洋分母和参照产品计数已在同一次覆盖计算中核对。

```bash
cd /mnt/data2/00-Data/ship
work=/mnt/data3/ship_work/r4_pangaea_swath
# 下载有新增完整 DOI 后，冻结新快照并续跑
bash "$work/resume.sh"
# 用保留的调查归组复算本次覆盖
shot="$work/snapshots/20261205T173758Z"
bash "$work/run_isolated.sh" python -u "$work/coverage.py" "$shot" "$work/analysis/20261205T173758Z"
# 如需重建归组及覆盖，写到新分析目录
bash "$work/run_analysis.sh" "$shot" "$work/analysis/20261205T173758Z_replay"
```

`resume.sh` 原子更新固定路径 `pangaea_resume_ledger.jsonl`，再用标准 `ncei.swath run --archive pangaea ... --resume` 处理完整 DOI。用原快照实际复跑该入口，跳过了两条已完成航次，返回 0。解码与核算在只读挂载的主仓和原始数据上运行，`TMPDIR` 和 scratch 位于工作根的 `_scratch/`，`bwrap` 将私有 `_scratch/shm` 挂为进程的 `/dev/shm`。结束时该目录为空。下载服务前后均为 `active`，PID `3313742`，重启计数为 0。
