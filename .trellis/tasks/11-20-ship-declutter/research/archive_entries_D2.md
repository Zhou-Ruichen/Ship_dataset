# `ncei/code/` 归档条目（D2）

以下六个路径最后包含它们的提交均为 `841843ee999d2bfe0e58964fbdc030f581e40ebe`，即本次删除提交的父提交。可用 `git show 841843ee999d2bfe0e58964fbdc030f581e40ebe:<path>` 查看删除前内容。

| 原路径 | 用途 | 产出的产品或记录 | 最后包含提交 |
|---|---|---|---|
| `ncei/code/32_mb_round2_completeness.py` | 对照平台树文件集合与盘上文件、`.part` 残留，审计航次完整性 | `ncei/derived/mb_round2/completeness_manifest.parquet`、`.tsv` 与 `dir_listings/`；方法记录见 `ncei/docs/step15_mb_round2_processing.md` | `841843ee999d2bfe0e58964fbdc030f581e40ebe` |
| `ncei/code/41_gzip_preflight.py` | 对 round-2 多波束 gzip 文件执行 `gzip -t` 完整性预检 | `ncei/derived/mb_round2/gzip_preflight.parquet`、`.tsv` | `841843ee999d2bfe0e58964fbdc030f581e40ebe` |
| `ncei/code/41_tier_a_gapfill.py` | 平台树 inventory→diff→download→merge，支持断点续传与整航次队列顺序 | `ncei/raw_round2/platforms_tree/`、data1 同布局原始文件、`ncei/manifests/round2_download_log.parquet`；Tier C 与零估计池下载记录见 `ncei/derived/mb_round2/_runs/` | `841843ee999d2bfe0e58964fbdc030f581e40ebe` |
| `ncei/code/download_tier_a_round2.py` | 第一版 Tier A 平台树下载器，后被 `41_tier_a_gapfill.py` 取代 | Tier A 原始文件、`ncei/output/logs/tierA_resume/` 的 JSONL 记录及其合并后的下载台账 | `841843ee999d2bfe0e58964fbdc030f581e40ebe` |
| `ncei/code/__init__.py` | 旧脚本目录的 Python 包标记 | 无数据产品 | `841843ee999d2bfe0e58964fbdc030f581e40ebe` |
| `ncei/code/README.md` | 旧下载脚本索引与处理代码去向说明 | 无数据产品 | `841843ee999d2bfe0e58964fbdc030f581e40ebe` |

重启下载使用 `python -m ncei.download run`。`--raw-root` 与 `--queue-order` 已移植到现行 `diff`、`fetch`、`run` 命令；功能对照见 `.trellis/tasks/archive/2026-11/10-21-repo-reorganization/research/downloader_check.md`。

归档前已 grep 全仓与 `/mnt/data2/06-Projects/*`：四个脚本名只出现在脚本自身、历史文档和任务记录中，未发现现行导入；外部项目无这四个脚本的引用。现行下载、校验和完整性审计入口见 `ncei/download/README.md`。
