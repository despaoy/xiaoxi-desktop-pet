# 小汐桌宠

小汐是 Windows 桌面伙伴，提供 AI 待机动画、应用使用统计、计时提醒、待办与快捷操作。

## 下载与使用

在 [GitHub Releases](https://github.com/despaoy/xiaoxi-desktop-pet/releases) 选择版本，下载对应的 Windows x64 ZIP。解压整个压缩包，保留 XiaoXi.exe 旁边的 _internal 文件夹。双击 XiaoXi.exe 可显示角色，单击角色打开小屋。直接运行发布包无需安装 Python。便携版升级可解压新版到新文件夹，在退出旧版后运行新版。

每个软件版本对应一个 v主版本.次版本.修订号 标签。Release 附件提供 Windows 成品和 SHA256SUMS.txt。GitHub 自动生成的 Source code 压缩包只包含源码。resources-v26 是历史美术资源标签。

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

默认 AI 待机素材位于 review/live2d/idle-clean.webp，已随源码提供。构建产物位于 dist/XiaoXi。通过仓库安装的桌面版本可检查 main 并执行快进更新。开发分支或含本地改动的工作区请先处理版本差异。

## 本地数据

使用记录、提醒和偏好保存在 %LOCALAPPDATA%\XiaoXi\data。退出应用后单独备份该文件夹。生成视频的原片、编辑母稿、历史模型和本地归档独立于软件发布；下载 Release 或重新克隆不会恢复这些文件。
