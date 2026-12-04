# PANGAEA 低速下载状态

**当前状态（2026-12-04 16:00 Europe/Berlin）**：服务 active/running，完整计划已生成：216 个 DOI、147,512 件支持格式数据。台账按 URL 取最新状态后有 1,414 件成功、11,723,474,947 字节、涉及 3 个 DOI；余 146,098 件，已知字节量 4.847 TB，另有 6,245 件未标大小。最近两小时完成 52 件、1,029,307,334 字节，速率 0.143 MB/s；按此速率估算约 392 天，至 2028-01-01。新批次前十件大小与 SHA-256 均为 10/10 匹配。此前 10 条 textfile HTTP 503 失败记录均已恢复，216 个 DOI 均有 textfile；数据文件未见失败或跳过，未见 429。

## 运行参数

- 清单：`/mnt/data3/ship_raw/pilot_20261127/pangaea_rank.tsv`，按原表顺序；格式来自 `pangaea_format_files.parquet`，只下载 `.all`、`.kmall`，不下载 `.s7k` 和其他格式。官方 DOI textfile 用于枚举 Binary 文件名、大小和 MD5。
- 直连与 `http://127.0.0.1:2085` 均完成 64 KiB Range。直连首字节 1.697 s；2085 首字节 0.836 s，选用 2085。未使用 2082、2088、2089、2090。
- 3 路并发（2026-12-05 用户批准）；全局请求间隔 10 s，磁带轮询至少 60 s；429 从 300 s 起指数退避，最高 3,600 s。连续 24 h 无 429 后间隔降至 6 s，脚本会记录调整时间。
- 失败文件记录 `failed` 并继续；队列完成后统一重试一次。HTTP 401 的 DOI 记录为 `skipped`。
- 已观察到多个 DOI textfile 连续 HTTP 503。脚本将单 DOI textfile 失败记为 `failed` 并继续；完成 DOI 元数据首轮枚举后，立即对失败 DOI 统一重试一次。仍失败的 DOI 会在二进制队列完成后随 systemd 自动重启再次请求。
- 新工作目录优先复用试点目录中已有的官方 textfile 快照；`958969` 已在试点缓存中，加入队列重建。

## 服务与文件

- 用户服务：`ship-pangaea-slow-20261204.service`，`Restart=on-failure`，已启用。
- 脚本：`/mnt/data3/ship_raw/pangaea_slow_20261204/fetch_pangaea.py`
- 队列：`/mnt/data3/ship_raw/pangaea_slow_20261204/pangaea_plan.json`
- 新台账：`/mnt/data3/ship_raw/pangaea_slow_20261204/pangaea_download_log.jsonl`
- 原始数据：`/mnt/data3/ship_raw/pangaea/<DOI 后缀>/`
- 服务日志：`journalctl --user -u ship-pangaea-slow-20261204.service`

恢复命令：`systemctl --user restart ship-pangaea-slow-20261204.service`。脚本读取缓存的 textfile，并从新台账中的成功记录续传；原试点目录脚本和台账保持不变。

## 心跳快照

- 2026-12-04 12:00 Europe/Berlin：服务 active/running；1,336 件、10,158,978,907 字节已有记录并核对大小，2 个 DOI；新批次首件尚未完成；data3 可用 15,646,858,661,888 字节；429 0，failed 0。
- 2026-12-04 12:07 Europe/Berlin：DOI `983169` textfile 连续 503 后服务自动重启；新版脚本会隔离该 DOI 并在整队列结束后再次请求；其余 DOI 继续扫描；data3 可用 15,646,851,395,584 字节。

- 2026-12-04 14:05 Europe/Berlin：服务 active/running；成功 1,364 件、10,735,053,425 字节、3 个 DOI；最近 2 h 28 件、576,074,518 字节（0.080 MB/s）；failed URL 10，skipped 0，429 0；data3 可用 15,646,183,563,264 B。

## 主代理进度通知

- 首批十件首报已于 2026-12-04 14:03 Europe/Berlin 发送；当时新批次完成 26 件、完成 1 个新 DOI。下一次 DOI 进度通知在新批次累计完成 11 个唯一 DOI 时发送。
- 2026-12-04 14:05 Europe/Berlin：服务 active/running；成功 1,364 件、10,735,053,425 字节、3 个 DOI；最近 2 h 28 件、576,074,518 字节（0.080 MB/s）；failed URL 10，skipped 0，429 0；data3 可用 15,646,183,563,264 B。
- 2026-12-04 16:00 Europe/Berlin：服务 active/running；URL 去重后成功 1,414 件、11,723,474,947 字节、3 个 DOI；最近 2 h 52 件、1,029,307,334 字节（0.143 MB/s）；当前失败数据 URL 0、skipped 0，历史 textfile 失败记录 10 条且均已恢复；429 0；data3 可用 15,645,191,905,280 B。

