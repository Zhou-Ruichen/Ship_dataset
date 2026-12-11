# NCEI 新增 443 航次解码、联合文件 TVU 与海洋覆盖

**结果。** 相对正式 r3，解码后海洋净增 **1,963,736 格（+1.27495 个百分点）**，联合 TVU 后 **1,962,506 格（+1.27415 个百分点）**，减少 1,230 格。443 个航次均有解码终态，3 轮联合文件 TVU 达到稳定。

## 文件解码与联合 TVU

| 批次 | 航次 | 清单文件 | 字节 | 解码终态 |
| --- | --- | --- | --- | --- |
| 首批 | 34 | 15,217 | 194,923,302,546 | `completed` 34 |
| 3 TB | 234 | 128,325 | 2,985,972,536,396 | `completed` 231、`failed` 3 |
| 3→6 TB | 175 | 72,958 | 3,001,039,712,144 | `completed` 171、`failed` 4 |

解码文件状态为 `ok` 214,186、`failed` 2,283、`mblist_crash` 29、`source_gzip_corrupt` 2。逐件证据见 `decode_non_ok_files.parquet` 和各解码目录的 `files.parquet`，逐批及格式分布见 `decode_formats.tsv`。三个试跑航次 FG190004、AT40-02、KM0419 各有 2,466、20,040、15,616 个航次格，1,135 件全部 `ok`，航次格分箱、唯一性、深度和声束计数相符。

### 缺原始投影的米制 MB84

这些 MB84 的 XTF `NavUnits=0`，位置以米记录，解码需要原始 `.mb84.prj`。NT05-10 的固定清单和本地原始目录均缺投影文件。整体失败的航次记 `failed`、0 格。逐文件状态见 `decode_non_ok_files.parquet`，投影缺失汇总见 `decode_missing_projections.tsv`。归档的处理检查点见 `decode_terminal_checkpoints/`。

| 航次 | 批次 | 缺投影 / 清单文件 | 解码终态 | 航次格 | 候选边际格 | 百分点 |
| --- | --- | --- | --- | --- | --- | --- |
| NT05-10 | 3 TB | 222/222 | failed | 0 | 644 | 0.00042 |
| NT05-11 | 3 TB | 128/128 | failed | 0 | 67 | 0.00004 |
| NT05-15 | 3 TB | 103/103 | failed | 0 | 72 | 0.00005 |
| NT05-04 | 3→6 TB | 363/363 | failed | 0 | 140 | 0.00009 |
| NT05-05 | 3→6 TB | 217/217 | failed | 0 | 22 | 0.00001 |
| NT05-08 | 3→6 TB | 59/59 | failed | 0 | 6 | 0.00000 |
| NT05-14 | 3→6 TB | 1,178/1,178 | failed | 0 | 385 | 0.00025 |

同原因整航次失败合计 1,336 个候选边际格，占 3 TB 固定清单模型折算的 0.14%。

### RC04 的显式文件排除

2023-05-13 的 12 件 KMALL 在 MB-System U0/U3 声束键或坐标核对时失败。`0009_20230513_222010.kmall.gz` 的异常 U3 坐标量级约为 10¹⁵°，见 `rc04_diagnosis/diagnose.log`。用固定提交和生产参数从源文件软链接解码其余 300 件，纳入联合文件 TVU。原始失败检查点见 `decode_terminal_checkpoints/3tb/RC04.json`。

| 拒收文件键 | 文件 | 原因 |
| --- | --- | --- |
| `595c679139fd47ed` | `0000_20230513_175009.kmall.gz` | U0/U3 value mismatch in lon |
| `b6313a61041d0d59` | `0001_20230513_182009.kmall.gz` | U0 beam keys do not match the ordered good U3 slots |
| `1f320b461f01e806` | `0002_20230513_185009.kmall.gz` | U0 beam keys do not match the ordered good U3 slots |
| `afcfbdaad51d3de3` | `0003_20230513_192009.kmall.gz` | U0 beam keys do not match the ordered good U3 slots |
| `d9107c40ef4c7696` | `0004_20230513_195009.kmall.gz` | U0 beam keys do not match the ordered good U3 slots |
| `98a814c992056654` | `0005_20230513_202009.kmall.gz` | U0 beam keys do not match the ordered good U3 slots |
| `d4b7a7421c57a5aa` | `0006_20230513_205009.kmall.gz` | U0 beam keys do not match the ordered good U3 slots |
| `7ebb937f92562b63` | `0007_20230513_212010.kmall.gz` | U0 beam keys do not match the ordered good U3 slots |
| `b5ca45ae784df564` | `0008_20230513_215010.kmall.gz` | U0 beam keys do not match the ordered good U3 slots |
| `52ca7203b3de6dd9` | `0009_20230513_222010.kmall.gz` | U0/U3 value mismatch in lon |
| `c7dbb41157517013` | `0010_20230513_225010.kmall.gz` | U0 beam keys do not match the ordered good U3 slots |
| `a6e839747e274b0b` | `0011_20230513_232010.kmall.gz` | U0 beam keys do not match the ordered good U3 slots |

采用的 300 个文件键按原文件顺序列出。完整清单位于 `/mnt/data5/00-Data/ship/ncei/_work/r3_ncei_6tb_processing/decode_file_isolations/3tb/RC04/file_dispositions.tsv`。

