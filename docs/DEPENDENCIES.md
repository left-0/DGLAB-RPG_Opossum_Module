# 依赖和联网行为

## 普通用户

便携版包含 Python、Tk 和 Python 运行依赖，无需安装 Python。Windows 10/11 x64，蓝牙直连需要 BLE 适配器。源码依赖固定在 `requirements.txt`。

Unity Mono 的补丁工具依赖 .NET Framework；Unity IL2CPP 加载器依赖 .NET 6 Desktop Runtime x64 和 Visual C++ 运行库。请从 Microsoft 官方获取，程序不修改系统安装。

**遗留运行时限制：**MelonLoader 0.7.3 的 IL2CPP 部分仍要求 .NET 6；Microsoft 已在 2024-11-12 结束该版本支持。当前未将其强行改到新运行时，以免破坏已有适配。此兼容性依赖不适合当作持续受安全支持的组件；迁移需另行适配和测试。来源：[MelonLoader 要求](https://github.com/LavaGang/MelonLoader/tree/v0.7.3#requirements)、[Microsoft 支持策略](https://dotnet.microsoft.com/en-us/platform/support/policy/dotnet-core)。

## 不随公开包分发的可选二进制

| 组件 | 固定版本 | 官方下载 | SHA-256 |
| --- | --- | --- | --- |
| vgmstream Windows x64 | r2168 | [vgmstream-win64.zip](https://github.com/vgmstream/vgmstream/releases/download/r2168/vgmstream-win64.zip) | `692d45070852a35c1fa42726aa3c9de528e44eec925d37d99b1074256b99a229` |
| MelonLoader x64 | 0.7.3 | [MelonLoader.x64.zip](https://github.com/LavaGang/MelonLoader/releases/download/v0.7.3/MelonLoader.x64.zip) | `5b2b2f3d1cd42b59ec886c5bdc2663edae87a0097a4f4a8f58c0965a99dda416` |

首次需要时从官方 HTTPS 地址下载到程序旁的 `第三方组件/`。校验不符则拒绝使用，下载失败可重试；已经完成的缓存按程序内固定的逐文件哈希校验后复用，不信任缓存目录内可修改的校验清单。使用组件前应阅读上游许可证和运行要求。下载不传输个人规则、配对口令或游戏内容。

vgmstream r2168 的官方 x64 包使用 FFmpeg n9.0.2（其自报许可为 LGPL-2.1-or-later），并含 mpg123 等库。较旧包中的 `libg719_decode.dll` 不再包含在本版下载包内。本项目不重新分发外部解码包或 DLL；下载后的本机缓存也不得加入本项目发布文件。完整来源和构建说明见 [vgmstream r2168](https://github.com/vgmstream/vgmstream/tree/r2168)。若未来要预装或再分发，仍需按各组件原始条款保留声明及提供相应源码。

MelonLoader 不由本项目重新打包分发。其 Apache-2.0 许可证及所含第三方组件的许可、源码等以 [0.7.3 上游仓库](https://github.com/LavaGang/MelonLoader/tree/v0.7.3) 为准。运行时可能下载 IL2CPP 所需的额外文件；请参阅其上游说明。

## 提前准备和离线使用

在可以联网的机器，从源码目录执行：

```powershell
.\.venv\Scripts\python.exe tools/prepare_optional.py all
```

也可以只准备 `decoder` 或 `loader`。完成后将整个 `第三方组件` 文件夹复制到要使用的程序旁，可离线复用，不必重复下载。

没有源码环境时，可先在联网机器的便携版中使用一次所需的试听或安装功能，再复制这个缓存目录。不要将此个人运行缓存作为本项目的公开发布包。

## 本机服务和设备连接

游戏事件服务只监听 `127.0.0.1`，默认 17321，带首次运行生成的随机口令。安装插件时才将本机口令写入选定游戏的适配配置。局域网模式才启动面向局域网的服务，默认 17322；本机控制端另需口令请求头，不能只凭回环地址取得控制身份。局域网手机连接仍使用未加密 ws，仅在可信局域网内使用，不要映射到公网；公网中继和 PC 蓝牙仅在选择连接后启用。公开包首启自动连接关闭，可由用户自行开启。

默认公网中继地址是公开服务地址，不是个人口令。使用公网中继时，配对及设备指令经过所选服务；局域网和蓝牙模式可按对应条件使用。项目未内置遥测或自动上传个人配置的功能。
