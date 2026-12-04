# 多来源 swath 输入：MGDS/PANGAEA 接入、跨档案去重与处理规则入库

2026-12-05 用户批准。父任务 `11-27-global-coverage-r3`。执行：A1（codex `cpr/gpt-6.2-sol`，high，full-access）。用户明确要求：代码可读、模块化，不要形成补丁乐园。

## 目标

r4 的多波束输入来自三个档案：NCEI（`platforms_tree` 台账）、PANGAEA、MGDS。这次 NCEI 6 TB 增量的若干处理规则写在 data5 的一次性脚本里，PANGAEA 在 `ncei/swath/sources.py` 里以 `pangaea:` 前缀特判接入，MGDS 还没有入口。做完后，三个档案经同一个 `python -m ncei.swath run` 入口进入解码，人工判定以显式数据表输入，r4 不再需要拼接脚本。

## 一、处理规则改成显式输入表

现状（只读参考，属 D4，不要改动或删除）：`/mnt/data5/00-Data/ship/ncei/_work/r3_ncei_6tb_processing/`
- 按精确文件键隔离：`decode_file_isolations/3tb/RC04/file_dispositions.tsv`（列 filekey、file_ordinal、relpath、source_path、raw_bytes、disposition、reason），靠单独的 `prepare_isolated.py` / `run_isolated.sh` 另跑一个输出根，再由 `combine_inputs.py` 合并。
- 按精确文件键强制格式：NBP1208 的 `.all.gz` 显式 MB56（`redecode_mb56.py`、`start_mb56.sh`，输出 `swath_r3_6tb_20261204_mb56/`），证据 `nbp1208_diagnosis/`、`all_format_scan/`。
- 缺投影的米制 MB84 记 failed、0 格（`missing_projections.py`），这个规则已在生产代码里，只需确认。

要求：
- `run` 接受两张表：文件处置表（排除的文件及理由）和格式覆盖表（文件 → MB 格式及理由），键与 `files.parquet` 的身份一致。被排除的文件仍出现在 `files.parquet`，带状态与理由；航次照常由其余文件生成格。路径和 SHA-256 写入 `run_parameters.json`，`--resume` 检查一致性，与现有 `--exclude-pings` 的处理方式保持一致。
- 本轮已有的判定（RC04 12 个文件、NBP1208 122 个文件、REM-02MV 的 swath_boxavg 产物）转写成这两张表，放进仓库里合适的配置位置，作为 r4 的初始规则。
- 核对标准：用新入口在 data3 的新输出根上重跑 RC04 与 NBP1208，航次格与 data5 现有的 `swath_r3_6tb_20261204_isolated/RC04`、`swath_r3_6tb_20261204_mb56/NBP1208` 逐值一致（原 23 列加四分位数）。

## 二、统一档案来源入口

- 现在 `source_family`、`pangaea_sources`、`downloaded_cruises` 各自按档案特判。整理成每个档案一个读取函数：输入（台账，根目录），输出同一种 `Source` 列表。pipeline 只消费统一的来源列表，档案差异不扩散到 pipeline、aggregation、points、qc。不要为三个档案引入类层次或注册框架，一个模块内的小函数加一个字典就够。
- 航次 ID 在多档案时要能区分来源（PANGAEA 现用 `pangaea:<DOI 后缀>`），沿用或统一这一约定；已发布产品里的 NCEI 航次 ID 不变。
- MGDS：数据 `/mnt/data3/ship_raw/mgds/<survey>/`（目前都是 `.gz` 单文件，例如 `.gsf.gz`、`.mb32.gz`），台账 `/mnt/data3/ship_raw/mgds_20261205/mgds_download_log.jsonl`（每个 `data_uid` 取最新一条，`status=ok`，带 path、bytes、sha256、license），计划 `mgds_plan.json`，清单与排序 `ncei/derived/coverage_20261127/mgds_inventory/`（`mgds_greedy.tsv`、`mgds_surveys.tsv`）。MGDS 文件名后缀很多是 MB-System 格式号，按现有 `format_of` 的规则识别，识别不了的进 census 的不支持列表。
- PANGAEA：数据 `/mnt/data3/ship_raw/pangaea/<DOI 后缀>/`，台账 `/mnt/data3/ship_raw/pangaea_slow_20261204/pangaea_download_log.jsonl`（试点台账见 `/mnt/data3/ship_raw/pilot_20261127/`）。
- 只读取成功且大小、SHA-256 与台账一致的文件；下载仍在进行，未完成的文件跳过。许可信息（MGDS 的 CC BY / CC BY-NC-SA）带进 `files.parquet` 或航次表，r4 要把 MGDS 作为可分离的来源层。
- 修改 `ncei/swath/README.md` 的相应章节，删掉被取代的说明，不另起文档。