```text
150de4667dfec99c 0bcc05ac6c741703 73cc0772d7d292ee b268f25d104c8162 b90661e8096c697c 14ff44f00ffbac46
9192a71bf7b11b0a de30c6a31589f76f 81c564b5282559c6 ac9afeaab734f218 70b9b619335b83c4 c1aef40df7a7ab04
37e08fce84349d78 aeb8fc536c6fc6be b88738a963ea8223 544dde7410241b92 b2750decc90d1f23 0ed487cca09c3f2b
a4cfd4966417fb05 173532e58880512b 64c269b304f087f2 44e033949d8127ea 552e24031ec49dc8 558d210bd03aafc8
a938aadefb1be4a1 b6fe9195ba891b1b 02e7243c374dfe6f b7b23222e5641738 dbbee3c8348adc44 c1c6642f1edb95ed
ab0285714d9120e6 3bc05966243526c1 6def940f6f047d43 1f455d5e011d8746 a995ed91a83273c3 549348c1dee008cb
c273b2e98d20e271 7bde53727d84ca30 cb6477a0e31a4272 049a87bfdb4c1c3d 708945ce64fd0d0b 38dd44bc12502ea9
76cb28d63946ee2c f9a7b6b26e9f8bbf b3fd145193c944ac cdd0078d0ed0d0df e6964af5a36df53b 34ed467875a1fb61
8d126b65ca5e55f6 963c6f3c0e7a6339 dd71a4794caef522 3cd4a3808faf8cba cd1188914f83a446 d0d30468ce564c81
b9ca3ef30dc7474f effd8d04a42861d9 eadcf1fde200518c eb77de06b7c7da10 8c1e631725fbb209 6bfc84fcf7891589
d21b1d6fe82f1696 3d02a25505e2fd75 14f3710decb17743 32a7c4a9fa92076c 83a9814d1f3070d5 e207dcb1f2e23869
ee1d70d01fcccce8 b9a54476838f115a 3b9268709ecdf973 1fa01ff1f9d4678b efe90494b7da401f 7f016d9eb7bac961
c092542bf9ec1142 901326065157f334 288b69f9730e155e 181f863e5349babe 20b6606fdbe25e33 578b688790715d18
d86f77e975a088e6 9b59fadb93ca1dd9 fca671eea6892067 f29afbb914078ecc bd2b8d055736b9f1 e74be15707514184
651ccfa3f3abb5ea b8eef64592649c25 14ee0725c3ce8adf 5ce18e848be4d225 764f06c1f304cb5f 42d7194243a2d8e1
5bb405680698a25b a344cfa8acd4ee4c f76c2903588b6ef5 85e2d4367cd98ae5 5816a3c0bf89487c 928d18a9903b906f
e111794a17c5802a ac4b8f0036805a8a 0f45f315e5112251 0b3d94da995cd665 d20845ce91d30fe7 938a8fc254de2758
45e07fe4be720af0 0d76f8ac49b2c16a efa5cb477a0fac2f b47a5b8c2c794e63 938c57e92a11b973 3b8cb0dd82757923
7f7ce5a187f7d7d5 357e3b4ea96421c6 8ad9f5dd050e562e 0e79714d0d715613 981e055b4ce22ac6 ade999486f1c7b13
fdcae6ee86a24907 42224d6c97e0c8b8 d9f1fbbcf427f9fa 3f7d65d55391fdc8 53bb30173b1034c3 39e059e52894c8a0
33cdd5bf8dfde9da 2883b17b37a9f7cd 48633d7cf6707d83 6a052b70c7798f57 aa5114c1d85ed9e7 4b37ed46b163eb9b
91d60c93fa901de3 f4d07450c01c30c5 e888c23cf792f920 79f4c476f5e5aa54 dbd8ccec7aa511d0 7a759ca1405f44f3
7e360f76ed5d8234 3dfd1da1c966299a 45d6cdee5facddbf 787d738738d6fe5e 8fc3d7cceaca0ab1 3406fef6a0423746
67bcbebc48414d28 b45b2f966b6da4ce 50f58379c5e1b004 4fc2ab94d7fa07c4 60f4548e36b7af0e d04ee954b25286c9
8d25aeb4990b2d90 6da14fff0e00e9f0 cccb2aa2d14d50e4 b418c278800f367e b5583a58b18bb365 f2907c72f7fcc46d
8416a3db8e0a5cd6 570a912a20a60157 f536bb5db553e39c 997e341a04e37672 94a998ba33737b58 30085c59e9d4a1b4
a517303959b8e78e 8258c01b7dc4a0be 075cc37039cd4323 b1fd804790f51e9f 703a61134581e022 eec545c92963d373
f68cfb8638959b0b b61e80fac51e77c3 1ba172387c25a546 071b89008320a8b5 e34b3f679f982126 490c4ef253ba7179
b1dd41b98b8855f0 1b24c853879beee7 59f082cd7aeaec24 6d7b6a2a6b13b2d2 0f0952bdedb91bf5 36a76b1d62556fc4
2bc1be5b03bd23a6 6685154196da2b17 cb733f530bf3335a 38608088baa6a839 7333fdb099453011 39df9796cfca4059
a9ca086a79397f09 7727a7b45b8b378d e2b3413f5427b07b de098368ec7461d4 0e147a1b2c78980c 136b0388c6d66c14
1d77f65046da98c4 fd5cb10faf7e0da0 ac124846dd71b984 d6fe334f243b3f71 c7d5384fad71473c 3cc02fad644e2298
078c30addfde32a0 9dafb2f4645b9ced 5bcea5cb339811c9 2e84f199fdb5de0f aa986859bbcc484e b45db9bd4f56ecc1
ded40035e8efed84 67ee157ce09be1d9 cc6fe8e7419f34af 7324e0412b852ccf 5abac93d4bf13bf2 ee29b2225b33fb01
ca4b94794567ee41 706c5f4ab174a0ce 0c8ae007b218e055 1e738b408385d7f6 9164dcc22982de03 57f082dfa5c128ea
51583564128cd80c 235b117e942c93a5 1bbb299e03fc80ac b6cf4e2c653278c9 33ad3b1b2d0c9549 c5ad2bba3758107f
ed93a95be7d5b9f5 ab54891b766cd961 23ed513b61ecce37 a4e0627742995512 8f48a77d3c317381 634dc9a5587dc367
9300f71baca8a76f 3ece8a30a4be87bc 6889f0397cdb7b56 f40676ab542230cd 54fa1f469943ef63 9a8967af7b9004c1
9c270ad727646f18 78ea4d650089f27c 6bdebc378b7b44e5 d677e8b588ba44c5 a651f48a01056374 6dc3cab4b9a12f9a
f5e02673527ac8f2 14660271ef9db13d 8269c4a1ff9caca3 b2b8e57eaeb7f391 8d0761cc24e45d3b 3fc651dcc21e1613
d96ffccb3eb09ba4 397bd13103c8c5cd 746793a5ca4ad3e7 620d3a75b0058b4e 3301c832c1199677 4d4a9d182a075416
d7e30007a9a70075 0bc72175c11467a7 0fc13b61bd4e0a2c 72086ebc73b460fb 288662dd3fd1bf0a 1ac464a3135fa7c2
f5fa2c613e332932 1c44b50187e2130f 5b65c8d89e77fff7 8ea61b0e29d647c6 c8def8a7e95ec6e9 97014302ff5911c6
45828e268bbfa373 85dcf68ecb45d2fc de07049fe559065b 672f8cc3ed4de281 e2add7d046667e73 44642a7a112a5966
43d16fb0166a60ed df091e81ae68f87b 1fd762cd457ae114 a36ab045f7e053a4 2f1b99db85b556c9 74efeb5a87549834
a3cff9afb73c4d59 08ce354e4aefa2e0 b0ed143a56d905f8 e6ce9ed2258375dc aa1081f3032940ab 388a04305e405b2a
ed9b520ea11b28ab 4a212fcc1816ab29 663bed1d25297eec 03dc1595cd9706a5 94a6d8fe8327f3dd 03bf642d9e022a66
2b0e90a16f61dae7 426a6e209237c02b 90a0813cb0a65ebd 1d8f1209d9997118 835084747a1685e4 8f56448f9582a50e
a568c321d7f03cd0 d239d49772f45310 19a32bf4225f3423 536955db3e0773df a274ed695fc9a82c 07dba1f71856822d
d74fcea52247e99d e46279e648e7ddf8 7b724dee488ad5c3 650efee96f765a5b a6ed1e2d2f4715ac 48cac427a2a3ca90
```

