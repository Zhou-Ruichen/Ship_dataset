# MB-System GSF、KMALL 与空测深记录修补

## 状态与路径

三项读取修补已在临时 Release 和 AddressSanitizer 构建中完成核对。正式新环境尚未创建：首次 `conda create --clone` 与环境目录整理命令被权限层拒绝，整条命令未执行。现用环境 `ncei/derived/mbsystem_environments/5.8.3beta16-1d9a52ce+48093946/` 未改动。

拟建版本名与路径：

`ncei/derived/mbsystem_environments/5.8.3beta16-1d9a52ce+48093946+readfix/`

当前可复现材料：

- 源码：`/tmp/claude-mbsystem-patch/work/`，基线 `1d9a52ce076c3c3c5f0150b9bcaa30fa108c7422`，含既有上游修补 `48093946624f828e0b6a1d8d42897268814e2ba8` 和本次三个文件改动。
- Release：`/tmp/claude-mbsystem-patch/build-release/src/utilities/mblist`，`mbconfig --version` 为 5.8.3beta16。
- ASan：`/tmp/claude-mbsystem-patch/build-asan-release/`，基线对照为 `build-asan-baseline/`。
- 本地补丁：`/tmp/claude-mbsystem-patch/local-readfix.patch`，已通过 `git apply --check`。
- 正式环境构建脚本：`/tmp/claude-mbsystem-patch/build_candidate.sh`，尚未执行。
- 回归记录：`regression_results.json`、`analysis_results.json`、完整命令输出 `regression/` 和控制台记录 `regression.log`，均在 `/tmp/claude-mbsystem-patch/`。

MB121 内存破坏没有形成可验证修补，不纳入 `readfix`。

## 上游核对

在 `dwcaress/MB-System` 的 `1d9a52ce..ea6fec65c5ae49b07a9a0cbbab7569ed539e0f59` 范围检查了 `mbsys_gsf.c`、`mbr_gsfgenmb.c`、`gsf_dec.c`、`gsf_compress.c`、`mbr_kemkmall.c`、`mbsys_kmbes.h` 和 `mblist.cc`。

- GSF 读取文件没有本问题对应提交。
- KMALL 后续提交涉及水柱数据报、安装参数和 XMT，没有修改 `beamflag_enabled` 的判据。
- `mblist` 后续提交 `228d4832214ebc5f5fdcd74a070d55fdeb0788e2` 只检查命令行声束/像素范围参数，不处理无测深记录。

因此本次没有可 cherry-pick 的对应修复，保留 `48093946` 后应用下面的本地最小补丁。

## 补丁内容

### GSF

只对 `GSF_IGNORE_PING` 位生效，不再用任意非零 `ping_flags` 置标。原先可用的声束用 `mb_beam_set_flag_manual` 置为已标记；原有空束和已标记束保持原旗标。记录、ping 时间、导航、深度和声束槽不删除。

### KMALL

`mbsys_kmbes.h` 明确规定 `#XMB` 表示文件由 MB-System 写出，且 MRZ 声束中含 MB-System 旗标。`mbr_kemkmall.c` 的索引排序把 `#XMB` 放在 ping 数据报之前，因此读取 MRZ 时可检查 `store->xmb.header.dgmType`。无 `#XMB` 时始终按 `detectionType/qualityFactor` 重建旗标；有 `#XMB` 且 `beamflag_enabled==1` 时才采用存储旗标。

### 无测深记录

请求测深而 `beams_bath<=0` 时，`-MA` 的声束输出范围为空，不再以退出码 9 终止文件。不带 `-MA` 的 ping 级导航列表保留一条记录，经度和纬度使用 ping 导航，深度为 NaN，横向和纵向偏距为零，不读取不存在的声束。振幅专用输出不经过该分支。

完整 diff：

