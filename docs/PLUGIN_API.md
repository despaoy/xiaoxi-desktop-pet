# 插件 API v1

每个插件是 `plugins/<id>/` 文件夹，包含 `plugin.json` 和 `plugin.py`。
核心应用提供窗口、通知、存储、全局快捷键和插件生命周期。功能插件可以独立修改。

```json
{
  "id": "example",
  "name": "示例功能",
  "version": "1.0.0",
  "api_version": 1,
  "entry": "plugin.py",
  "description": "功能说明",
  "permissions": ["本地设置"]
}
```

```python

class Plugin:
    def __init__(self, ctx):
        self.ctx = ctx
        ctx.add_action('示例菜单', lambda: ctx.notify('你好', '插件已运行'))

    def command(self, text):
        if text == '测试插件':
            self.ctx.set('count', self.ctx.get('count', 0) + 1)
            return '已完成测试'
        return None

    def tick(self, now):
        pass

    def shutdown(self):
        pass
```

## 稳定接口

- `ctx.get(key, default)` / `ctx.set(key, value)`：按插件 ID 隔离的 JSON 设置，SQLite 持久化。
- `ctx.add_action(label, callback, action_id='插件ID.操作ID', category='productivity', enabled=lambda: True)`：注册共享操作。label 可以是返回当前名称的函数；按钮、右键、收藏和常用快捷键共享同一操作。category 为 companion / productivity / shortcuts / usage / settings；省略时使用内置插件分类，其他插件归入设置。稳定 ID 用于保存收藏，不能随版本随意改变。旧版两参数调用仍可使用。
- `ctx.emit(event)`：触发角色事件，例如 click、success、reminder；动作与语言插件停用时不产生效果。
- `ctx.notify(title, body, actions=None)`：气泡和持久通知记录；actions 是 `(按钮名, 无参数回调)` 列表。

## 生命周期
- `tick(now)`：每秒回调，now 为本机 datetime。请保持快速，不做阻塞网络请求。
- `command(text)`：返回字符串表示已处理；返回 None 让下一个插件处理。
- `shutdown()`：退出时收尾。

`ctx.app` 属于内部接口，内置插件用它访问统计和窗口；外部插件应优先使用稳定接口。
插件按目录名排序加载，命令由第一个匹配者处理。API 版本不匹配时不加载。
加载错误不会阻止其他插件启动；tick 遇到 SQLite 忙或锁定时等待 5 秒再试，其他异常会停止该插件后续回调并记录日志。
启用/停用和新代码在重启时生效，暂不支持模块热卸载。

## AI 插件接入建议

网络调用放入工作线程，设置超时，把结果写入 `queue.Queue`。在主线程的 `tick(now)` 中用 `get_nowait()` 限量取出结果，处理 `queue.Empty`，再调用 `ctx` 更新设置或发送通知。工作线程不要直接操作 Qt 窗口或主线程数据库连接。退出时在 `shutdown()` 停止提交任务并通知线程结束。
将模型输出约束为有限动作（新增提醒、添加入口、更新设置），验证参数后调用功能层。
不要把模型返回的字符串直接当系统命令执行。密钥使用系统凭据存储，不放入插件清单或日志。
未来要兼容多个 agent，可新增独立适配插件，不改变基础计时和提醒服务。

## 注册日志解析器

优先尝试[内置格式或命名正则](TRAINING_MONITOR.md)。需要拆分专用记录时，可由受信任的 Python 插件在初始化时注册解析器。下面的插件将一行 `tr|12000|0.18524` 映射为步数和训练损失。使用页面顶部的清单，将 `id` 改成 `pipe_demo`，将下面的代码保存为 `plugins/pipe_demo/plugin.py`。

```python
import math
from desktop_pet.services.log_parser import register_parser, unregister_parser


def parse_line(line):
    fields = line.split('|')
    if len(fields) != 3 or fields[0] != 'tr':
        return None
    try:
        step = int(fields[1])
        loss = float(fields[2])
    except ValueError:
        return None
    if step < 0 or not math.isfinite(loss):
        return None
    return dict(phase='train', global_step=step, train_loss=loss)


class Plugin:
    def __init__(self, ctx):
        register_parser('pipe_demo.train', parse_line)

    def shutdown(self):
        unregister_parser('pipe_demo.train')
```

重启小汐，添加包含示例行的 `.log` 文件，在「实验设置 → 日志与提醒 → 日志格式」选择「扩展 · pipe_demo.train」。保存后查看 Step 12000 的 `train_loss`。扩展仍使用现有的本地或 SSH 文件采样和文件类型限制。

- 名称以小写英文字母开头，允许小写字母、数字、点、短横线及下划线，最长 48 个字符。避免内置名称和重复注册。
- 回调接收一行文本，返回字段映射或 `None`。尽量返回明确的 `epoch`、`global_step`、`run_id` 和 `phase`。数字比较使用可解析的有限值。用不同字段名区分训练和验证指标。
- 回调运行在采样工作线程中。同一行可能被多次解析，多项任务可能并发调用。让解析保持无状态，勿访问 Qt、主线程 SQLite 或网络，也不要把日志行写到调试输出。
- 插件能接触脱敏前的日志文本，只安装可信代码。删除解析器前，先将相关任务的格式改回内置格式或停止监视。
