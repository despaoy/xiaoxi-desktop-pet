# 小汐桌宠

小汐是 Windows 桌面伙伴，提供透明待机、点头、招手、思考、应用使用统计、计时提醒、待办与快捷操作。

## 下载与使用

在 [GitHub Releases](https://github.com/despaoy/xiaoxi-desktop-pet/releases) 选择版本，下载对应的 Windows x64 ZIP。解压整个压缩包，保留 XiaoXi.exe 旁边的 _internal 文件夹。双击 XiaoXi.exe 可显示角色，单击角色打开小屋。小屋或角色加载失败时会显示错误，详细原因可在数据目录的 app.log 查看。直接运行发布包无需安装 Python。便携版升级可解压新版到新文件夹，在退出旧版后运行新版。

每个软件版本对应一个 v主版本.次版本.修订号 标签。Release 附件提供 Windows 成品和 SHA256SUMS.txt。GitHub 自动生成的 Source code 压缩包只包含源码。resources-v26 是历史美术资源标签。

## 角色操作

单击打开小屋，右键展开菜单。设置页的「拖动方式」默认是直接拖动，可改为按住 Shift 拖动或固定位置。固定位置时仍能单击、双击和使用右键菜单。

应用限时按天提醒，同一上限当天只提示一次。修改上限后会重新判断，设为 0 可关闭。暂停统计期间不检查前台应用和限时。

小屋支持「明天 9 点提醒我开会」和「今天 14:30 提醒我喝水」等指令。明确指定今天且时间已过时会提示修改。休眠期间错过的重复提醒仅补发一次，原有周期保持不变。

## 重新克隆与构建

克隆指定版本可使用 git clone --branch v0.2.0 https://github.com/despaoy/xiaoxi-desktop-pet.git。跟随开发版本可直接克隆 main。

在仓库根目录打开 PowerShell，使用安装了 Tk 的 Windows x64 Python 3.12，执行：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --target .build-tools PyInstaller==6.22.3
.\.venv\Scripts\python.exe -m pip install --target .runtime Pillow pystray
.\.venv\Scripts\python.exe -m pip install --target .runtime-live2d PySide6==6.12.0
.\build-desktop.ps1
.\install-desktop.ps1
```

通过右键菜单或小屋的「动作与互动」播放点头、招手和思考。播放结束后自动回到待机。素材清单见 [RESOURCES.md](RESOURCES.md)，验证步骤见 [测试与发布](docs/TESTING_AND_RELEASE.md)。构建产物位于 dist/XiaoXi。通过仓库安装的桌面版本可检查 main 并执行快进更新。开发分支或含本地改动的工作区请先处理版本差异。

## 陪伴动作

在小屋的设置中分别控制自主动作和事件回应。自主动作提供偶尔、适中、活泼三档。默认间隔 100–180 秒，动作结束后重新计时。点头与思考按权重抽取，近期动作降低重复概率。连续 45 秒无键鼠输入时不再发起随机动作。保持桌面解锁且五分钟没有输入后，恢复操作时可以触发一次招手。只读取系统的空闲秒数。

勾选完成待办、专注计时结束时，小汐会点头。休息结束时招手，提醒或用时提示出现时做思考动作。短时间内只回应一次，避免连续打扰。手动点播优先，专注、免打扰、编辑输入、隐藏角色及锁屏时暂停自动回应，恢复时不会补播积压动作。动作开关与台词开关独立。

## 本地数据

使用记录、提醒和偏好保存在 %LOCALAPPDATA%\XiaoXi\data。退出应用后单独备份该文件夹。生成视频的原片、编辑母稿、历史模型和本地归档独立于软件发布；下载 Release 或重新克隆不会恢复这些文件。