```diff
--- a/src/mbio/mbsys_gsf.c
+++ b/src/mbio/mbsys_gsf.c
@@ -470,13 +470,11 @@
 		}
 
 		/* set beamflags if ping flag set */
-		/*		if (mb_ping->ping_flags != 0)
-		            {
-		            for (i=0;i<*nbath;i++)
-		            if (mb_beam_ok(beamflag[i]))
-		                beamflag[i]
-		                = mb_beam_set_flag_manual(beamflag[i]);
-		            }*/
+		if (mb_ping->ping_flags & GSF_IGNORE_PING) {
+			for (int i = 0; i < *nbath; i++)
+				if (mb_beam_ok(beamflag[i]))
+					beamflag[i] = mb_beam_set_flag_manual(beamflag[i]);
+		}
 
 		/* read amplitude values into storage arrays */
 		if (mb_ping->mc_amplitude != NULL)
--- a/src/mbio/mbr_kemkmall.c
+++ b/src/mbio/mbr_kemkmall.c
@@ -2259,6 +2259,8 @@
     /* EMdgmMRZ_sounding - Data for each sounding */
     int numSidescanSamples = 0;
     int numSoundings = mrz->rxInfo.numSoundingsMaxMain + mrz->rxInfo.numExtraDetections;
+    const bool mbsystem_beamflags =
+        strncmp((const char *)store->xmb.header.dgmType, MBSYS_KMBES_X_MBSYSTEM, 4) == 0;
     for (int i = 0; i<numSoundings; i++)
     {
     /* calculate index at start of of each sounding using pingInfo.numBytesPerTxSector
@@ -2368,7 +2370,7 @@
       numSidescanSamples += mrz->sounding[i].SInumSamples;
 
       /* calculate beamflag */
-      if (mrz->sounding[i].beamflag_enabled != 1) {
+      if (!mbsystem_beamflags || mrz->sounding[i].beamflag_enabled != 1) {
         if (mrz->sounding[i].detectionType >= 2) {
           mrz->sounding[i].beamflag = MB_FLAG_NULL;
         }
--- a/src/utilities/mblist.cc
+++ b/src/utilities/mblist.cc
@@ -162,7 +162,13 @@
   *error = MB_ERROR_NO_ERROR;
   int status = MB_SUCCESS;
 
-  if (beam_set == MBLIST_SET_OFF && pixel_set == MBLIST_SET_OFF && beams_bath <= 0 && pixels_ss <= 0) {
+  if (use_bath && beams_bath <= 0) {
+    *beam_start = 0;
+    *beam_end = beam_set == MBLIST_SET_OFF ? 0 : -1;
+    *pixel_start = 0;
+    *pixel_end = -1;
+  }
+  else if (beam_set == MBLIST_SET_OFF && pixel_set == MBLIST_SET_OFF && beams_bath <= 0 && pixels_ss <= 0) {
     *beam_start = 0;
     *beam_end = 1;
     *pixel_start = 0;
@@ -234,12 +240,8 @@
   }
 
   /* check if beam and pixel range is ok */
-  if ((use_bath && *beam_end >= *beam_start) && beams_bath <= 0) {
-    fprintf(stderr, "\nBathymetry data not available\n");
-    status = MB_FAILURE;
-    *error = MB_ERROR_BAD_USAGE;
-  }
-  else if (use_bath && *beam_end >= *beam_start && (*beam_start < 0 || *beam_end >= beams_bath)) {
+  if (use_bath && beams_bath > 0 && *beam_end >= *beam_start &&
+      (*beam_start < 0 || *beam_end >= beams_bath)) {
     fprintf(stderr, "\nBeam range %d to %d exceeds available beams 0 to %d\n", *beam_start, *beam_end, beams_bath - 1);
     status = MB_FAILURE;
     *error = MB_ERROR_BAD_USAGE;
@@ -3671,6 +3673,14 @@
           exit(error);
         }
 
+        /* preserve the ping-level navigation row without reading a nonexistent sounding */
+        if (beams_bath <= 0 && use_bath && beam_set == MBLIST_SET_OFF) {
+          beamflag[0] = MB_FLAG_NULL;
+          bath[0] = NAN;
+          bathacrosstrack[0] = 0.0;
+          bathalongtrack[0] = 0.0;
+        }
+
         if (verbose >= 2) {
           fprintf(stderr, "\ndbg2  Beams set for output in <%s>\n", program_name);
           fprintf(stderr, "dbg2       status:       %d\n", status);
```

## 构建记录

临时构建使用现用环境的 GCC/G++ 14.4.0、CMake、Ninja 和依赖库，源码与输出均在临时目录。Release 使用 `CMAKE_BUILD_TYPE=Release`；ASan 使用相同 Release 优化，并加入：

```text
-g -fsanitize=address -fno-omit-frame-pointer
CMAKE_EXE_LINKER_FLAGS=-fsanitize=address
CMAKE_SHARED_LINKER_FLAGS=-fsanitize=address
```

两次编译均为：

```bash
cmake --build <构建目录> --parallel 16
```

完整 Release/ASan 参数见 `configure-release.log`、`configure-asan-release.log`、`configure-asan-baseline.log`；正式环境版本已写入 `build_candidate.sh`。GSF、KMALL、KN161L06 和 NMC2023 四个定向样本也在最终 ASan 构建上运行，四个检查均无 ASan 报告。

## 回归方法与不变样本

