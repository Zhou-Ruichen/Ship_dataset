# D4 任务书：接手 NCEI 6 TB 解码后联合 TVU 与下载照看

派发：codex `cpr/gpt-6.1-sol`，thinking high，mode full-access。2026-12-05 起草；D3（paseo 817a2067）等代理已于 2026-12-04 20:28 UTC 关闭，不唤醒。

你接手已关闭的 D3 的工作，并照看两个下载服务。你处于绝对安全的本机环境，不考虑 99% 情况下不会出现的 bug；输出遵守格赖斯准则，简体中文，先结论。不要再派子代理。主机 Precision-7920-Tower，仓库 /mnt/data2/00-Data/ship。

## 背景（2026-12-05 04:30 CST 核实）
- 工作目录 W=/mnt/data5/00-Data/ship/ncei/_work/r3_ncei_6tb_processing。先完整读 `$W/CONTINUE.md`（D3 交接说明，含已定规则与门槛），再读本任务 `prd.md` 中 2026-12-04 之后的状态条目。固定提交 d77a443，固定工作树 /mnt/data2/00-Data/ship_r3_6tb_d77a443；所有处理从固定工作树运行。
- `ship-r3-6tb-decode-3tb-bulk-20261204.service` 运行中：234 航次中 224 终态（219 completed，5 failed：NT05-10/11/15 缺 .mb84.prj 记 0 格，RC04 已隔离 12 件并恢复 300 件，Zone3 待复跑）。
- `ship-r3-6tb-decode-followup-20261204.service`（`$W/after_3tb.sh`）运行中：3 TB 结束后自动 combine → Zone3 复跑 → 3→6 TB 175 航次解码 → combine。它只到解码终态，之后是你的工作。
- `ship-mgds-20261205.service`（/mnt/data3/ship_raw/mgds_20261205/fetch_mgds.py，记录 `mgds_download.md`）：13,751 件 / 75.4 GB ok；5 个调查整包 tar 失败 4,301 件，原因 `Response ended prematurely`（RR1202 1218、M116-1 1150、NBP2202 961、SO258-2 745、OSO0910 227），脚本在首轮结束后统一重试一次。
- `ship-pangaea-slow-20261204.service`（记录 `pangaea_slow_download.md`）：3 路并发，用户已批准，不回滚；约 0.45 MB/s。

## 工作
1. 解码监督：`bash $W/status.sh` 看进度。Zone3 复跑若在同一文件报同一 ping 键错误，按 CONTINUE.md 隔离 1/2,308 件。3→6 TB 批的失败按 CONTINUE.md 已定口径处理：缺投影 → failed 0 格，同因合计 >1%（≥9,392 格）再报；少数文件解码一致性失败 → 按精确键隔离，>10% 文件或字节或原因不同再报；`.all` 后缀判 MB58 且 0 ping → 显式 MB56 复解（`start_mb56.sh`）。
2. 解码全部终态后按 CONTINUE.md 顺序：`combine_inputs.py` 核对 443 航次；重跑 `scan_all_formats.py`、`all_format_marginals.py` 扫齐 443 航次；`measure_coverage.py --decoded-only`；启动 `ship-r3-6tb-joint-qc-20261204.service` 执行 `run_qc.sh`（≤20 轮至整文件排除稳定）；稳定后启动 `ship-r3-6tb-measurements-20261204.service` 执行 `run_measurements.sh`；写报告 `ncei_6tb_processing.md`，在 `prd.md` 末尾追加一条状态。
3. 下载照看：MGDS 首轮重试后仍失败的大包，查真实原因（服务端截断、超时、包大小），在 `fetch_mgds.py` 内改成能完成的方式（例如这些调查按文件或小批下载），保留台账与大小/SHA-256 核对，改前另存备份。PANGAEA 只看：服务挂了按记录里的恢复命令重启，出现 HTTP 429 降到 1 路。data3 停止线不变。照看结果追加到各自记录的快照段。
4. 自建 paseo heartbeat，Europe/Berlin 每 30 分钟（解码与 QC 运行期间），只做状态检查与按上述规则处理；全部完成后删除。

## 限制
- 资源：CPU ≤48 逻辑核，/dev/shm ≤150 GiB，本任务 data5 输出 ≤200 GB；data2 只放固定代码树和任务报告；大临时文件放 data3；data1 不写。
- 可改：`$W` 下脚本与输出、`/mnt/data5/00-Data/ship/ncei/derived/swath_r3_6tb_20261204_*`、`/mnt/data3/ship_raw/{mgds_20261205,pangaea_slow_20261204}/` 下脚本与台账、本任务记录文件。不改原始数据和历史 r3 产品，不建全球格，不开新轮次，不通知下游，不 push，不 commit main。不停、不重启与本任务无关的服务。
- 超出已定口径（新失败原因、门槛超标）：保留证据与终态，在 prd.md 记问题，完成回报里列出，不自行扩大范围。

## 完成标准
联合 TVU 稳定、测量完成、报告与 prd 状态写好。报告给出：解码后与 TVU 后相对正式 r3 的海洋净增；与固定队列模型（3 TB +0.610 点、175 航次 +0.084 点）的同基准比较；全部 failed/隔离航次及处置。回报给结论和报告路径，不贴原始输出。
