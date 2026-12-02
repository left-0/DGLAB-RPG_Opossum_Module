# 测试范围

```powershell
python -m unittest discover -s tests
node --test tests/plugin.test.cjs
python controller/app.py --self-test build/selfcheck.json
dist/DGLAB-RPG/DGLAB-RPG.exe --self-test build/exe-selfcheck.json
```

先创建 `build` 目录。Python 单元测试覆盖规则、调度、响度、会话清理、本机服务和数据处理；Node 测试以隔离的引擎对象验证插件。GUI 自检使用临时配置，不连接硬件；不要在实际输出中同时运行。

公开版首启测试另使用全新临时配置，确认没有默认游戏和规则、自动连接关闭、生成不同口令。可选下载组件测试使用内存 ZIP 和模拟网络，验证哈希失败、断网、允许文件清单及缓存复用。

以下资源测试默认不访问任何用户目录，需显式提供自行拥有的测试文件：

| 环境变量 | 内容 |
| --- | --- |
| `DGLAB_TEST_ENCRYPTED_GAME` | 含 `data/System.json` 和所需加密音频的内容目录 |
| `DGLAB_TEST_AUDIO_CASES` | 本机 JSON 路径；内容是 `[[游戏目录, 类别, 名称], ...]` |
| `DGLAB_TEST_MV_MANAGERS` / `DGLAB_TEST_MV_WINDOWS` | MV 的 rpg_managers.js / rpg_windows.js |
| `DGLAB_TEST_MV_JS_DIR` | 含 rpg_managers.js 和 rpg_core.js 的目录，末尾带路径分隔符 |
| `DGLAB_TEST_AUDIOVOICE_PLUGIN` / `DGLAB_TEST_NOTIFY_PLUGIN` | 自有 AudioVoice / Torigoya NotifyMessage 测试脚本 |

真实游戏隔离测试工具位于 `tests/smoke_*.py` 和 `tools/smoke_*.py`。运行前阅读参数与代码；它们需要用户提供游戏副本和相关运行组件，不能替代普通单元测试。

软件测试、隔离引擎验证、真实游戏验证和物理设备验证应分别报告。公开版准备过程中没有连接负鼠；测试通过不表示每个游戏场景或硬件链路均经验证。