### CE05_04 的显式文件排除

314 件 MB56 中，`4530_20050910_162529_raw.mb56.gz` 的声束与导航 ping 键匹配失败。隔离该精确文件键后，其余 313 件全部完成，生成 1,910 个航次格，采用 293,550,824 束。原始身份、文件格与航次格核对见 `ce0504_diagnosis/recovered_check.log`，失败检查点见 `decode_terminal_checkpoints/3to6tb/CE05_04.json`。

| 拒收文件键 | 文件 | 原因 |
| --- | --- | --- |
| `1de98fd156debcf6` | `4530_20050910_162529_raw.mb56.gz` | beam ping keys absent from navigation or out of source order |

采用的 313 个文件键按原文件顺序列出。完整清单位于 `/mnt/data5/00-Data/ship/ncei/_work/r3_ncei_6tb_processing/decode_file_isolations/3to6tb/CE05_04/file_dispositions.tsv`。

```text
29f1ced9750ede4a 2c41a80cc0b670d2 8e1dc87a56f19720 cfc17938aed15243 43eccd050d82df45 57f733402d8c6340
66715ee9f0fbea20 6256abb1b0d0c21f f20ae47d7988103e 5c407c3236b2422e 812a2b426766e4d3 a8b47a8f4082f2ae
209ec2ac9306599f defa27b43d9e2712 3fffb2ba81e9e43a ca7ad5e81373cfd9 76e1e9dd0d670279 5132207ff71137c7
c27152bd087ea5cb e719a29317bc4f51 2f8b56f6436bd4a6 922d9100f6a6cb3e b0c385984f53e551 134a24e951164594
79f0924e841f6e4c 1c925fde204e23b9 3383eb59af8967b6 af6bc55cae715ce6 c0524ff1f8fc1d6d a1d62027dcaa77f5
8378e2c301febb51 8f10c3b94963d35a ecc9c35b4cbebaea 7d2a0fda85af4194 5b68884097d0c705 cd011c94316b57b0
e09560317cf45d5b b4ff7dd78ee9d1de aaf322a8aa04d9dc fb2ecb6f18ac4ac3 8f9c91091d716024 101b8ea5d26d902d
e9e5b812adaf4b16 37be65a20f2980ea 037eece9bcd7ccd1 daa9079e5ae31a7f 3c521e1eff76668f 0d6c6229bcfae90c
1ee03efbdae6338d 1a4bba80087d73ee f93002db9e700d39 54cdafcaebc5bc6a 019ab25103158601 fdef360fa87455cb
a9c2308cac14ff27 969fa7f702a868eb 9b7a8c24749c53dd 06272424892e3b96 871b26eccf26407f abd549a2381f4e85
f55b8739bc12da92 fdf89588744e7c6f 8102dcb896b9fb41 b789ae1cbd405911 783bab33c183899a 4e7abf0d0e19a4a5
9c66b309c413deca b782fbf6690230ef ffba354a0fb0e07c ceffcba0c7aceb2b 824fd249305ad898 6bb452c69a8310de
3c839474e66a38c7 c35f57448432bfcc b21a9a1502dafd49 83e4f59d7d6b4ca0 a409bdcd3e2bead3 ac742b7ddb41f00e
ae8cc8ada4f91a48 79574f16240f03d3 4b34acde4f3f4a5b eed69af4f5934499 69c9d9bb99d0cb10 2388e12c7a44c28e
0b134831a89705b3 239cb2133e4f1544 eb10ee699a02cdb9 1e41415767d19405 41969bfef103b340 fe4e5400a819455a
cb95dc8cacc39465 3165650e134ef858 3da8f6bad3676be7 ae39e239fe2add75 6b6525df24d1d519 f91ad92cb205cd1e
d01f9bb4876316c4 9544be7ae33fb297 2b27220d88977a9b 6c39c3cbd5f8862f d9f77ac35af70894 d570afb1731804aa
8cea18b112a35d4f 60d0cea910d0f8bd 4eb9fef59c201962 e46da78ba44a7c98 e02d27ff07ac123e bb114b0e7d6fe024
f6ed13a99aabc386 259ddfe1b95e5716 40d6c8ada7bfb3df bf3d6c9a92efaa5d a973f951bc204b4a 3cd09053a5545be3
c628d6792326c6ce ffc0ae75de15ba23 4c1df8a1b1b944a8 a227b4e5beb3faba 6a4ae59468aea5cf 766e98a00abeefda
9b3c1827a5088c4f 23a8b635cbd0b018 0d3331200031755d 34d098caca2d4506 af4734713b04a45d 9157dbb3e1797555
3b896b9bf403e65b a3b6af3b7bc3dd7b da64e39eac723261 5902d09a830f6172 b9403899e6cfdfbf 7bfbe0c82bc9864f
6a916772521821df 30b071cfbb3b3c65 81f3fea4d7d0763e ea18e9135d5f7b82 93e95bd7d17521b2 634e317565a2174a
a37fb9c9b0e14f8a c70daca7b244d231 9bc7d7569f66d554 e68d93775fdda659 2e841f16289b0745 652809f8abfbab0d
7697c2d9e36b5470 0ebf71645214deea 4c5f58ac73326f36 e5c98afd9be77c7d 126313ac8b9caf21 827c314f84ab547c
10399749560c2785 d9671e958b9bf800 79170ba037972b4b 00a38934bc9879e7 8f4cb6e1ffa38177 2e16de3e4a83d76d
61e353009b5bbe65 fcee3a30f784ba9b fa7e17849481626a 3123b99d86dec3ca 6b89e859606caf68 9aa4bb66bb27f27c
dce173bafd904bac ba768353a9f5c2d1 92299530a9b16f80 3633e97dfddc43a0 2e66b15b8ef1db79 9c2aa961e843063f
391b81b02f99f27e b43fb0d37666ddcf d587947af2bbdb30 c4abc9603f42b5d7 d179086e5ac5c7b4 7ac334d6cbd8f877
3584eb02f48ba6d0 060852b4a2fa9381 e236a3b9536c7c77 372c38b5abd37c54 11d9db418089060e 1773d08f184f918c
36b092cd1462d798 906017488adba51d 5a27a473eb658292 e8ec44fbcaa24efa f866b9cdaa369412 6b5a384f055ca310
c9fcf1477cad8350 c8a1a73721512f02 7e5fff15d4ed62d6 67c6617cbcec50bd dfeca5172e3519dd 08090a5427c7dd95
35bb5d07c6d312d0 584266f1ad014cdd aec2f73b2e0b82a3 dbf551f5f7fb6b93 0081f0d9d2c622d7 4e403986e33ff80b
cc43515c6d26e17c 78878ec6bd04f0da 9a00779a79c4ff74 2aa0ca635122345d 62d81268493044df 3c82e32e0ef7ad02
9e56ed74ca586c88 1591a3da4374fd79 24350f3dd87215f2 a6f054e7ce622151 0c6878f51fad3522 882322690ddc20f9
5537be427f3b4630 1cb0e1de47ed148e 6ff208cd12f327e5 de2d44b69809b965 38cdcafc6a6ee510 43e34255a360881c
7559d837393c5bfa a012c3f378d5ad67 ba9b0000e96e3a46 9a998bd2c45c9103 0f8bf58cadf29456 5ca9905213528abc
0ae09ef7e13d7a23 42512fff95fb9e51 b9a60d31636d450b 140565adf6c598b3 4759754d4c6ee60b 1bb99927e9653829
4eb20c25e9ce8ac6 db4f52a1348e6984 9810c41b6797d217 d2a25050612b2aeb 4e9454c0d309dee9 d66b82d55fd5ba7b
f60ab0aa2ff3f6b7 97bdae92d400e4ef 7b307443b6cf5a29 a47e3444fe1ae4d9 e09f775a17cbafab 4ce64db68bb4842f
cf0f446cb268bb51 5803bac2f5ac4f57 b3b13ee09d488a69 15697129e7a7219f 8552e39659b24bc0 ca1c4b3ca13f5bf1
433c1b570a10c2a2 bafcf166d68c0713 625d3df5690eaac5 adad90bf866b0782 c3a6f016e3339985 51b8b377a66dabab
4cd96eafdbab6cac a708adbd6b5709cc fee4f39a15adfed2 2532633171cd5a14 a5bc49baeb163761 9c0eee517273c8c1
ff03e7cc084e1873 a00fd559cf6c491b 6bdc4eba780022ed f175ff52956630fe 39a2b41a3de2433c a7deb0f3b088bebb
0bf92264954663fc 9dad4f68ee946302 3fa0bec8b76d1c57 f48b427c0a176bbb 8b15700c929d1404 1935af321652429f
49f6c99e59671c3b 357b61a1e6dd1193 e99f93036aab403e ce2e2f6fbbf85bb2 ac73ca42b6f8075b c2ae71b65f281fc5
17fb0340f3a02cdf 3856d04403446fa7 f83e523cdb391490 377dc43a5c8abea0 3c5f74b55f4aab9c 11138542b5983195
d6323cc1f509ba8c 2c5e0a40d1afe93e ad51291ba36c1561 1883a5939927d6d8 4b67e71dcb0139ef 5bd69400f9faff61
b0628de19b38ace2 05d2cf722504a550 dc6e9e5e77d7e8ae 9265068ce3320bdd 33ff3b16e34dca60 6aa2b352a8020242
70095390d61cd2e5 73f66c29b81f760b f8716e3a180adf82 9d18c4f9b3f4fbbd 05f3590a9763ae01 22d424b90914e446
baae8a7d8671e717 37810fbc7bf88798 f29181b5345a75a3 b0d0455d075328bc e7595c7f83db30f0 ff512885a4477ab4
83340704e9cccbee d13101e30f4127aa fadaa823b1aa5f41 0bb9049258d0f5d1 765239ff35c2077d 17e1e7b3aad7de32
fdd8aedba7c00437
```

