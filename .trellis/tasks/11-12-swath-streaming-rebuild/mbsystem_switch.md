# MB-System 环境切换与重跑范围

2026-11-13。在主工作树集成 `5.8.3beta16-1d9a52ce+48093946`。固定 worktree、正在运行的单元和全量输出根未改动。本次未启动重跑。

`ncei/swath/decode.py` 将 `run` 与 `points` 的默认环境改到 `ncei/derived/mbsystem_environments/5.8.3beta16-1d9a52ce+48093946/`；`sources.py` 启用 MB56，MB57 保持受支持。MB56 增读 U3 的 F，沿用 U0、空标志和原因位的质量映射及原选点规则。[EM300RAW 读取器](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbr_em300raw.c#L2239-L2246) 保存声呐质量字节，并按原始深度是否为零生成空或未标记状态。[Simrad 提取](https://github.com/dwcaress/MB-System/blob/1d9a52ce/src/mbio/mbsys_simrad2.c#L2518-L2529) 将未占用的声束槽保留为空。

`pipeline.py` 在 `cruises.parquet` 逐航次记录 `mbsystem_version` 与 `mbsystem_environment`；合并旧清单或旧 checkpoint 时，缺失的环境字段保留为旧版。旧版到新版的已验证切换可在 `--resume` 和 `--rerun-cruises` 下进行，输入根、选点、排除表和聚合参数仍需一致。切换发生时，`run_parameters.json` 更新环境并追加旧版、新版、时间和依据。依据为 [mbsystem_fix.md](mbsystem_fix.md) 的 18/18 份逐字节相同输出，覆盖 MB58、MB41、MB84、MB121、MB21、MB15。

## 清单

以 `ncei/derived/swath_format_assessment/format_expansion_census.parquet` 的 2,073 个航次为范围，将原 180 航次与含 MB56 或 MB57 的 188 航次取并集，重合 2 个，实际新增 186 个。新清单位于 `ncei/derived/swath_format_assessment/affected_cruises_mbsystem_fix.txt`；原 180 航次清单保留。字节数见同目录 `affected_cruises_mbsystem_fix.json`，GB 按 10⁹ 字节换算。

| 范围 | 航次 | GB |
| --- | ---: | ---: |
| MB56 文件 | 139 | 554.342 |
| MB57 文件 | 55 | 73.842 |
| MB56/57 文件合计 | 188 | 628.184 |
| 最终清单的全部候选文件 | 366 | 1,824.759 |
| 最终清单内新版本支持的文件 | 365 | 1,818.720 |

全量结束并提交后，从新提交的固定 worktree 使用现有绝对输入输出路径、排除表和 32 workers，传入 `--rerun-cruises /mnt/data2/00-Data/ship/ncei/derived/swath_format_assessment/affected_cruises_mbsystem_fix.txt`。

## 核对

集成后的默认解码器完整读取 NBP0603 的 MB56/MB57 一对文件。原命令与源样本见修复报告；实际结果记录在 `ncei/derived/swath_format_assessment/mbsystem_switch_decode.json`。

| 格式 | ping | 声束槽 | good | null | 无效导航 ping |
| --- | ---: | ---: | ---: | ---: | ---: |
| MB56 | 195 | 37,245 | 17,087 | 20,158 | 0 |
| MB57 | 1 | 191 | 50 | 141 | 0 |

新增 NBP0603 MB56 的 32 KiB 源前缀测试（2 ping、382 声束槽、12 good、370 null）及旧运行环境切换测试。更新的文件为 `decode.py`、`sources.py`、`pipeline.py`、`ncei/swath/README.md`，以及测试和样本来源说明。

从仓库根执行 `/opt/miniforge3/envs/torch29/bin/python -m unittest discover -s _common/tests -v`，沿用各计算库单线程设置，79 项全部通过。日志为 `ncei/derived/swath_format_assessment/tests_mbsystem_switch.log`。
