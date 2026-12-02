# 第三方软件和资源声明

根目录 GPL-3.0-only 许可证适用于本项目原创代码及公开版改动，不替代下列组件的原始许可证。`LICENSES/` 保留许可全文；Python 包的具体文件清单、版本和项目元数据见 `LICENSES/python/manifest.json`。分发时保留本文件及许可证目录。

## 波形及源码参考

蓝牙协议参考来自 [dglab-bluetooth-protocol](https://github.com/dungeonlab-open/dglab-bluetooth-protocol)。该仓库当前未见通用 LICENSE 文件，中文 README 允许爱好者据协议开发，并声明相关内容未经授权不得用于商业用途。应将其与下面 GPL-3.0 波形授权区分；本次整理没有核验或取得单独商业许可，也不将协议文档重新声明为 GPL。涉及商业集成时请向上游确认具体范围。参见 [中文使用声明](https://github.com/dungeonlab-open/dglab-bluetooth-protocol/blob/main/README_CN.md)、[本项目的授权说明](docs/UPSTREAM_LICENSES.md)。

| 内容 | 来源 / 授权 | 本包位置 |
| --- | --- | --- |
| OVC 双通道波形 | [dungeonlab-open/dglab-kit](https://github.com/dungeonlab-open/dglab-kit/blob/main/src/waveform/ovc.ts)，GPL-3.0 | `负鼠波形/` 含原始源文件、生成 JSON、来源说明与原许可证 |
| PGMMV 封装读取参考 | [blluv/pgmm_decrypt](https://github.com/blluv/pgmm_decrypt)，MIT，Copyright 2022 blluv | `LICENSES/pgmm_decrypt.txt` 及 `plugin/HealAudio/third_party/` |
| Twofish 0.3 | Niels Ferguson，Copyright 2002，允许使用和修改，保留版权声明 | `LICENSES/Twofish.txt`，`plugin/HealAudio/third_party/twofish.c/.h` 保留完整原始声明 |
| PAK 格式参考 | [GARbro / Debonosu ArcPAK](https://github.com/morkt/GARbro/blob/master/ArcFormats/Debonosu/ArcPAK.cs)，MIT | `LICENSES/GARbro.txt`；本项目的归档读取实现位于 `controller/kawagoe_audio.py` |

本项目图标为为此软件生成并选择的图稿，原始 PNG / ICO 位于 `assets/`；随本项目提供，不使用 DG-LAB 官方商标作为本项目标识。游戏名称、索引名称不表示权利转让。所有游戏程序、原始素材、存档和商业引擎程序集均不随包提供。

## 随包的本项目桥接程序

`vendor/` 中 Dglab.Kurea.dll、Dglab.UnityAudio.dll、Dglab.Yaku.dll、两个补丁工具、Cocos / 音频解密 DLL、Lua 转发代理均来自本仓库 `plugin/` 源码，按本项目许可证提供；其中 Twofish 部分仍保留原始授权。`docs/NATIVE_BUILD.md` 记录重建条件，`vendor/manifest.json` 记录文件哈希。

Mono.Cecil **0.11.6**：MIT，Copyright Jb Evain / Novell；原文见 `LICENSES/Mono.Cecil.txt`，运行目录亦保留原文。[源码](https://github.com/jbevain/cecil/tree/0.11.6)、[官方 NuGet 包](https://www.nuget.org/packages/Mono.Cecil/0.11.6)。补丁工具动态使用该组件，未包含游戏的程序集。

## Python 与运行依赖

便携版使用 CPython **3.13.17**，PSF License 及其第三方声明见 `LICENSES/Python.txt`；Tcl/Tk 相关许可亦保存在 `LICENSES/`。

| 组件 | 固定版本 | 原始授权 |
| --- | --- | --- |
| websocket-client | 1.8.0 | Apache-2.0 |
| qrcode | 8.2 | BSD-3-Clause |
| Pillow | 13.0.0 | HPND 及其包含库的声明；详见所附完整许可 |
| bleak | 1.1.1 | MIT |
| websockets | 15.0.1 | BSD-3-Clause |
| lz4 | 4.4.5 | BSD 及所附 LZ4 原文 |
| pefile | 2023.2.7 | MIT |
| colorama | 0.4.6 | BSD-3-Clause |
| typing_extensions | 4.16.0 | PSF-2.0 |
| PyWinRT runtime 与 Windows API 投影 | 3.2.1 | MIT；见 `LICENSES/PyWinRT.txt` |

各 Python 项目的主页和完整许可均记录在 `LICENSES/python/`，PyWinRT 的许可全文单独附在 `LICENSES/PyWinRT.txt`，适用于该系列投影包。

## 构建工具

PyInstaller **6.16.0** 本身使用 GPL-2.0-or-later 并包含其官方 bootloader exception；该例外允许构建程序按其自身许可证分发。此处原文随 `LICENSES/python/pyinstaller/` 保留，不以概述替代原文。

构建依赖另含 pyinstaller-hooks-contrib 2026.8、altgraph 0.17.5、packaging 26.4、pywin32-ctypes 0.2.3、setuptools 84.2.1。它们的原始许可一并保留。标准 Python、WiX / Zig / .NET 编译器本身无需作为源码运行依赖安装；本仓库不分发编译工具安装包。

## 按需下载的外部工具

本公开源代码和便携发布包**不含** vgmstream、FFmpeg、mpg123 或 MelonLoader 的二进制包；只含固定官方 URL、SHA-256 和下载逻辑。下载仅在用户执行对应功能时发生，结果为本机运行缓存，不属于本项目分发文件。

- [vgmstream r2168](https://github.com/vgmstream/vgmstream/tree/r2168)：主库为 ISC 授权，解码 DLL 各有独立授权。当前 x64 下载包的 FFmpeg 自报版本 n9.0.2、LGPL-2.1-or-later；不包含旧包中的 libg719_decode.dll。解码包整体不随本项目分发。源码和构建选项见 [上游仓库](https://github.com/vgmstream/vgmstream/tree/r2168) 及 [构建脚本](https://github.com/vgmstream/vgmstream/blob/r2168/ext_libs/extra/ffmpeg_options.txt)。
- [MelonLoader 0.7.3](https://github.com/LavaGang/MelonLoader/tree/v0.7.3)：Apache-2.0，内部库另有 MIT、LGPL 等许可证。它在游戏目录自行部署的组件和运行时下载的引擎库遵守各自原始条款。本项目不把其二进制、商业引擎引用程序集或加载器缓存放入公开发布包。

若将这些下载结果另行打包发布，需自行遵守对应源代码提供、许可和声明等义务，不能用本项目的根许可证替代。操作方式见 `docs/DEPENDENCIES.md`。

## 源码与发布

发布本项目便携 EXE 时，应同时提供同版本完整项目源码、构建说明和这些第三方许可。公开源码归档包含控制器、各桥接源码、构建脚本和本项目附带资源；它不包含个人配置或商业游戏资源。