### MB-System 原生崩溃文件

下列 MB121（GSF）文件在 `mblist` 阶段发生原生崩溃，样本返回码为 −6，错误为 `corrupted size vs. prev_size`。生产解码器将这些文件记为 `mblist_crash`、0 文件格；各航次其余文件完成解码并进入联合 TVU。逐件文件键、路径和错误见 `decode_non_ok_files.parquet`，沿用原终态，不改原始数据或解码器。

| 批次 | 航次 | MB 格式 | 文件 | 字节 |
| --- | --- | --- | --- | --- |
| 3 TB | EX2106 | 121 | 3 | 31,835,137 |
| 3 TB | EX2403 | 121 | 4 | 17,244,503 |
| 3 TB | EX2501 | 121 | 2 | 19,050,133 |
| 3 TB | EX2505 | 121 | 14 | 90,102,962 |
| 3→6 TB | EX2402 | 121 | 3 | 60,425,568 |
| 3→6 TB | EX2406 | 121 | 3 | 60,225,767 |

### gzip 后缀与文件封装不符

KM0804 的以下两件文件记为 `source_gzip_corrupt`、0 文件格。两件均以 `.gz` 结尾，但文件头不含 gzip 标识，`gzip -dc` 均报 `not in gzip format`。原始文件头分别以 `000002660249`、`0000028a0249` 开始，保留原始文件及失败状态，不改名或复解。检查点见 `decode_terminal_checkpoints/3to6tb/KM0804.json`；KM0804 的其他文件完成解码并进入联合 TVU。

