# T3 MGDS 完整调查解码与覆盖

冻结的 130 个调查中，130 个 `completed`。已有格产品的调查覆盖 1,911,637 个 1′ 海洋格，相对正式 r3 净增 520,971 格（+0.33824 个百分点）。按调查组采用版本后，MGDS 相对 r3 净增 517,154 格（+0.33576 个百分点）。

## 快照与解码

2026-12-05 的 08:00:34 UTC 快照覆盖下载计划中的 130/168 个完整调查，共 26,411 件、182,156,366,981 B。逐 UID 取下载日志末条记录，按计划字节核对落盘长度。生产入口在读取时复算 SHA-256。

解码时间为 `2026-12-05T08:17:50Z` 至 `2026-12-05T14:45:30Z`，使用 `46f5048`，CPU `44-47,60-63`，6 个 worker。逐文件清单记录 26,396 件 `ok`、15 件 `mblist_crash`。冻结台账和解码清单共同文件的 SHA-256 与许可一致。

剩余 38 个调查留待后续增量。快照中有 26,186 件下载失败，其中归档传输提前结束 24,075 件，代理拒绝连接 2,111 件。逐 UID 证据在 `snapshots/mgds_download_exceptions.tsv`。

## 调查组与海洋覆盖

海洋格采用 GEBCO_2024 的 8/16 子格掩膜，分母为 154,024,325 格，正式 `global_grid_1min_r3` 占 30,861,187 个海洋格。归组读取冻结 NCEI 20261120、NCEI batch1、NCEI 3 TB 和本次 MGDS 清单。船名来自 `mgds_surveys.tsv`，处理版由档案记载及文件版本证据判定，补录内容见 `mgds_survey_metadata.tsv`。

采用 75 个 MGDS 版本，覆盖 1,090,835 个海洋格。共识别 78 个跨档案调查组。