每个文件在旧、新二进制上执行四组命令：

```text
mblist -I<file> -F<fmt> -P1 -L0     -U3 -OMNXYzH
mblist -I<file> -F<fmt> -P1 -L0 -MA -U3 -OMN#XYzH
mblist -I<file> -F<fmt> -P1 -L0 -MA -U0 -OMN#XYzH
mblist -I<file> -F<fmt> -P1 -L0 -MA -U3 -OMN#F
```

以下样本四组命令均退出 0，完整输出逐字节相同，共 48/48 组：

| 格式 | 航次 | 样本数 | 逐字节相同 |
| --- | --- | ---: | ---: |
| MB56 | NBP0603、KM0631、KM0819、KM0814、NBP0703 | 5 | 20/20 |
| MB57 | NBP0603 | 1 | 4/4 |
| MB58 | RR0913 | 1 | 4/4 |
| MB41 | HNRO05RR | 1 | 4/4 |
| MB84 | NT05-06 | 1 | 4/4 |
| MB121 | NA134 | 1 | 4/4 |
| MB21 | EW9609 | 1 | 4/4 |
| MB15 | B00293 | 1 | 4/4 |
| 合计 |  | 12 | 48/48 |

每份文件的命令、退出码、行数、字节数和比较结果见 `regression_results.json`。

## 定向核对

### DA0301：ignore ping 的记录与导航全部保留

文件：`DA0301/reson8150/BM00-66000.mb121.gz`。

- 导航列表旧、新均为 240 行，逐字节相同。
- `-MA -U3` 旧、新均为 56,160 行，逐字节相同。8 个 ignore ping 的 1,872 个声束槽全部保留，每 ping 234 槽。
- `-MA -U0` 从 40,150 行变为 38,800 行，只移除下表 1,350 个原先可用的声束。8 个 ignore ping 在新 U0 中均为 0 束，其余 U0 行逐字节相同。
- F 列表仍为 56,160 行。只有这 1,350 束的旗标改变，新值等于旧值按位或 `0x05`；其他声束不变。

| ignore ping Unix 秒 | U3 声束槽 | 旧 U0 | 新 U0 |
| ---: | ---: | ---: | ---: |
| 1059057156.630000 | 234 | 163 | 0 |
| 1059057165.236000 | 234 | 170 | 0 |
| 1059057173.845000 | 234 | 171 | 0 |
| 1059057182.453000 | 234 | 165 | 0 |
| 1059057191.063000 | 234 | 176 | 0 |
| 1059057199.669000 | 234 | 168 | 0 |
| 1059057208.275000 | 234 | 172 | 0 |
| 1059059213.285000 | 234 | 165 | 0 |
| 合计 | 1,872 | 1,350 | 0 |

这些时间直接读自 GSF ping 头，与旗标差异 ping 一一对应。该结果满足处理版 ping 覆盖判断所需的记录保留条件。

### DG2301_Leg4：4,608 束逐束等于厂家字段规则

文件：`0038_20230821_010228_RVDagon.kmall.gz`。独立字节解析确认 9 个 MRZ 均为版本 3，`#XMB/#XMT/#XMS` 数量为 `0/0/0`，28 束的 padding 首字节为 1。

- 新 F 输出 4,608/4,608 束等于由 `detectionType` 和 `qualityFactor>50` 重建的旗标，不仅比较 U0 成员。
- 27 束的 F 字节改变，11 束改变 U0 成员。相对旧输出，新 U0 新增原先被错误排除的 9 束，移除原先被错误接纳的 2 束，总数 4,288→4,295。
- 导航 9 行逐字节相同。U3 仍为 4,608 行；只有 2 个旗标目标束的 X、Y、z 文本改变，M、N、声束号和 H 不变，其他 4,606 行逐字节相同。
- 用旧 `mbcopy -F261/261` 生成含 `#XMB/#XMT/#XMS` 的临时 KMALL 后，新读取器的 4,608 个 F 与该文件存储的旧旗标逐字节相同，验证 `#XMB` 分支仍采用 MB-System 存储旗标。

### KN161L06：跳过空声束输出并读完文件

文件：`sb200005100320.mb41.gz`。

| 输出 | 旧环境 | 临时新构建 |
| --- | --- | --- |
| 导航 | 244 行后退出 9 | 254 行，退出 0；旧 244 行是新输出的逐字节前缀 |
| U3 | 38,203 行，退出 0 | 逐字节相同 |
| U0 | 28,656 行，退出 0 | 逐字节相同 |
| F | 38,203 行，退出 0 | 逐字节相同 |