| 航次 | 文件键 | 文件 | 字节 |
| --- | --- | --- | --- |
| KM0804 | `99524c541be81276` | `em1002-085-205553-0001.mb56.gz` | 2,074,720 |
| KM0804 | `8cfaaf35639d77ca` | `em120-108-191333-0563.mb56.gz` | 5,898,204 |

### 按后缀判为 MB58 的零 ping 文件

从三批与历史 `swath_rebuild_20261120` 的文件台账标出 722 件 `.all(.gz)` 零 ping 文件。逐航次全读首件报文，逐文件检查 `D` 与 `X`/`N` 测深报文及对应测距报文。来源、字节、各航次零 ping 占比和样本报文见 `all_format_scan/cruises.tsv` 和 `zero_ping_files.parquet`。NBP1208 首、中、尾样本以 MB56 分别列出 5,210、2,422、175 个 ping，与 `D` 报文数相同，MB58 均为 0。三批中确认的旧式文件按精确文件键显式用 MB56 处理。

| 批次 | 航次 | 旧式零 ping 文件 | 字节 | 模型边际海洋格 | 模型来源 |
| --- | --- | --- | --- | --- | --- |
| 3tb | NBP1208 | 122 | 2,309,444,650 | 454 | fixed_queue_catalog_marginal |
| r3 | NBP0301 | 151 | 1,767,659,863 | 1,100 | GMRT_survey_swath_relative_to_r3 |
| r3 | TN228 | 158 | 1,012,956,865 | NA | no_candidate_or_GMRT_footprint |

历史 r3 命中航次中，可估计足迹相对正式 r3 的海洋格并集为 1,100 格，1 航次缺对应足迹。历史数基于整航次候选或 GMRT 条带。NBP0301 与 TN228 列入 r4 输入，TN228 待 MB56 解码后核算。

历史 REM-02MV 的 `15020141.all` 为 `swath_boxavg` 处理产物（74,010,552 B），误用 `.all` 后缀。MB58 与 MB56 均列出 0 ping，归为非原始多波束报文并排除，证据见 `all_format_scan/probe_historical.log`。

### 联合文件 TVU

