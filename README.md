# DGLAB-RPG / 负鼠模块

<img src="assets/app.png" width="120" alt="DGLAB-RPG 图标">

**1.0 正式版 · Windows 10/11 x64**

本项目由维护者免费开源分享，为非官方社区工具。项目代码按 GPL-3.0 发布，第三方内容保留各自许可。

## 使用说明

### 项目用途

本项目为提高黄油RPG的沉浸体验感而开发。电动往复式装置由于往复频率限制被排除，最终选用了地牢实验室的负鼠振动控制装置。

### 触发方式

可通过不同的振动触发方式满足多种xp，例如：

- 某些文字
- 受击音效
- h攻击音效
- 活塞声
- 喘息声

同时支持多种振动方式：

- 跟随音量大小实时变化
- 固定持续时间
- 与音频同长
- 不同波形振动

### 页面功能

| 页面/模块 | 负责内容 |
| --- | --- |
| 首页 | 负责状态栏显示与添加、编辑规则，可以在音视频播放日志/触发规则中添加规则。 |
| 连接与配置界面 | 负责连接设备、安装游戏插件、导入翻译文件、导出游戏源音频以试听筛选（可用音效主要在bgs、se、voice三类文件夹中）。 |
| 波形控制页面 | 负责编辑波形与设置波形播放停止等快捷键。 |
| 音视频规则生成器页面 | 负责试听后批量导入所需规则。 |
| RPG Maker 游戏工具界面 | 负责帮心急的人快速进入到游戏CG阶段。 |
| 实时输出波形 | 负责生成一个波形显示悬浮窗。 |

### 推荐使用流程

1. 在连接与配置页面连接设备，然后新建配置。
2. 安装游戏插件；导入翻译JSON（可选）。
3. 一键导出可播放音频，到游戏文件夹中试听并选取音频。
4. 将音频拖入音频规则生成器页面，生成参数并生成JSON。
5. 一键导入触发规则。
6. 实时输出波形（可选）。
7. 在连接与配置页面选取游戏，然后打开游戏。
8. 如果有缺漏，在游戏联动页面的音视频播放日志里添加。

监听游戏的文字和音频播放，按自定义规则控制 DG-LAB 负鼠的 A/B 通道。支持固定波形、跟随响度和自定义响度曲线；提供音频日志、试听、导出及置顶心形波形显示。

这是清除个人数据后的公开版。首次启动没有游戏目录、规则、设备地址或既有配对口令；本机口令首次运行随机生成。默认关闭自动连接。源码和便携版均不含游戏资源。

## 使用便携版

1. 下载并完整解压 Windows x64 发布压缩包，在可写目录运行 `DGLAB-RPG.exe`。保留同目录 `_internal`，不需要另装 Python。
2. 打开「连接与配置」，选游戏目录。**保存并退出游戏后**点击「安装 / 更新游戏插件」，程序自动识别兼容的引擎并先备份。随后重新启动游戏。
3. 连接负鼠：选择公网中继、局域网或 PC 蓝牙。公网默认地址是官方 `wss://trex.dungeon-lab.cn/v4`；手机使用 DG-LAB 4 连接负鼠后扫码配对。首次连接由你点击发起，之后可勾选自动连接。
4. 在音频日志选中声音，添加音频规则；或者添加文字关键词规则。设置通道、强度、时长、波形及优先级后保存。
5. 音频规则默认「跟随响度」、AB 通道、无冷却；时长 `s-d` 表示与音频同步。可从小强度开始调整，顶部上限会限制最终输出。右上「停止输出」立即清空软件任务并尝试发送停止指令。

部分游戏需要附加运行库：Unity IL2CPP 适配需要 .NET 6 Desktop Runtime x64 和 Visual C++ 运行库；Unity Mono 安装工具需要 .NET Framework。程序不会替你安装系统运行库。

Unity IL2CPP 使用的 .NET 6 已结束官方支持，当前为兼容现有加载器保留此依赖，后续仍需迁移。公开前风险复核及限制见 [SECURITY_REVIEW.md](docs/SECURITY_REVIEW.md)，不能将通过软件测试理解为零风险或杀毒认证。

**可选组件联网说明：**首次处理需要 vgmstream 的音频，或首次安装 Unity IL2CPP 适配时，会从官方 GitHub 下载固定版本组件并验证 SHA-256，保存到本机 `第三方组件` 文件夹。之后可复用。公开包不预装这些外部二进制；离线准备和来源见 [依赖说明](docs/DEPENDENCIES.md)。首次启动不会下载组件。

## 兼容范围

| 引擎或接口 | 实时联动 | 试听和导出 |
| --- | --- | --- |
| RPG Maker MV / MZ | 标准文字、音频和部分扩展提示接口 | 标准、加密音频；优先 OGG，重复 M4A 去重 |
| RPG Maker VX Ace / RGSS3 | 标准 SE / ME / BGM / BGS 接口 | 游戏目录内可读取音频；外置 RTP 另行处理 |
| Electron WebAudio / HTMLAudio | 兼容接口的播放、重播、循环和停止 | 可读取的音频资源 |
| Unity Mono | 兼容 AudioSource 接口及核验过的程序集结构 | 已支持的资源布局或内置元数据索引 |
| Unity IL2CPP | 满足当前版本检测条件的构建，使用 MelonLoader | 支持的资源布局及元数据索引 |
| Pixel Game Maker MV / Cocos | 满足接口、导入表和文件布局检查的构建 | 已支持封装及标准音频 |
| NScripter / Kawagoe Lua | 已支持的脚本、Lua 和音频接口 | 已支持的音频目录 / 归档布局 |

