# NCEI 首批多波束下载

2026-11-27 21:24:39 UTC，`Precision-7920-Tower` 启动 systemd 用户服务 `ship-ncei-r3-batch1.service`。首批锁定 **34 个航次、15,217 个文件、194,923,302,546 字节**，逐文件 HTTP 长度与逐航次清单求和一致，低于 **200,000,000,000 字节**硬上限。Apache 目录估价原为 194,882,780,879 字节。原始文件写入 `/mnt/data5/00-Data/ship/ncei/raw_round2/platforms_tree/`；不改变试点数据，不启动其余 7.3 TB 或 PANGAEA 请求。

## 航次和字节

用 `increment_cruises.tsv` 与 `increment_survey_cells/` 中的中央足迹，比较原排名格/GB 前 65 个有已支持后缀的候选。排除 data1、data2、试点 data3 的原始航次、round2 平台树及 R2R 成功条目；匹配归一化航次号、MBBDB `ngdcId` 和已识别别名。按公开目录中可解码的测深文件重新计价，同相对路径只保留编号最高的版本，不取 `generated/`、辅助件、压缩包和不可公开目录。每轮重算边际净增格/GB，减去同批前序航次和试点实测占据；34 航次的中央净增并集为 **642,774 格**，约占 154,024,325 个海洋格的 **0.417 个百分点**。这是几何估计，下载后未解码或质控。

| 挂载 | 启动后可用字节（2026-11-27 21:28 UTC） | 本批写入 |
| --- | ---: | --- |
| `/mnt/data1` | 3,185,066,958,848 | 不写 |
| `/mnt/data2` | 4,745,274,126,336 | 生产 round2 台账、备份和锁 |
| `/mnt/data5` | 14,933,865,795,584 | 原始文件、续传片段、任务清单和日志 |

服务以 `Content-Length` 逐件确定实际字节；已获确切大小的文件才可进入下载，累计超过 200 GB 即停止放行。目录舍入价格不用于限额。服务启动时为 data5 预留整个 200 GB 和 400 GiB 空间停止线，下载中每 5 秒检查可用空间。抓取沿用 round2 `.part` 续传、HTTP 长度检查和 SHA-256；硬链接原子落盘，不覆盖现有原始文件。`raw_round2/.platforms_tree.lock` 防止本批两个进程共用原始目录，`round2_download_log.parquet.lock` 串行化 round2 parquet 合并，原台账保留带日期的备份。每件成功即记入 JSONL，首段和退出时合并生产台账。

## 实测和恢复

- 同时用 `http://127.0.0.1:2085` 和 `socks5h://127.0.0.1:18089`。首次 6∶6 分配，到 21:26 UTC 完成 45 件、776,732,227 字节：2085 为 40 件、688,659,461 字节，18089 为 5 件、88,072,766 字节。已完成文件的 HTTP、JSONL 和磁盘字节一致，每条代理各抽验一件 SHA-256。
- 21:27:37 UTC 改为 9∶3，共 12 个传输槽。首个 30 s 窗口 2085 为 11.70 MB/s，18089 为 1.34 MB/s；样本按约 20 MB 文件配平。小文件段实测约 0.6–0.7 MB/s。首段将生产台账从 2,869,411 行合并至 2,869,506 行。
- 初版只在线程内固定代理，21:27 的重启未逐文件保存原出口。21:33 UTC 暂停旧进程派发，等待 12 个 curl 自然退出，确认没有运行中的传输再切换。`route_migration.json` 记录当时进程、出口和片段字节。12 个片段按原出口继续（2085 九件、18089 三件）；服务器对恰好完整的片段返回 416，未发 `Content-Range`，按已核实的 HEAD 字节和实际片段大小恢复落盘。逐件核对出口、字节和 SHA-256 均一致。
- 21:35:28 UTC 上线当前版本，PID `1911595`。每个 URL 在首次请求前写入并同步 `proxy_pins.jsonl`，重试和重启续传仍用原出口；动态分配只作用于未开传文件。分段按每槽实测传输量调整，两条代理各保留至少两槽。
- 21:51 UTC 快照：已完成 **2,514 件、9.41 GB**。自启动起含切换和续传平均约 **5.9 MB/s**，余量约 185.51 GB，按此速率约需 **8.8 小时**。服务继续后台运行。
- `_common.tests.test_ncei_download` 的 22 项通过，含断点续传、完整片段的 416、服务器响应超字节拒绝、落盘竞态不覆盖和并发台账合并。另用临时文件核对跨实例重读代理归属、未知片段不换出口、备用代理不接管已绑定文件。systemd 单元通过 `systemd-analyze --user verify`，原始目标实际位于 data5。

任务目录为 `/mnt/data5/00-Data/ship/ncei/_work/r3_ncei_batch1/`。`selected_listed.json` 是初始固定清单，`content_lengths.jsonl` 保存逐文件 HEAD 结果，`file_plan.json` 与 `catalog.tsv` 是核实后的逐文件与逐航次清单。仓库副本为同目录任务记录中的 `ncei_batch1_catalog.tsv`。`download-*.jsonl` 为落盘记录，`todo.json` 为最近一次磁盘比较结果。`select_batch.py` 生成清单，`run_batch.py` 启动下载、合并台账并提供只读状态，`route_pins.py` 持久记录代理归属。使用仓库根工作目录，Python 为 `/opt/miniforge3/bin/python`。

```bash
work=/mnt/data5/00-Data/ship/ncei/_work/r3_ncei_batch1
systemctl --user status ship-ncei-r3-batch1.service
journalctl --user -fu ship-ncei-r3-batch1.service --utc
/opt/miniforge3/bin/python -I "$work/run_batch.py" --status
```

失败退出后，先看日志，再用 `systemctl --user start ship-ncei-r3-batch1.service` 恢复同一清单，保留 `.part` 和 `proxy_pins.jsonl`。2081 只在主服务已停止且需要备用时接收未绑定文件，已绑定文件等待原代理恢复：

```bash
systemd-run --user --unit=ship-ncei-r3-batch1-standby \
  --working-directory=/mnt/data2/00-Data/ship \
  --setenv=PATH=/opt/miniforge3/bin:/usr/bin:/bin --setenv=NO_PROXY= --setenv=no_proxy= \
  /opt/miniforge3/bin/python -I "$work/run_batch.py" --standby
```

完成时检查已核实大小与落盘件数相等，服务日志应显示 `complete` 和生产台账合并行数。下载服务不触发解码、质控或下游通知。
