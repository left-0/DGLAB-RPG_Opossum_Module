# Windows 构建

使用 CPython 3.13 x64 完整发行版，包含 Tcl/Tk。此次公开版以独立标准 CPython 3.13.17 构建，不依赖作者的 Python、证书、游戏目录或 `.build-deps`。

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m unittest discover -s tests
node --test tests/plugin.test.cjs
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm DGLAB-RPG.spec
.\.venv\Scripts\python.exe tools/package_public.py
```

`requirements.txt` 固定运行依赖，`requirements-build.txt` 固定打包依赖；WinRT 固定为与本项目验证过的 3.2.1，避免解析到不一致的新 API。Node 仅用于插件测试，无 npm 依赖；生产运行无需 Node。

生成 `dist/DGLAB-RPG/` 及 `dist/DGLAB-RPG-1.0-public-win64.zip`。上传源码时只使用独立公开目录；发布 ZIP 时使用打包脚本生成的包。脚本只从全新 PyInstaller 输出复制，并拒绝个人配置、口令文件、缓存、音频和私有日志。

不要将已启动过的便携版目录直接重新压缩发布。测试启动应在临时副本中进行，因为首次启动会生成口令。`settings.json`、`第三方组件/`、游戏插件备份和导出音频都不是分发文件。

预编译桥接组件放在 `vendor/`，SHA-256 见 `vendor/manifest.json`。这些桥接程序来自本仓库 `plugin/` 源码；Mono.Cecil 保留 MIT 声明。详情见 [NATIVE_BUILD.md](NATIVE_BUILD.md)。重建这些组件需要相应编译器和用户合法持有的引擎引用程序集；仓库不含商业引擎或游戏程序集。

公开版不会自动发布、不包含远程仓库地址、访问令牌、发布账号或自动部署密钥。工作流如需自动发布应由仓库维护者日后另行设置。