**同引擎不等于所有版本都兼容。**未知结构、哈希不符、已有加载器冲突时会停止安装。绕过标准播放器的声音可能无法采集。Unity 内置索引只含名称、时长、偏移等元数据，不包含音频或游戏程序集；资源版本不同会拒绝按旧索引解码。

## 规则和输出

- 第一页和第六页共享规则及编辑；支持名称筛选、排序、批量修改、导入与导出。规则示例见 [examples/rules.json](examples/rules.json)，可用「导入规则」读取；示例默认停用。
- 音频名按文件名匹配。`voice/example` 可限制子目录。多个音频名导入后分别保存为规则。
- 同名重播和循环依照播放事件处理；设置冷却会抑制冷却期内的触发。停止、切歌、游戏退出或新会话到来时清理对应任务，仍在播放的其他音频可以按优先级接续。
- 跟随响度默认脉冲对比度 **2.0**、回落 **10ms**，采样间隔 25ms。规则里明确保存的值优先；可调自定义映射和最低振动强度。
- 顶部额外强度按整数加减，最终仍受上限约束。波形页可设播放、停止、额外 +1、-1 和恢复 +0 的全局快捷键。
- 第四页是音频规则生成器；第五页是 RPG Maker MV/MZ 技能和物品工具；第七页可调整心形悬浮窗及动画。

悬浮窗显示的是软件计算结果，未连接设备时也能预览，不能据此判断设备已收到指令。断网、系统崩溃或硬件故障时，软件无法保证最后一条停止消息送达；音频输出采用短分段续发。

## 从源码运行

安装标准 **CPython 3.13 x64（包含 Tcl/Tk）**。在项目根目录执行：

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe controller/app.py
```

运行时会在项目根目录生成 `settings.json`，它包含本机口令、游戏目录和个人规则，已被 `.gitignore` 排除。不要手动将其加入仓库。不要将已安装到游戏的配置文件和备份、音频缓存或导出音频加入仓库。

## 构建、测试和贡献

Windows 便携版的构建及依赖锁定见 [BUILD.md](docs/BUILD.md)。自带项目桥接二进制的源文件、来源和重建条件见 [NATIVE_BUILD.md](docs/NATIVE_BUILD.md)。

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
node --test tests/plugin.test.cjs
.\.venv\Scripts\python.exe controller/app.py --self-test build/selfcheck.json
```

第三条会打开并关闭本程序的测试窗口，不连接负鼠、不安装到真实游戏。部分自有游戏资源集成测试需要显式设置本机环境变量，默认跳过；详情见 [测试说明](docs/TESTING.md)。

提交问题时附软件版本、引擎、复现步骤和去除隐私的日志。不要附配对口令、完整个人配置或商业游戏资源。参见 [CONTRIBUTING.md](CONTRIBUTING.md) 和 [SECURITY.md](SECURITY.md)。

## 许可证和致谢

本项目原有代码及本次公开版改动按 **GPL-3.0-only** 提供，见 [LICENSE](LICENSE)。第三方部分保留各自授权，不因根许可证改为 GPL；完整声明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 和 `LICENSES/`。

**上游协议资料的商业使用声明：**`dglab-bluetooth-protocol` 的中文 README 明确声明，其内容未经授权不得用于商业用途。该声明与 `dglab-kit` 的 GPL-3.0 授权分别处理；本项目采用 GPL 不代表已取得上游协议资料的商业授权。计划收费、商业服务或硬件商业集成前，应向上游确认适用范围并取得所需许可。此提示不修改 GPL 代码的许可条款，详见 [上游授权说明](docs/UPSTREAM_LICENSES.md)。

自带波形源于 [dungeonlab-open/dglab-kit](https://github.com/dungeonlab-open/dglab-kit)，保留原始波形源文件和 GPL-3.0 许可证。协议参考 [负鼠蓝牙协议](https://github.com/dungeonlab-open/dglab-bluetooth-protocol/tree/main/opossum-vibrate-controller) 与 [DG-LAB Socket 接口](https://github.com/dungeonlab-open/dglab-kit)。封装读取参考 pgmm_decrypt，PAK 结构参考 GARbro；相关来源和授权见第三方声明。

本项目使用 ChatGPT/Codex 辅助开发，涉及代码实现、自动化测试及文档编写，图标亦使用 AI 生成。维护者负责需求确定、使用反馈和版本发布。测试范围与已知限制见项目文档，第三方代码及资源保留各自许可证。

本项目为独立社区工具。DG-LAB、Unity、RPG Maker 及各游戏的名称和商标属于其权利人。
