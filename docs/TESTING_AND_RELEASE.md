# 测试基线与干净发布

## 日常验证

按 README 安装依赖后，在仓库根目录打开开发用 PowerShell，执行以下命令。后续 Python 命令使用同一个解释器和会话。

```powershell
$env:PYTHONPATH = "$PWD;$PWD/.runtime-live2d;$PWD/.runtime"
.\.venv\Scripts\python.exe tools/test_headless.py
```

离屏套件不验证真实桌面的焦点、任务栏、菜单定位或 DPI。检查测试输出中跳过的项目。替换动作后可单独运行 `.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_native_frames.py -v`，核对透明通道、画布、总时长和收尾帧边界。

## 1. Windows 桌面验收

关闭其他小汐实例，避免单实例唤起已有窗口。仅在交互式桌面运行下列命令，测试可能弹出多个窗口。最后一条命令需要已构建的发布包，使用独立的临时数据目录。

```powershell
$env:QT_QPA_PLATFORM = 'windows'
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
$testData = Join-Path $env:TEMP ("XiaoXi-test-" + [guid]::NewGuid())
.\dist\XiaoXi\XiaoXi.exe --data-dir $testData
```

1. 冷启动后只显示角色。观察至少两次完整待机循环，在浅色和深色背景检查发梢、尾尖、脚下的透明边缘。依次播放点头、招手、思考，再连续打断播放，确认最后一个请求生效并回到待机。
2. 检查单击、双击、中键、右键开关、键盘导航、拖动、甩动、贴边缩放和透明区穿透。在不同 DPI 的显示器间拖动，检查菜单和气泡位置。
3. 验证托盘隐藏与召回、全屏避让、小屋打开和关闭、提醒与免打扰。隐藏角色不应打开小屋。检查计时在隐藏、睡眠唤醒和重启后的一致性。退出后检查进程是否清理。
4. 在相同设备、缩放、角色大小和功能开关下比较旧版和新版。分别记录首次打开小屋前的待机、连续动作、隐藏、小屋可见与小屋关闭后的占用。每种状态预热后连续采样，记录采样时长、进程数、CPU 均值、专用工作集均值和峰值，按整个进程树汇总。分别列出各状态，保留实测值与异常日志。

## 2. 发布数据边界

开发者的 `data/` 包含个人数据库、日志和设置，绝不能作为运行资源复制。`build-desktop.ps1` 现在：

1. 在 PyInstaller 覆盖旧输出之前检查暂存目录 `build/package/XiaoXi`。若检测到数据目录、SQLite 文件及旁文件、运行日志或符号链接，则停止构建。
2. 不再复制仓库根目录的 `data/`。运行资源仍由 `XiaoXi.spec` 明确列出。
3. 构建后再次检查暂存包，执行运行库自检，通过后才替换 `dist/XiaoXi`。
4. 首次运行由现有 `Store` 自动创建空数据库；不需要随包预置数据库。

保护脚本只读，不会帮你删除个人数据。若旧 `dist/XiaoXi` 已被用来运行桌宠，先退出应用，将整个旧输出目录移到安全备份位置，再构建；不要直接清空其中的 `data/`。

分发前可再次运行：

```powershell
.\.venv\Scripts\python.exe tools/release_safety.py dist/XiaoXi --require-output
```

这是对已知本地数据路径、数据库痕迹和链接的防误打包检查，不是任意隐私内容扫描器。不要把私人文件改名放进资源或插件目录。冻结版默认将数据写到 `%LOCALAPPDATA%/XiaoXi/data`。独立测试请通过 `--data-dir` 指定发布目录之外的临时路径。

本检查未证明 Windows 安装包能运行，也未验证真实美术资源或第三方依赖的完整性。发布时分别记录单元测试、资源检查、实际打包和 Windows 人工验收结果。
