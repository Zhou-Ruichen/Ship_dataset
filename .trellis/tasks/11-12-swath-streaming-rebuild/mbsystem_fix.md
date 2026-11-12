# MB-System MB56 / MB57 修复与回归核对

## 结论

新环境已构建于：

`ncei/derived/mbsystem_environments/5.8.3beta16-1d9a52ce+48093946/`

`mbconfig --version` 为 **5.8.3beta16**。源码基线为 `1d9a52ce076c3c3c5f0150b9bcaa30fa108c7422`，只应用上游提交 `48093946624f828e0b6a1d8d42897268814e2ba8` 的四个源码文件改动，无其他提交。`git apply --check`、实际应用、反向检查及 `git diff --check` 均通过，因此未改用 5.8.3beta29。

两个 MB56 样本、一个 MB57 样本及另外三个航次的 MB56 文件均由新环境完整读取，导航、U3、U0、F 四条命令全部退出 0。MB58、MB41、MB84、MB121、MB21、MB15 的新旧回归输出共 **18/18 份逐字节相同**，无差异字段或差异行。新环境满足本任务设定的替换核对条件；未修改旧环境或处理链配置。

## 原因与上游修复

上游 [issue #1631](https://github.com/dwcaress/MB-System/issues/1631) 报告格式 56/57 的堆缓冲区溢出。5.8.3beta13 将 `MBSYS_SIMRAD2_MAXBEAMS` 从 254 增至 256，而 `mbr_info_em300raw()` 与 `mbr_info_em300mba()` 仍声明 254。调用程序据此分配 254 个声束的数组，`mbsys_simrad2_extract()` 却清理 256 个值，造成越界写；`mb_close` 阶段的 `double free or corruption` 是该越界的后续表现。

上游 [48093946](https://github.com/dwcaress/MB-System/commit/48093946624f828e0b6a1d8d42897268814e2ba8) 将两个格式信息函数改为使用 `MBSYS_SIMRAD2_MAXBEAMS`，并把双头 EM3002 第二头的清理终点改为 `*nbath + ping->png_nbeams_max`。该修复也包含于 5.8.3beta29。

应用的文件：

- `src/mbio/mb_format.h`
- `src/mbio/mbr_em300raw.c`
- `src/mbio/mbr_em300mba.c`
- `src/mbio/mbsys_simrad2.c`

补丁保存于新环境的 `upstream-48093946.patch`。ChangeLog、手册等上游非源码改动未应用。

## 构建记录

依赖通过 Conda 从现用环境克隆到新目录，编译与链接均使用新目录内的工具和库。`ldd` 核对新 `mblist`：没有未解析动态库，也没有指向 `scs_v2_sealed_confirmation` 旧环境的依赖。

主要版本：GCC/G++ 14.4.0、CMake 4.4.2、Ninja 1.13.2、GMT 6.6.0、GDAL 3.13.2、PROJ 9.8.1、libnetcdf 4.10.1、libtirpc 1.3.7、glib 2.88.3、gzip 1.14。完整包清单为 `ncei/derived/mbsystem_fix_check/conda-packages.txt`。

```bash
root=/mnt/data2/00-Data/ship
new="$root/ncei/derived/mbsystem_environments/5.8.3beta16-1d9a52ce+48093946"
sealed="$root/ncei/derived/scs_v2_sealed_confirmation/environments/mbsystem-5.8.3beta16-1d9a52ce"
up="$root/ncei/derived/mbsystem_fix_check/upstream"

/opt/miniforge3/bin/conda create -y -p "$new" --clone "$sealed"
git -C "$up" worktree add --detach "$new/source" 1d9a52ce
git -C "$up" diff 48093946^ 48093946 -- \
  src/mbio/mb_format.h src/mbio/mbr_em300raw.c \
  src/mbio/mbr_em300mba.c src/mbio/mbsys_simrad2.c \
  > "$new/upstream-48093946.patch"
git -C "$new/source" apply --check "$new/upstream-48093946.patch"
git -C "$new/source" apply "$new/upstream-48093946.patch"

# Conda 克隆带入了旧构建缓存；在新目录内保留副本，重新生成约定构建路径。
mv "$new/build/mbsystem" "$new/build/mbsystem-sealed-1d9a52ce"
bash "$root/ncei/derived/mbsystem_fix_check/build_candidate.sh"
```

`build_candidate.sh` 记录了完整 CMake 参数：Release、共享库、GSF 开启，GUI/OpenCV/TRN/PCL/Qt/单元测试目标关闭，并加入 GMT 头文件所需的 glib include 路径。实际构建命令为 `cmake --build "$new/build/mbsystem" --parallel 8`。克隆、源码检出和最终成功构建日志分别为 `conda-clone.log`、`source-checkout-new.log`、`build_candidate.log`，均位于 `ncei/derived/mbsystem_fix_check/`。

## MB56 / MB57 完整解码

四条命令与格式评估一致，全部串行执行：

```text
mblist -I<input> -F<格式> -P1 -L0     -U3 -OMNXYzH   -X<navigation.tsv>
mblist -I<input> -F<格式> -P1 -L0 -MA -U3 -OMN#XYzH  -X<u3.tsv>
mblist -I<input> -F<格式> -P1 -L0 -MA -U0 -OMN#XYzH  -X<u0.tsv>
mblist -I<input> -F<格式> -P1 -L0 -MA -U3 -OMN#F     -X<flags.tsv>
```

表中 ping 数同时由导航行数和 U3 的 `(epoch, native_ping_counter)` 连续分组核对，两者相同。U3 包含全部声束槽，U0 包含未标记声束；F 行数在三个样本中均与 U3 相同。

| 格式 | 航次 | 退出码：导航/U3/U0/F | ping | U3 声束槽 | U0 声束 | 源包计数核对 |
| --- | --- | --- | ---: | ---: | ---: | --- |
| MB56 | NBP0603 | 0/0/0/0 | 195 | 37,245 | 17,087 | 195 ping、17,087 编码声束，一致 |
| MB56 | KM0631 | 0/0/0/0 | 700 | 133,700 | 124,031 | 124,034 编码声束 = 124,031 非零深度束 + 3 零深度空束 |
| MB57 | NBP0603 | 0/0/0/0 | 1 | 191 | 50 | 1 ping、50 编码声束，一致 |

KM0631 的三个零深度编码束位于原生 ping 2948 的源声束号 191，以及 ping 2956 的源声束号 189、190。将源包非零深度束按 `(epoch_us, ping_counter)` 分组与新 U0 比较，700/700 个 ping 的束数差异均为 0；三个零深度束保留在完整 U3 中。记录见 `ncei/derived/mbsystem_fix_check/km0631_source_reconciliation.json`。

另外三个航次的 MB56 文件：

| 航次 | 文件 | 退出码：导航/U3/U0/F | ping | U3 行 | U0 行 | F 行 |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| KM0819 | `em120-270-122224-0074.mb56.gz` | 0/0/0/0 | 54 | 10,314 | 9,430 | 10,314 |
| KM0814 | `em120-216-102829-0324.mb56.gz` | 0/0/0/0 | 43 | 8,213 | 7,407 | 8,213 |
| NBP0703 | `0304_20070415_155713_raw.mb56.gz` | 0/0/0/0 | 159 | 30,369 | 28,830 | 30,369 |

## 现支持格式的新旧回归

每种格式使用同一份解压后输入，在旧环境与新环境分别执行 `decode.py` 的导航、U3、U0 三组选项。MB84 同时复制对应的 `.mb84.prj`。所有新旧命令均退出 0；逐字节比较覆盖完整输出文件。

| 格式 | 航次 | 样本文件 | 导航行 | U3 行 | U0 行 | 三组逐字节比较 |
| --- | --- | --- | ---: | ---: | ---: | --- |
| MB58 | RR0913 | `0007_20091017_152047_RV_Revelle.all.mb58.gz` | 6 | 2,592 | 2,391 | 全部相同 |
| MB41 | HNRO05RR | `sb2100_vf.19990601-0319p.mb41.gz` | 129 | 19,221 | 15,571 | 全部相同 |
| MB84 | NT05-06 | `SBAT8160_00_2005_145_214755_oic.mb84.gz` | 25 | 3,150 | 2,362 | 全部相同 |
| MB121 | NA134 | `0109_20211203_230339_Nautilus_EM302.gsf.mb121.gz` | 72 | 31,104 | 18,975 | 全部相同 |
| MB21 | EW9609 | `9609hs.d330.mb21.gz` | 5,650 | 333,350 | 294,328 | 全部相同 |
| MB15 | B00293 | `91223-0710.sbo.mb15` | 7,480 | 142,120 | 65,649 | 全部相同 |

完整源路径、每条命令、退出码、输出路径、行数、字节数及比较结果保存在 `ncei/derived/mbsystem_fix_check/verification_results.json`；执行脚本为同目录的 `verify_candidate.py`，控制台记录为 `verification.log`，实际输出位于 `verification/`。

## 替换判断

本任务指定的 MB56、MB57、MB58、MB41、MB84、MB121、MB21、MB15 均满足核对条件：MB56/MB57 完整解码，其他六种格式回归输出逐字节相同。新环境可作为这些格式的旧环境替代候选；实际切换与全量重跑范围由主代理决定。