| 调查组 | NCEI | MGDS | 采用 |
| --- | --- | --- | --- |
| `AT03L31` | `AT03L31` | `mgds:AT03-31` | `mgds:AT03-31` |
| `AT03L36` | `AT03L36` | `mgds:AT03-36` | `mgds:AT03-36` |
| `AT03L37` | `AT03L37` | `mgds:AT03-37` | `mgds:AT03-37` |
| `AT03L46` | `AT03L46` | `mgds:AT03-46` | `AT03L46` |
| `AT07L12` | `AT07L12` | `mgds:AT07-12` | `AT07L12` |
| `AT07L13` | `AT07L13` | `mgds:AT07-13` | `AT07L13` |
| `AT07L14` | `AT07L14` | `mgds:AT07-14` | `AT07L14` |
| `AT07L15` | `AT07L15` | `mgds:AT07-15` | `AT07L15` |
| `AT07L16` | `AT07L16` | `mgds:AT07-16` | `AT07L16` |
| `AT07L17` | `AT07L17` | `mgds:AT07-17` | `AT07L17` |
| `AT07L19` | `AT07L19` | `mgds:AT07-19` | `AT07L19` |
| `AT07L20` | `AT07L20` | `mgds:AT07-20` | `AT07L20` |
| `AT07L25` | `AT07L25` | `mgds:AT7-25` | `AT07L25` |
| `AT11L03` | `AT11L03` | `mgds:AT11-03` | `AT11L03` |
| `AT11L07` | `AT11L07` | `mgds:AT11-07` | `AT11L07` |
| `AT11L15` | `AT11L15` | `mgds:AT11-15` | `AT11L15` |
| `AT11L23` | `AT11L23` | `mgds:AT11-23` | `mgds:AT11-23` |
| `AT11L24` | `AT11L24` | `mgds:AT11-24` | `mgds:AT11-24` |
| `AT11L31` | `AT11L31` | `mgds:AT11-31` | `AT11L31` |
| `AT11L32` | `AT11L32` | `mgds:AT11-32` | `AT11L32` |
| `AT3L10` | `AT3L10` | `mgds:AT03-10` | `AT3L10` |
| `AT3L23` | `AT3L23` | `mgds:AT03-23` | `mgds:AT03-23` |
| `AT3L56` | `AT3L56` | `mgds:AT03-56` | `mgds:AT03-56` |
| `AT3L58` | `AT3L58` | `mgds:AT03-58` | `mgds:AT03-58` |
| `KN145L12` | `KN145L12` | `mgds:KN145-12` | `mgds:KN145-12` |
| `KN145L17` | `KN145L17` | `mgds:KN145-17` | `mgds:KN145-17` |
| `KN145L19` | `KN145L19` | `mgds:KN145-19` | `mgds:KN145-19` |
| `KN145L4` | `KN145L4` | `mgds:KN145-04` | `KN145L4` |
| `KN147L1` | `KN147L1` | `mgds:KN147-01` | `mgds:KN147-01` |
| `KN147L2` | `KN147L2` | `mgds:KN147-02` | `mgds:KN147-02` |
| `KN151L2` | `KN151L2` | `mgds:KN151-02` | `KN151L2` |
| `KN151L3` | `KN151L3` | `mgds:KN151-03` | `mgds:KN151-03` |
| `KN158L5` | `KN158L5` | `mgds:KN158-05` | `mgds:KN158-05` |
| `KN159L5` | `KN159L5` | `mgds:KN159-05` | `mgds:KN159-05` |
| `KN159L7` | `KN159L7` | `mgds:KN159-07` | `mgds:KN159-07` |
| `KN161L04` | `KN161L04` | `mgds:KN161-04` | `mgds:KN161-04` |
| `KN161L06` | `KN161L06` | `mgds:KN161-06` | `KN161L06` |
| `KN161L07` | `KN161L07` | `mgds:KN161-07` | `mgds:KN161-07` |
| `KN162L07` | `KN162L07` | `mgds:KN162-07` | `mgds:KN162-07` |
| `KN162L09` | `KN162L09` | `mgds:KN162-09` | `mgds:KN162-09` |
| `KN162L11` | `KN162L11` | `mgds:KN162-11` | `KN162L11` |
| `KN162L12` | `KN162L12` | `mgds:KN162-12` | `KN162L12` |
| `KN162L13` | `KN162L13` | `mgds:KN162-13` | `mgds:KN162-13` |
| `KN162L15` | `KN162L15` | `mgds:KN162-15` | `mgds:KN162-15` |
| `KN162L17` | `KN162L17` | `mgds:KN162-17` | `KN162L17` |
| `KN162L19` | `KN162L19` | `mgds:KN162-19` | `KN162L19` |
| `KN162L20` | `KN162L20` | `mgds:KN162-20` | `KN162L20` |
| `KN166L07` | `KN166L07` | `mgds:KN166-07` | `KN166L07` |
| `KN166L08` | `KN166L08` | `mgds:KN166-08` | `KN166L08` |
| `KN166L11` | `KN166L11` | `mgds:KN166-11` | `KN166L11` |
| `KN166L14` | `KN166L14` | `mgds:KN166-14` | `KN166L14` |
| `KN172L05` | `KN172L05` | `mgds:KN172-05` | `KN172L05` |
| `KN172L07` | `KN172L07` | `mgds:KN172-07` | `KN172L07` |
| `KN172L09` | `KN172L09` | `mgds:KN172-09` | `KN172L09` |
| `KN172L15` | `KN172L15` | `mgds:KN172-15` | `KN172L15` |
| `KN172L16` | `KN172L16` | `mgds:KN172-16` | `KN172L16` |
| `KN172L17` | `KN172L17` | `mgds:KN172-17` | `KN172L17` |
| `KN173L01` | `KN173L01` | `mgds:KN173-01` | `KN173L01` |
| `KN176L01` | `KN176L01` | `mgds:KN176-01` | `KN176L01` |
| `KN176L04` | `KN176L04` | `mgds:KN176-04` | `KN176L04` |
| `KN177L02` | `KN177L02` | `mgds:KN177-02` | `KN177L02` |
| `KN179L01` | `KN179L01` | `mgds:KN179-01` | `KN179L01` |
| `KN179L02` | `KN179L02` | `mgds:KN179-02` | `KN179L02` |
| `KN179L03` | `KN179L03` | `mgds:KN179-03` | `KN179L03` |
| `KN179L04` | `KN179L04` | `mgds:KN179-04` | `KN179L04` |
| `KN179L05` | `KN179L05` | `mgds:KN179-05` | `KN179L05` |
| `KN180L01` | `KN180L01` | `mgds:KN180-01` | `KN180L01` |
| `KN180L02` | `KN180L02` | `mgds:KN180-02` | `KN180L02` |
| `KN182L02` | `KN182L02`、`KN182L03` | `mgds:KN182-02`、`mgds:KN182-03` | `KN182L03` |
| `KN182L05` | `KN182L05` | `mgds:KN182-05` | `KN182L05` |
| `KN182L07` | `KN182L07` | `mgds:KN182-07` | `KN182L07` |
| `KN182L08` | `KN182L08` | `mgds:KN182-08` | `KN182L08` |
| `KN182L09` | `KN182L09` | `mgds:KN182-09` | `KN182L09` |
| `KN182L10` | `KN182L10` | `mgds:KN182-10` | `KN182L10` |
| `KN182L11` | `KN182L11` | `mgds:KN182-11` | `KN182L11` |
| `KN182L12` | `KN182L12` | `mgds:KN182-12` | `KN182L12` |
| `KN182L13` | `KN182L13` | `mgds:KN182-13` | `KN182L13` |
| `RB9702` | `RB9702` | `mgds:RB9702-3` | `mgds:RB9702-3` |

