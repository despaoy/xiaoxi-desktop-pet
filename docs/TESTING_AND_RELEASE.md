# 测试基线与干净发布

## 日常验证

按 README 安装依赖后，在仓库根目录打开开发用 PowerShell，执行以下命令。后续 Python 命令使用同一个解释器和会话。

```powershell
$env:PYTHONPATH = "$PWD;$PWD/.runtime-live2d;$PWD/.runtime"
.\.venv\Scripts\python.exe tools/test_headless.py
```

Qt 使用离屏渲染，必须创建原生 Tk 窗口的测试会明确标记为跳过。此入口不会验证真实桌面的窗口焦点、任务栏、菜单定位或 DPI。

## 1. 交互式验证（会弹出多个测试窗口）

仅在独立测试桌面或明确安排的测试时段运行下面的完整套件。

在上面的 PowerShell 会话中运行以下命令。

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node --test tests/js/webp-player.test.js
```

测试覆盖存储、插件、计时、导航、对话、动作调度、WebP 播放和发布保护。发布前仍需在 Windows 桌面验证菜单、焦点、DPI 和窗口交互。

## 2. 发布数据边界

开发者的 `data/` 包含个人数据库、日志和设置，绝不能作为运行资源复制。`build-desktop.ps1` 现在：

1. 在 PyInstaller 覆盖旧输出之前检查暂存目录 `build/package/XiaoXi`。若检测到数据目录、SQLite 文件及旁文件、运行日志或符号链接，则停止构建。
2. 不再复制仓库根目录的 `data/`。运行资源仍由 `XiaoXi.spec` 明确列出。
3. 构建后再次检查暂存包，执行运行库自检，通过后才替换 `dist/XiaoXi`。
4. 首次运行由现有 `Store` 自动创建空数据库；不需要随包预置数据库。

保护脚本只读，不会帮你删除个人数据。若旧 `dist/XiaoXi` 已被用来运行桌宠，先退出应用，将整个旧输出目录移到安全备份位置，再构建；不要直接清空其中的 `data/`。

分发前可再次运行：

```sh
python tools/release_safety.py dist/XiaoXi --require-output
```

这是对已知本地数据路径、数据库痕迹和链接的防误打包检查，不是任意隐私内容扫描器。不要把私人文件改名放进资源或插件目录。冻结版默认将数据写到 `%LOCALAPPDATA%/XiaoXi/data`。独立测试请通过 `--data-dir` 指定发布目录之外的临时路径。

本检查未证明 Windows 安装包能运行，也未验证真实美术资源或第三方依赖的完整性。发布时分别记录单元测试、资源检查、实际打包和 Windows 人工验收结果。