文件 TVU 使用至少两个其他 NCEI 航次的等权中位数，保留当轮其他新航次和历史冻结参照。从 `swath_qc_20261120_file_r3` 的 1,999 个历史航次格产品取同格交集，实际纳入 1,786 个历史航次、3,247,446 个航次格。首批单独质控的同格参照为 600 个历史航次。历史原文件格减去历史排除格后重算深度中位数和格内离散度，保留文件数与深度中位数逐格核对。JAMSTEC 同格用于独立查证。沿用参照限幅 TVU 倍率 2，整文件排除门槛为至少 20 个重叠格且超限占比至少 50%，保留和复核文件移除留一超限格。本次将轮数上限设为 20，使 443 个航次在一次运行中完成迭代，实际以当轮零新增排除结束。

导航表与 RR2204 整航次表的匹配情况见 `navigation_rule_matches.tsv`。精确坏 ping 表匹配 0 条，见 `input_reviewed_ping_matches.parquet`。QC 减少 92,604 个文件格，移除原因为 `inconsistent_cell` 68,464、`excluded_unit` 24,140。文件处置为 `keep` 196,656、`review` 2,793、`exclude` 350。

| 轮次 | 有格文件 | 新增排除文件 | 状态 |
| --- | --- | --- | --- |
| 1 | 199,799 | 349 | continue |
| 2 | 199,450 | 1 | continue |
| 3 | 199,449 | 0 | stable |

| 比较 | 样本 | 文件格 | NMAD (m) | 绝对残差 P95 (m) |
| --- | --- | --- | --- | --- |
| loo | initial | 2,490,505 | 17.26 | 155.31 |
| jamstec | initial | 465,640 | 24.93 | 162.44 |
| loo | retained_recomputed | 2,400,366 | 16.16 | 106.64 |
| jamstec | retained_recomputed | 461,514 | 24.64 | 149.63 |
| loo | matched_initial | 2,400,366 | 16.22 | 107.56 |
| loo | matched_retained | 2,400,366 | 16.16 | 106.64 |
| jamstec | matched_initial | 461,514 | 24.64 | 149.63 |
| jamstec | matched_retained | 461,514 | 24.64 | 149.63 |

## 相对正式 r3 的实测净增

从正式 r3 的 18 个纬带读取 30,876,431 个有效主值格，其中 30,861,187 个为海洋格。GEBCO_2024 以 16 个 15″ 子格中至少 8 格高程 < 0 判定 1′ 海洋格，共 154,024,325 格、362,054,563 km²。面积为占据格面积。末列按首批、3 TB、3→6 TB 顺序取并集后计算。

| 阶段 | 批次 | 航次格之和 | 海洋格并集 | 相对 r3 净增格 | 净增格数 (百分点) | 净增面积 (百分点) | 扣前批的净增格 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 解码 | 首批 | 886,029 | 859,119 | 495,591 | +0.32176 | +0.25696 | 495,591 |
| 解码 | 3 TB | 2,918,769 | 2,678,197 | 1,312,551 | +0.85217 | +0.95284 | 1,281,334 |
| 解码 | 3→6 TB | 922,912 | 838,979 | 233,498 | +0.15160 | +0.16369 | 186,811 |
| 解码 | 三批并集 | 4,727,710 | 4,096,560 | 1,963,736 | +1.27495 | +1.31474 | 合计 |
| 联合 TVU | 首批 | 877,820 | 853,656 | 494,956 | +0.32135 | +0.25676 | 494,956 |
| 联合 TVU | 3 TB | 2,903,391 | 2,666,995 | 1,311,541 | +0.85152 | +0.95225 | 1,280,795 |
| 联合 TVU | 3→6 TB | 912,079 | 830,994 | 233,185 | +0.15139 | +0.16345 | 186,755 |
| 联合 TVU | 三批并集 | 4,693,290 | 4,078,245 | 1,962,506 | +1.27415 | +1.31407 | 合计 |

首批单独 TVU 净增 495,393 格（+0.32163 个百分点）。联合运行中首批净增 494,956 格。逐航次地理格、海洋格、净增面积、文件数和目录顺序边际增量见 `coverage_by_cruise.tsv`。

### 候选模型

对实际 234 和 175 航次用原候选中央条带复算，AT11L14 对应模型航次 AT11L12。折算沿用首批同基准 TVU 比值 0.739560。模型与实测都扣正式 r3、20 个试点的 TVU 保留格和首批单独 TVU 保留格。3→6 TB 模型扣 3 TB 的模型格，3→6 TB 实测按各阶段扣 3 TB 的实测格。

| 比较 | 中央估计格 | 折算格 / 百分点 | 解码格 / 百分点 | 联合 TVU 格 / 百分点 | TVU 与模型同格 |
| --- | --- | --- | --- | --- | --- |
| 3 TB 原候选（240 航次） | 1,274,699 | 942,716 / +0.61206 | NA | NA | NA |
| 3 TB 固定清单 | 1,269,871 | 939,146 / +0.60974 | 1,271,239 / +0.82535 | 1,270,446 / +0.82483 | 1,160,395 |
| 3→6 TB 固定清单 | 175,125 | 129,515 / +0.08409 | 186,562 / +0.12113 | 186,501 / +0.12109 | 157,257 |

## 专项诊断

### JAMSTEC 同格千米级偏深

差值为 NCEI 深度减 JAMSTEC 深度。保留文件格据联合 TVU 的移除表重建，并逐航次核对地理格并集。