第 245 条记录无测深，其源导航时间、经纬度和艏向均为 0。新导航行保留这些值，深度为 NaN；后续 9 条记录也正常输出。没有把这条零时间记录解释为有效导航。

### NMC2023：纯振幅 GSF 输出零声束

文件：`em2040p/0016_20230519_154011.gsf.mb121.gz`。旧环境四组命令均退出 9；临时新构建四组均退出 0。

- 导航 615 行，时间、经纬度逐 ping 等于 GSF 头，615 行深度均为 NaN。
- U3、U0、F 均为 0 行，符合该文件没有测深数组、仅有 246,000 个振幅值的内容。

## MB121 AddressSanitizer 诊断

诊断输入均为完整 gzip 解压文件，基线 ASan 构建不包含本次 GSF 改动，排除了 ignore ping 修补使故障消失的可能。

| 样本 | GSF ping / 声明声束 | 非 ASan Release 的 U3 | 基线 ASan U3 | 补丁 ASan U3 |
| --- | ---: | --- | --- | --- |
| EX2103 `0156_20210620_114541_EX2103_MB_EM304.gsf.mb121.gz` | 174 / 139,200 | SIGSEGV，139,154 行后终止 | 退出 0，139,200 行，无报告 | 退出 0，139,200 行，无报告 |
| EX2104 `0507_20210720_083051_EX2104_MB_EM304.gsf.mb121.gz` | 11 / 8,800 | `munmap_chunk`，退出 134，8,781 行 | 退出 0，8,800 行，无报告 | 退出 0，8,800 行，无报告 |
| EX2503 `0063_20250411_142844_EX2503_MB_EM304.gsf.gz` | 17 / 13,600 | SIGSEGV，3,986 行后终止 | 退出 0，13,600 行，无报告 | 退出 0，13,600 行，无报告 |

`-O1` ASan 和 `-O3` Release ASan 都得到完整声束数，未定位到首个越界读写。GDB 对非 ASan 二进制的后续故障定位如下：

- EX2104：`free()` → `mb_freed()` → `mb_deall_ioarrays()` → `mb_close()` → `main()`。
- EX2503：`realloc()` → `mb_reallocd()` → `mb_update_arrays()` → `mb_read_ping()` → `mb_get_all()` → `main()`。

这些是分配器发现损坏的位置，不是首个越界写位置。ASan 改变了故障表现，现有证据不能给出满足“样本完整解码、ASan 无报告、ping/束数一致”的源码修补，因此新环境不加入 MB121 修复，相关文件继续保持 failed。

## 正式环境恢复命令

权限恢复后执行以下步骤即可落盘并用同一脚本重跑回归。以下命令尚未执行：

```bash
root=/mnt/data2/00-Data/ship
old="$root/ncei/derived/mbsystem_environments/5.8.3beta16-1d9a52ce+48093946"
new="$root/ncei/derived/mbsystem_environments/5.8.3beta16-1d9a52ce+48093946+readfix"
tmp=/tmp/claude-mbsystem-patch

conda create -y -p "$new" --clone "$old"
mv "$new/build" "$new/build-cloned-old-env"
mkdir "$new/build"
mv "$new/source" "$new/source-cloned-old-env"
cp -a "$tmp/work" "$new/source"
cp "$old/upstream-48093946.patch" "$tmp/local-readfix.patch" "$new/"
cp "$tmp/build_candidate.sh" "$new/build_candidate.sh"
bash "$new/build_candidate.sh"

NEW_MBLIST="$new/build/mbsystem/src/utilities/mblist" \
  python3 "$tmp/regression.py"
python3 "$tmp/analyze.py"
```

恢复后的核对点是正式路径下 48/48 不变比较、四组定向结果和 ASan 日志与临时构建一致，并检查 `ldd` 不指向旧环境的构建目录。

## 正式环境（2026-11-20 主代理建成）

`ncei/derived/mbsystem_environments/5.8.3beta16-1d9a52ce+48093946+readfix/` 已按上节命令建成，脚本退出 0。正式路径下的回归与临时构建一致：12 个不变样本 48/48 组逐字节相同；DA0301 导航与 U3 逐字节不变、8 个 ignore ping 的 U0 由 1,350 束变为 0；DG2301_Leg4 4,608 束与厂家字段规则一致（U0 4,288→4,295）；KN161L06 导航 244 行（退出 9）→ 254 行（退出 0）；NMC2023 导航 615 行、声束 0 行。`mblist` 的 `ldd` 无指向旧环境的库。源码、补丁、回归脚本、`regression_results.json`、`analysis_results.json` 和构建日志 `make_readfix_env.log` 均已复制到该环境目录。