- 2026-12-04 17:17 Europe/Berlin：并发改为 3 路。`fetch_pangaea.py` 采用最多 3 个在途任务的线程池，保留全局请求间隔、429 指数退避与 24 h 无 429 后降至 6 s、两轮重试、401 embargo 跳过、台账 flock、SHA-256/MD5/大小核对。改前备份 `fetch_pangaea.before_3workers_20261205.py`。`/tmp` 下 `python -I` 导入检查通过。服务于 2026-12-04 17:16:51 Europe/Berlin 重启，active/running；PID 3237095。启动队列统计 147,512 件、1,449 件已完成、146,063 件待处理。17:16:55、17:17:05、17:17:15 三个不同 URL 进入磁带调取，确认三路同时工作；完成件台账记录将标记 `slow-1` 至 `slow-3`。重启后 1 h、6 h 速率与件数待时间窗到达后记录。Paseo heartbeat 每 2 h 检查服务、最近 2 h 速率、失败、429、data3 空间、并发与重复 URL，并按阈值执行降并发/停服务和通知主代理。
- 2026-12-04 17:20 Europe/Berlin：并发核对，计划 147,512 个 URL 全部唯一；台账当前数据 URL 最新状态 failed 0，429 0；data3 可用 15,644,484,694,016 B（15.64 TB）。
- 2026-12-04 18:00 Europe/Berlin：heartbeat；服务 active/running，PID 3237095，3 个 worker；最近 2 h 成功 93 件、1,846,904,312 B，0.257 MB/s，为单路记录的 0.15 MB/s 的 1.71 倍。重启后已成功 58 件、1,159,765,812 B，58 条均有 SHA-256，目标文件大小与台账一致，成功 URL 重复 0；当前日志中 3 个不同文件 URL 正在轮询磁带。计划 147,512 个 URL 唯一、重复 0。近 24 h 台账 HTTP 429 为 0，服务日志 rate-limit 事件 0。台账按 URL 最新状态有 10 条 textfile 503 failed，均有本地 textfile 缓存；数据文件 URL 最新 failed 0。data3 可用 15,633,109,975,040 B（15.63 TB）。重启时间为 17:16:51，当前运行 43 min 41 s；1 h 端到端检查点尚未到达。
- 2026-12-05 01:01 CST：本会话旧 heartbeat 按当时有效规则执行了并发回滚；主代理确认用户已于 2026-12-05 批准并发 3，照看已移交 P2（paseo `2c37b4ae`，heartbeat `6c57f13f`）。

- 2026-12-04 18:05:02 Europe/Berlin（2026-12-05 01:05:02 CST）：恢复 3 路版本并重新部署，服务 active/running，PID 3313742。脚本 `/mnt/data3/ship_raw/pangaea_slow_20261204/fetch_pangaea.py` 已另存恢复副本 `fetch_pangaea.3workers_20261205.py`；`/tmp` 下 `python -I` 导入检查通过。日志在 01:05:05、01:05:16、01:05:25 CST 显示三个不同 URL 进入磁带调取，三路在途已确认。heartbeat `6c57f13f` 已替换为 `d84f173e`，加入源码 3 worker 与日志多路在途核对；不符时报告用户，不自行回滚。重启后 6 h 速率统计从本次重新部署时间起算。
- 2026-12-04 20:00 Europe/Berlin：heartbeat；服务 active/running，PID 3313742，脚本含 `ThreadPoolExecutor(max_workers=3)`；日志 03:00:08 CST 时 URL `0181` 尚在第 2 次磁带等待，`0182` 尚在第 2 次等待，`0183` 已进入第 2 次等待，三路重叠。最近 2 h 成功 160 件、3,213,692,622 B，0.446 MB/s；近 24 h 台账 HTTP 429 0、服务日志 rate-limit 0；data3 可用 15,567,408,992,256 B（15.57 TB）。计划 URL 147,512/147,512 唯一；本次重启以来成功 155 件、3,114,069,164 B，slow-1/2/3 分别 52/52/51 件，SHA-256 缺失 0，成功 URL 重复 0。台账按 URL 最新状态 10 条 textfile 503 failed，均有本地缓存；数据 URL 最新 failed 0。自 2026-12-04 18:05:02 Europe/Berlin 重新部署运行 1 h 55 min，6 h 端到端检查点尚未到达。
