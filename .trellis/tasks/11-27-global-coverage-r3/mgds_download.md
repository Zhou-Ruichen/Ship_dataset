# MGDS 多波束调查下载

**当前状态（2026-12-04 16:48 UTC）**：下载服务 `ship-mgds-20261205.service` active/running。计划含 168 个匿名公开、现行解码器支持的调查，52,851 件，合计 1,149,675,597,352 B；与 `summary.json` 相差 0 B。已下载 3 个调查、1,259 件、2,844,707,199 B；首 10 件逐件复算的大小与 SHA-256 均匹配。未见 HTTP 429/503。`IN2016_V01` 的完整 1,875,219,456 B tar 用时 562.666 s，实测 3.333 MB/s；按四路同比估算，全量约 24 h。当前 `IN2023_V01` 在并发 2 阶段下载；完成且无 429/503 后剩余队列提高到 4。

## 通路、文件与核对

- 数据通路选 `http://127.0.0.1:2085`，UA 为 `ship-bathymetry-research/1.0`。MGDS `download_accept.php` 对 `Range: bytes=0-65535` 返回完整 tar，不能用 Range 续传。通路比较因此按完整小样归档计时：直连 2,865,152 B/4.147 s，2085 为 2,865,152 B/2.488、1.955、2.051 s，2082 为 2.865 MB/2.412、4.088、6.051 s，2089 为 1.289 s，2090 为 1.216 s。2085 的重复测量快且稳定，选作下载线路。首字节时间不等同于 64 KiB Range；Range 未被服务端满足。
- 计划由 M1 `mgds_greedy.tsv` 的 `scope=supported_unqueued`、`decoder=supported`、`access=anonymous` 记录与各 dataset 的当前 XML 文件清单生成。13 个调查合并了多个 dataset UID，计划逐 UID 读取 XML 后合并。XML 未提供校验值；每个成员下载后计算 SHA-256。
- 下载按调查提交一次 Research 用途的文件选择，服务端返回 tar。程序核对 tar 成员字节与 XML `data_file_size`，提取原始 gzip 成员到 `/mnt/data3/ship_raw/mgds/<survey>/<原文件名>.gz`；压缩内容保持不变，供下游按 `.gz` 读取。tar 只作临时传输文件，成功提取后删除。每条文件台账含 tar 字节、成员名及成员字节。
- 中断或请求失败后，遗留的 `.tar.part` 和文件 `.part` 都从 0 字节重写；不对 MGDS 追加续传。首 10 件实际文件均复算 SHA-256，并与大小、台账一致，合计 24,667,125 B。

## 计划与许可

- 调查：168；文件：52,851；XML 存储字节：1,149,675,597,352 B；`summary.json`：1,149,675,597,352 B；差异：0 B。
- CC BY 4.0：35 个调查、18,917 件、581,533,418,623 B。
- CC BY-NC-SA 3.0：119 个调查、26,508 件、316,887,447,404 B。
- CC BY-NC-SA 4.0：13 个调查、6,946 件、240,571,962,927 B。
- 一项合并调查记录 CC BY 4.0 与 CC BY-NC-SA 4.0：1 个调查、480 件、10,682,768,398 B。逐文件许可和许可 URL 在计划及台账内保留。

## 服务与位置

- 用户服务：`ship-mgds-20261205.service`，`Restart=on-failure`，已启用并运行；工作目录 `/mnt/data2/00-Data/ship`；命令 `/opt/miniforge3/bin/python -I /mnt/data3/ship_raw/mgds_20261205/fetch_mgds.py`。
- 脚本：`/mnt/data3/ship_raw/mgds_20261205/fetch_mgds.py`
- XML 计划：`/mnt/data3/ship_raw/mgds_20261205/mgds_plan.json`
- 台账：`/mnt/data3/ship_raw/mgds_20261205/mgds_download_log.jsonl`
- 文件：`/mnt/data3/ship_raw/mgds/<survey>/`
- 日志：`journalctl --user -u ship-mgds-20261205.service`
- 恢复命令：`systemctl --user restart ship-mgds-20261205.service`。成功台账记录与目标文件大小用于跳过已完成项；失败文件在首轮所有调查结束后统一重试一次。
- data3 可用空间低于 2,000,000,000,000 B 时脚本停止此服务。
- 并发从 2 起；前两调查无 HTTP 429/503 后提高到 4，最多 4。Paseo heartbeat `MGDS download 2-hour monitor` 每两小时更新快照、空间和队列状态。

## 快照

- 2026-12-04 16:33 UTC：服务 active/running；首 10 件 10/10 大小与 SHA-256 复算通过，合计 24,667,125 B；`VANC07MV` 21 件 tar 为 49,068,544 B，下载 10.235 s，4.794 MB/s。第二调查 `IN2016_V01` 首轮 tar 下载中；HTTP 429/503 为 0；data3 可用空间待本轮快照补记。
- 2026-12-04 16:45 UTC：服务 active/running；最新台账 992 件成功、1,923,526,572 B，失败 0；`IN2016_V01` tar 1,875,219,456 B/562.666 s，3.333 MB/s。按四路同比估算全量约 24 h。恢复后的两项调查仍以并发 2 下载，完成后依 200 响应提高到 4。HTTP 429/503 为 0；data3 可用 15,640,726,753,280 B。
- 2026-12-04 16:48 UTC：服务 active/running；最新台账 1,259 件成功、2,844,707,199 B，失败 0；`KM0911` 已完成，`IN2023_V01` tar 正在下载。HTTP 429/503 为 0；data3 可用 15,638,632,587,264 B。

## 主代理通知

- 2026-12-04 16:45 UTC：首 10 件首报已向主代理发送，含 `IN2016_V01` 大批次实测速率和全量 ETA。
- 前 30 个调查和全部 168 个调查的通知状态待更新。
- 2026-12-04 17:02 UTC：`ship-mgds-20261205.service` active/running；台账按 `data_uid` 最新状态统计 2,653 件成功、7,107,736,627 B，最新失败 0 件；最近两小时新增成功 2,653 件、7,107,736,627 B，按完整 7,200 s 计算为 987,186 B/s（0.987 MB/s）。HTTP 429/503 均为 0；data3 可用 15,635,628,720,128 B。168 个调查中完成 4 个；贪心排序前 30 个调查尚未全部完成，全部 168 个也未完成，未发送里程碑通知。
- 2026-12-04 19:00 UTC：`ship-mgds-20261205.service` active/running；台账按 `data_uid` 最新状态统计 9,530 件成功、56,234,076,808 B，最新失败 745 件；最近两小时新增成功 7,282 件、50,551,087,571 B，按完整 7,200 s 计算为 7,020,984 B/s（7.02 MB/s）。最新失败均属 `SO258-2`，UID 3441023–3441767，原因均为 `Response ended prematurely`（HTTP 200）。台账中 HTTP 429/503 记录均为 0；data3 可用 15,565,597,356,032 B。168 个调查中完成 32 个；贪心排序前 30 个中尚缺 `RR1202`、`SO258-2`，全部调查未完成，未发送里程碑通知。
