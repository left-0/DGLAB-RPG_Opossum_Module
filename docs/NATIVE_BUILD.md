# 本机桥接组件

仓库只附本项目的桥接程序及许可明确的 Mono.Cecil，未附原始游戏 EXE、UnityEngine、Assembly-CSharp、音频或存档。`vendor/manifest.json` 记录所有附带文件的 SHA-256 和来源。

| 输出目录 / 组件 | 项目源码 | 重建条件 |
| --- | --- | --- |
| `vendor/kurea-runtime` | `plugin/KureaAudio/Bridge.cs`、`Patcher.cs` | .NET Framework csc、对应 Unity Mono 的引用程序集、Mono.Cecil 0.11.6；`tools/build_kurea.ps1 -Game <目录>` |
| `vendor/unity-runtime` | `plugin/KureaAudio/Bridge.cs` 的 UNITY_MONO 分支、`plugin/UnityAudio/Patcher.cs` | 对应 Unity 引用程序集；`tools/build_unity_audio.ps1 -Game <目录>` |
| `vendor/yaku-runtime/Dglab.Yaku.dll` | `plugin/YakuAudio/Bridge.cs` | .NET 6 / Roslyn 编译器、MelonLoader 0.7.3、匹配 IL2CPP 互操作引用；`tools/build_yaku.ps1 -Game <目录> -Compiler <csc.dll>` |
| `vendor/cocos-runtime` | `plugin/HealAudio/bridge.c` | Zig 0.15.2、匹配的 Cocos 导入符号；`python tools/build_heal_bridge.py <自有游戏目录> <zig.exe> <输出目录>` |
| `vendor/heal-audio-runtime` | `plugin/HealAudio/decrypt_audio.c`、`third_party/twofish.c` | `tools/build_heal_audio.ps1 -Zig <zig.exe>` |
| `vendor/kawagoe-runtime/lua5.1.dll` | `plugin/KawagoeAudio/proxy.c`、`proxy.def` | Zig 0.15.2；见下方命令 |

Kawagoe 的 lua5.1.dll 是本项目转发代理，并非游戏原版 Lua 库。它调用安装时备份的原库。

```powershell
zig cc -target x86_64-windows-gnu -shared -O2 -s plugin/KawagoeAudio/proxy.c plugin/KawagoeAudio/proxy.def -lwinhttp -o build/lua5.1.dll
```

原生脚本默认写入 `build/`。检查重建结果后，手动替换对应 `vendor/` 文件并重新生成清单；不会自动覆盖用户游戏。`Bridge.cs` 的 Unity Mono 与专用 Kurea 构建共用源码，但条件编译参数不同。

源码中的游戏版本检测和索引用于拒绝未知资源，不能据此声称覆盖全部 Unity / Cocos 版本。若要支持新版本，须提供接口和生命周期测试；不要把用于引用的商业程序集放入提交。

## Mono.Cecil

附带版本 0.11.6，MIT 许可证见 `LICENSES/Mono.Cecil.txt`。上游源码：[jbevain/cecil 0.11.6](https://github.com/jbevain/cecil/tree/0.11.6)，官方包：[NuGet Mono.Cecil 0.11.6](https://www.nuget.org/packages/Mono.Cecil/0.11.6)。补丁工具动态加载同目录程序集，可自行重建和替换。