以正式 r3 与全部三个 NCEI 解码输入的海洋格并集为参照，采用调查组版本后的联合覆盖新增 502,938 格，因替换 NCEI 版本减少 47 格，净变化 +502,891 格（+0.32650 个百分点）。

每项许可的净增为该许可所采用版本的海洋格并集减去正式 r3。独占格再扣除其他许可所采用版本的海洋格。

| 许可 | 冻结调查 / 采用版本 | 采用版本海洋格 | r3 净增格 | 独占海洋格 | r3 净增独占格 |
| --- | ---: | ---: | ---: | ---: | ---: |
| CC BY 4.0 | 20 / 19 | 307,508 | 254,286 | 305,800 | 253,847 |
| CC BY-NC-SA 3.0 | 102 / 48 | 742,700 | 238,646 | 741,028 | 238,208 |
| CC BY-NC-SA 4.0 | 8 / 8 | 42,341 | 24,661 | 42,298 | 24,660 |

相对 r3 的净增中，439 格至少由两项许可覆盖。逐许可交集和独立于 NCEI 的格数见 `mgds_coverage.json`。

## 解码异常

有源 ping 且无采用声束 1,002 件、`mblist` 异常退出 15 件、解码为 0 个源 ping 6 件。

候选处置 0 件，候选格式覆盖 0 件。格式覆盖候选逐件复解并核对源 ping、导航和原生质量标记。原始异常 checkpoint 在 `diagnostics/original_checkpoints/`，逐件错误与格式探测在 `diagnostics/`。

## 产物与续跑

产物根为 `/mnt/data3/ship_work/r4_mgds_swath/`。`swath/` 保留航次格、文件格、清单、运行参数和完成标记。`survey_groups_mgds_snapshot.parquet` 记录采用版本，`mgds_survey_coverage.tsv` 记录逐调查覆盖。两份候选规则分别是 `mgds_candidate_file_dispositions.tsv` 和 `mgds_candidate_format_overrides.tsv`。

新一批下载完成后，用新冻结台账原子替换 `mgds_resume_ledger.jsonl`，保留这份快照和既有记录。以同一路径运行 `bash run_decode.sh --cruises <新增完整调查 ID>`，`--resume` 会复用已有完成标记。候选规则的验证使用独立输出根，以满足生产入口的续跑参数一致性。