| 阶段 | 观察单元 | JAMSTEC 可比格 | 偏深 >1,000 m | 偏浅 >1,000 m | 有偏深格的航次 |
| --- | --- | --- | --- | --- | --- |
| 解码 | 文件格 | 465,640 | 1,962 | 1,183 | 55 |
| 解码 | 航次格 | 248,868 | 595 | 567 | 46 |
| 联合 TVU | 文件格 | 461,514 | 1,273 | 955 | 36 |
| 联合 TVU | 航次格 | 247,668 | 527 | 486 | 28 |

| TVU 后航次 | 偏深文件格 | 涉及文件 | 最大差 (m) | 有至少 2 个其他 NCEI 航次的文件格 |
| --- | --- | --- | --- | --- |
| MV0909 | 368 | 14 | 2169.7 | 0 |
| MV1003 | 195 | 69 | 5631.6 | 0 |
| RR1205 | 135 | 10 | 5466.8 | 0 |
| MV1304 | 105 | 20 | 10691.4 | 0 |
| RR1309 | 105 | 17 | 4607.9 | 0 |
| ZHNG08RR | 105 | 14 | 5435.9 | 0 |
| SKQ202408S | 83 | 12 | 1772.8 | 0 |
| SR1913 | 55 | 25 | 6515.7 | 0 |
| HLY0501 | 17 | 4 | 1734.5 | 0 |
| RR1016 | 14 | 10 | 6300.5 | 0 |

逐文件路径、格坐标、偏差和可用 NCEI 航次数见 `jamstec_file_comparison.parquet` 和 `jamstec_deep_file_cells.parquet`，逐航次与格式见 `jamstec_by_cruise.tsv`、`jamstec_by_format.tsv`。同格偏深用于定位待复查个案。晚回波底检的判定需看单 ping 的声束和双程走时。

#### TVU 保留偏深文件的补查

TVU 后比 JAMSTEC 深超过 1,000 m 的文件格共 1,273 个，涉及 36 航次；其中有至少两个其他 NCEI 航次可用的文件格为 0 个。表中差值和深度比均限于这些偏深文件格。

| 航次 | 文件 | 文件格 | 差值中位数 (m) | 深度比中位数 | 深度比 Q25–Q75 |
| --- | --- | --- | --- | --- | --- |
| MV0909 | 14 | 368 | 1854.7 | 1.989 | 1.907–2.008 |
| MV1003 | 69 | 195 | 4374.4 | 4.004 | 3.086–4.845 |
| RR1205 | 10 | 135 | 3643.3 | 2.776 | 2.218–3.212 |
| MV1304 | 20 | 105 | 4215.6 | 1.733 | 1.295–10.887 |
| RR1309 | 17 | 105 | 3037.4 | 2.071 | 1.799–2.243 |
| SKQ202408S | 12 | 83 | 1185.3 | 1.279 | 1.249–1.377 |
| SR1913 | 25 | 55 | 2186.6 | 1.652 | 1.291–2.045 |

MV0909 的深度比中位数为 1.989，Q25–Q75 为 1.907–2.008，列为约两倍水深的多次回波误底候选。MV1003 的深度比中位数为 4.004，Q25–Q75 为 3.086–4.845，记录为分布较宽的同格深度分歧；其余航次同样保留同格分歧记录。该比较使用 1′ 格中位深度，误底判定仍需单 ping 声束与双程走时。上述文件保留本次 TVU 处置，逐文件证据见 `jamstec_deep_file_cells.parquet` 和 `jamstec_retained_deep_followup.tsv`。

### 导航纬度跨度

| 批次 | 原始跨度 >20° | 解码采用跨度 >20° | TVU 保留跨度 >20° | 最大采用跨度 (°) 解码 / TVU | 原始坐标越界文件 | 导航速度拒绝 ping | 格时标两端为 Unix 0 解码 / TVU |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 3 TB | 17,413 | 9 | 8 | 64.533 / 64.533 | 0 | 42,426 | 0 / 0 |
| 3→6 TB | 17,277 | 1 | 1 | 55.767 / 55.767 | 0 | 137,786 | 0 / 0 |
| 首批 | 212 | 0 | 0 | 4.533 / 4.533 | 2 | 74 | 0 / 0 |

逐文件原始纬度、采用格纬度跨度、时标和越界证据见 `navigation_diagnostics_files.parquet`。

TVU 保留的 9 个大跨度文件来自 5 航次，共 1,056 个文件格。逐文件按最大相邻纬度间隔分成两组，表中给出较小组的格数与采用声束数；采用格时段取格内最早与最晚 ping 时标。NBP1408 与 SKQ201505S 分别在约 1.00 h、1.93 h 内包含纬度相隔 49.57°、55.50° 的格组，列为航位与时标不连续的复核记录。

| 航次 | 文件键 | 保留文件格 | 纬度跨度 (°) | 最大纬度间隔 (°) | 采用格时段 (h) | 较小组格数 | 较小组声束数 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| AT11L30 | `1b189bb8fc36be2f` | 77 | 23.883 | 19.617 | 7.808 | 1 | 61 |
| AT11L30 | `6776404b8c0ac5cb` | 142 | 41.900 | 30.550 | 20.968 | 1 | 61 |
| AT11L30 | `829a69e7b4726062` | 340 | 51.733 | 18.983 | 24.000 | 2 | 121 |
| KN166L02 | `e1d144557c774664` | 30 | 20.117 | 19.900 | 21.488 | 3 | 123 |
| KN166L02 | `411f1fe3ff40e8bb` | 119 | 21.117 | 17.417 | 24.000 | 3 | 121 |
| KN166L12 | `95d7d76f5b803910` | 40 | 64.533 | 33.367 | 23.999 | 1 | 14 |
| KN166L12 | `f5f34ad82740d347` | 211 | 43.283 | 42.950 | 23.999 | 1 | 124 |
| NBP1408 | `a92bf0075f574e64` | 46 | 49.667 | 49.567 | 0.999 | 2 | 249 |
| SKQ201505S | `616822e5f4fd98a9` | 51 | 55.767 | 55.500 | 1.926 | 3 | 4939 |