## 三、跨档案去重

同一次调查可能同时在 NCEI 与 MGDS（或 PANGAEA）里，编号不同、文件可能相同也可能是不同处理版本。留一航次比较要求一次调查只算一票，同一批声束也不能重复计入格。
- 先用解码后的 `files.parquet`（船、声呐、ping 时间范围、字节、SHA-256）和 `cruises.parquet` 判同：内容相同的文件只保留一份；同船、同声呐、ping 时间区间重叠的视为同一调查，归到一个调查组。只比编号不够（MGDS 168 个调查与 NCEI 航次编号直接比对为 0 重合）。
- 同一调查组内有多个版本时，沿用 swath 现有的版本优先级（处理版优先于原始），记录取舍。
- 产出一张调查组表（档案、航次 ID、组 ID、判同依据、采用与否），供 r4 的联合 TVU 和覆盖核算使用；在 `ncei.swath qc` 中让留一参照按组而不是按航次 ID 计票。NCEI 内部本轮不需要改，按组计票时 NCEI 单档案结果应与现状一致，用一个最小测试固定这一点。

## 四、试解码

- MGDS 已下完的调查中取约 10 个（覆盖 GSF、MB32/MB41/MB57/MB58 等不同格式，优先 `mgds_greedy.tsv` 排名靠前、`decoder=supported` 的），PANGAEA 取 2–3 个 DOI，用新入口解码到 `/mnt/data3/ship_work/swath_multi_archive_20261205/`。
- 报告每个调查的文件状态、格数、相对正式 r3（`ncei/derived/global_grid_1min_r3/`）的净增格，与 `mgds_greedy.tsv` 的模型净增比较；跑一次跨档案判同，报告 MGDS 与 NCEI（r3 swath 20261120 与本轮 6 TB 已完成部分）的同调查组。

## 代码要求

- 读懂 `ncei/swath/{sources,pipeline,cli,decode,selection}.py` 与 README 后再动手；改在问题所在的共享位置，不在调用方各加一段。
- 规则用数据表表达，不用代码分支或硬编码航次名。被取代的代码就地删除；只为已关闭试点服务的旧参数（如 `--pangaea-root`）可以替换，不保留并行的两套入口。
- 不新增依赖，不在仓库根目录放脚本，不提交备份文件。一次性分析脚本放本任务 `research/` 或 data3。
- 每个新逻辑留一个最小测试（`_common/tests/`）。按 AGENTS.md 只从 `/tmp` 做导入检查和你新增或受影响的测试，不跑全套。
- 可以在 main 提交，提交信息说明行为变化；不 push。

## 限制

- 不碰 D4（paseo e8e560af）的范围：`/mnt/data5/00-Data/ship/ncei/_work/`、`swath_r3_6tb_*` 输出、固定工作树 `/mnt/data2/00-Data/ship_r3_6tb_d77a443`、所有 systemd 服务（下载服务正在写 MGDS/PANGAEA 台账，只读）。
- CPU ≤8 逻辑核，`/dev/shm` ≤40 GiB，内存 ≤100 GB。输出放 data3，data2 只放代码和任务记录，data1 不写。
- 不改 r3 产品，不建 r4 格，不通知下游。
- 与外侧声束任务（A2，`12-05-swath-outer-beam-bias`）的分工：A2 只读产品、在任务目录和 data3 写分析，不改 `ncei/swath`；若 A2 需要解码字段（如横向距离），由你在本任务里加，A2 会在父任务 prd 里提出。

## 完成标准

两张规则表可用并通过 RC04、NBP1208 逐值核对；三档案经同一入口解码；调查组表生成，qc 按组计票且 NCEI 单档案结果不变；试解码报告写入本目录 `result.md`；README 更新；父任务 `prd.md` 追加一条状态。
