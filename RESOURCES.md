# 小汐运行资源

桌面角色使用透明 WebP 动画，缺失或解码失败时显示错误。

| 文件 | 用途 |
| --- | --- |
| `assets/character/idle.html` | 桌面播放器、鼠标交互和动作切换 |
| `assets/character/idle-clean.webp` | 循环待机 |
| `assets/character/actions/nod.webp` | 轻轻点头 |
| `assets/character/actions/wave.webp` | 挥手打招呼 |
| `assets/character/actions/think.webp` | 想一想 |
| `assets/ui/`、`assets/language/` | 图标、界面素材和文字 |
| `plugins/` | 内置插件源码和清单 |

Qt 从自身资源提供 qwebchannel.js。桌面播放器与小屋共用同一批角色文件。增加动作时，同步检查互动插件、两个播放器的动作名称与时长、构建清单和运行库自检。运行 `node --test tests/js/webp-player.test.js` 校验切换逻辑与动画实际时长。

## 构建与数据

按 [README](README.md) 准备 Python 3.12 和本地依赖。构建输出为 `dist/XiaoXi/`，分发时保留整个目录。执行 `python tools/release_safety.py dist/XiaoXi --require-output` 检查本地数据和链接。

用户数据存放于 `%LOCALAPPDATA%/XiaoXi/data`。美术源、原始视频和历史模型单独保管。桌面版使用透明 WebP。