这些文件覆盖 450 个不在正式 r3 中的海洋格，按上述分组得到的较小组覆盖其中 13 格。计数相对正式 r3 取并集，未扣其他新增文件。沿用本轮既定导航与 TVU 规则，保留文件键与测量证据供导航复核，见 `navigation_retained_span_followup.tsv`；复算入口为固定树下 `python "$w/retained_outlier_followup.py"`。

### NCEI 和 JAMSTEC 参照缺口

| 阶段 | 参照状态 | 全部文件格 | 海洋文件格 | 海洋地理格 |
| --- | --- | --- | --- | --- |
| 解码 | 无冻结 NCEI 与 JAMSTEC | 4,310,368 | 4,309,419 | 2,316,090 |
| 解码 | 无任何其他 NCEI 航次与 JAMSTEC | 3,568,452 | 3,567,539 | 2,126,084 |
| 解码 | 其他 NCEI 航次少于 2 个且无 JAMSTEC | 5,554,496 | 5,553,274 | 3,095,104 |
| 联合 TVU | 无冻结 NCEI 与 JAMSTEC | 4,294,761 | 4,293,860 | 2,314,276 |
| 联合 TVU | 无任何其他 NCEI 航次与 JAMSTEC | 3,564,061 | 3,563,192 | 2,125,537 |
| 联合 TVU | 其他 NCEI 航次少于 2 个且无 JAMSTEC | 5,551,920 | 5,550,739 | 3,096,186 |

无任何其他 NCEI 航次的口径包括同批其他航次。逐批与完整计数见 `reference_coverage.tsv`。

## 运行、产物与恢复

- 完成时间 `2026-12-05T17:10+01:00`，生产固定提交 `d77a443984d105c9f39f9ff199410305da7627a0`，工作树 `/mnt/data2/00-Data/ship_r3_6tb_d77a443`。解释器 `/opt/miniforge3/bin/python`，MB-System `5.8.3beta16-1d9a52ce+48093946+readfix`。

- 工作目录 `/mnt/data5/00-Data/ship/ncei/_work/r3_ncei_6tb_processing`。解码入口 `bash "$w/start_decode.sh" 3tb bulk 16 3`，服务 `ship-r3-6tb-decode-3tb-bulk-20261204.service`。`ship-r3-6tb-decode-followup-20261204.service` 执行 `bash "$w/after_3tb.sh"`，在第二批下载和整航次输入核对后用 `start_decode.sh` 启动 3→6 TB 解码。

- 原始树 `/mnt/data5/00-Data/ship/ncei/raw_round2/platforms_tree`，台账 `/mnt/data2/00-Data/ship/ncei/manifests/round2_download_log.parquet`，坏 ping 表 `/mnt/data2/00-Data/ship/ncei/derived/swath_rebuild_check/reference_final/excluded_pings.parquet`。生产输出 `/mnt/data5/00-Data/ship/ncei/derived/swath_r3_6tb_20261204_3tb` 与 `/mnt/data5/00-Data/ship/ncei/derived/swath_r3_6tb_20261204_3to6tb`；首批沿用 `/mnt/data5/00-Data/ship/ncei/derived/swath_r3_batch1_20261129`。`/mnt/data5/00-Data/ship/ncei/derived/swath_r3_6tb_20261204_joint_input` 以文件格和航次格软链接供联合 QC 读取，保存合并后的源文件和航次台账。

- `ship-r3-6tb-joint-qc-20261204.service` 执行 `bash "$w/run_qc.sh"`，日志 `qc.log`，输出 `/mnt/data5/00-Data/ship/ncei/derived/swath_qc_r3_6tb_20261204`。复算时生产服务退出后运行 `bash "$w/run_measurements.sh"`，日志 `measurements.log`。海洋掩膜可在固定树执行 `/opt/miniforge3/bin/python "$w/prepare_coverage.py"` 重建，源为 `/mnt/data2/00-Data/bathymetry/GEBCO/GEBCO_2024.nc` 与 `/mnt/data2/00-Data/ship/ncei/derived/global_grid_1min_r3`。

- 解码恢复先核对对应服务已退出，再以新服务标签运行 `bash "$w/start_decode.sh" <批次> <标签> 16 3`。入口自动使用 `--resume` 跳过已 completed 航次。QC 倘有未完成的输出，先把本次 QC 目录移到空闲位置留证，再重跑 `run_qc.sh`。完整 QC 的复算入口先沿用既有冻结参照与 QC 产品。

- 生产进程限 48 逻辑 CPU，scratch 限 150 GiB，抽样占用峰值 70.91 GiB。data5 最低抽样可用 8.677 TB，任务数据文件落盘占用 6.434 GB。NCEI 处理产物位于 data5，代码树与各盘阶段用量见 `disk_usage.log` 及各服务日志。

- RC04 单航次服务 `ship-r3-6tb-decode-3tb-rc04-20261204.service` 执行 `bash "$w/run_isolated.sh" 3tb RC04 8`，日志 `decode_3tb_rc04.log`。恢复时使用同一份 `decode_file_isolations/3tb/RC04/file_dispositions.tsv` 和软链接输入。
