# 小汐运行资源

桌面角色使用透明 WebP 动画，缺失或解码失败时显示错误。

| 文件 | 用途 |
| --- | --- |
| `desktop_pet/native_frames.py` | 透明 WebP 逐帧解码、动作切换与绘制 |
| `desktop_pet/webp_host.py` | 角色窗口与桌面交互 |
| `assets/character/idle-clean.webp` | 循环待机，193 帧，8042 毫秒 |
| `assets/character/actions/nod.webp` | 轻轻点头，80 帧，1818 毫秒 |
| `assets/character/actions/wave.webp` | 挥手打招呼，192 帧，4000 毫秒 |
| `assets/character/actions/think.webp` | 想一想，213 帧，4438 毫秒 |
| `assets/ui/`、`assets/language/` | [图标和头像](assets/ui/README.md)、台词 |
| `plugins/` | 内置插件源码和清单 |

表中时长为完整播放一次的素材时长。桌面角色和小屋中的角色立绘都直接读取 WebP。构建时从内置动作生成小屋预览包 `assets/ui/motion-previews.zip`。新增或替换内置动作时，依次核对以下内容。

1. 对照 WebP 的逐帧延时和总帧数，核对 `desktop_pet/services/motion.py` 中的时长与 `desktop_pet/native_frames.py` 的 `RETURNS`。后者按区间结束帧（不含该帧）和每帧毫秒数控制切换时的收尾节奏。
2. 将所有内置动作的非透明范围合并，核对 `desktop_pet/windowing.py` 的贴边范围。检查尾尖、手掌、发梢和足底。
3. 更新构建清单、运行库自检和预览包，按[测试与发布](docs/TESTING_AND_RELEASE.md)检查循环、动作打断和回到待机的效果。

## 构建与数据

按 [README](README.md) 准备 Python 3.12 和本地依赖。构建脚本会检查 `.runtime-live2d/PySide6/plugins/` 下的 `platforms/qwindows.dll`、`imageformats/qwebp.dll` 和 `imageformats/qsvg.dll`。构建输出为 `dist/XiaoXi/`，分发时保留整个目录。执行 `python tools/release_safety.py dist/XiaoXi --require-output` 检查本地数据和链接。

### 桌面交互视频预留位

在工作台的动作库导入透明 WebP，再到触发规则选择事件。三个事件的初始绑定都为空，未导入时只运行窗口动效。单击经过双击判定后触发，松手和甩动互斥，取消拖动不触发。三者遵守事件回应开关、静默、应用条件和冷却时间。

| 事件 | 建议的表演 | 建议成片时长 |
| --- | --- | --- |
| 单击角色 `pet_tap` | 视线抬起，眨眼浅笑，头稍偏后回正 | 1.2 秒 |
| 拖动松手 `pet_drop` | 膝盖微屈，发梢与袖口滞后落下，站稳 | 0.9 秒 |
| 快速甩动 `pet_flick` | 表情短暂惊讶，双臂微张找回平衡，尾巴跟随收回 | 1.5 秒 |

以上是制作建议，尚未附带新视频。以待机全身图为统一首尾参考，固定机位和脚底高度。窗口已承担水平移动和轻微回弹，画面内避免额外平移或大幅弹跳。左右甩动共用一个事件，动作应适合两个方向。以 416 × 556 像素为基准，尽量将角色全部非透明内容留在 x ∈ [33, 409)、y ∈ [39, 504) 内，避免贴边裁切。建议保留至少 30 fps 的真实动作帧。去背景后检查白边、脚底漂移和首尾闪帧。导入限制为单个文件最多 32 MiB、2～600 帧、0.2～15 秒，每帧至少 11 毫秒。宽高各 64～1536 像素，宽高比 0.5～1.5，宽 × 高 × 帧数不超过 1.6 亿。

发布版默认将用户数据存放于 `%LOCALAPPDATA%/XiaoXi/data`。导入的自定义 WebP 副本位于数据目录的 `motions/`，不参与打包。美术源、原始视频和历史模型单独保管。
