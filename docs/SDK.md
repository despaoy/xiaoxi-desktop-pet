# 在 Python 项目中上报小汐任务

把 [xiaoxi.py](../sdk/xiaoxi.py) 复制到训练脚本旁即可，无需安装 PyTorch、Qt 或其他依赖。也可以在此仓库根目录执行 `python -m pip install ./sdk`。运行时支持 Python 3.8 及以上版本。

## 一份训练代码，两种接入方式

```python
from xiaoxi import Tracker

with Tracker("点云分类 A", total=200, metric="val_acc", direction="max",
             unit="%", scale=100, target=86, task_id="point-a") as task:
    for epoch in range(1, 201):
        loss = train_one_epoch()
        task.log(epoch=epoch, phase="train", train_loss=loss)
        if epoch % 5 == 0:
            acc = validate()
            task.log(epoch=epoch, phase="val", val_acc=acc)
```

将示例的训练、验证函数换成已有函数。只有实际保存了模型，才在该次 `log` 中加 `checkpoint=保存路径`。小汐读取路径字段，不读取权重内容。上例中 0.851 显示为 85.1%，目标显示为 86%。自定义指标请明确写 `direction="min"` 或 `"max"`。

- **文件模式**。默认向当前工作目录的 `xiaoxi-<task_id>.jsonl` 追加记录。用 `task.path` 查看文件位置，传入 `path="logs/run.jsonl"` 可指定文件并强制使用文件模式。在小汐添加本地日志或通过 SSH 监视远端文件，指标、目标和单位在实验设置中配置。文件内带实际轮次和总数。断网或远程服务器训练推荐此方式。
- **本机 HTTP 模式**。在小汐开启本地接入并复制接入密钥，在运行训练的进程中设置环境变量 `XIAOXI_TOKEN`，不要指定 `path`。也可以显式传入 `token`。首次收到事件时桌面自动创建监控并填入指标配置。密钥无需写入源码。服务只接受本机回环访问，远端机器的 127.0.0.1 指向远端自身。不要把服务开放到公网。

先试跑 [tracker.py](../examples/training/tracker.py) 可以生成两份独立示例日志，不会发网络请求。

## 数据处理、下载、批量推理

```python
from xiaoxi import Tracker

with Tracker("预处理", kind="data", total=len(files)) as task:
    for i, file in enumerate(files, 1):
        convert(file)
        task.log(step=i)
```

- 省略坐标会自动按调用次数递增 Step。抽样记录时请显式给出实际 `step` 或 `epoch`。两个坐标同时存在时，`total` 表示总 Epoch 数。训练和验证可以在同一坐标分别上报。字段名区分大小写，推荐 `train_loss` 和 `val_loss` 等独立名称。
- 同名任务默认使用同一 ID，多个同时运行的任务请指定不同的 `task_id`（1–64 位英文字母、数字、下划线或短横线）。每次实例化都会生成新的 `run_id`，续训可显式传入原值。避免多个进程交错写同一任务，分布式训练只在主进程上报。
- `with` 正常退出会发送完成事件，异常退出会发送异常类型并继续抛出原异常。不使用上下文管理器时，在任务结束时调用 `task.finish()` 或 `task.fail("原因")`。不要写入密钥、隐私数据或完整异常堆栈。

## 性能和故障处理

建议在既有日志节点上报，可每隔数秒一次，避免每批传输。优先使用 CPU 数字，GPU 张量取标量可能引发同步。支持单元素 `.item()`、路径和简单标量，自动略过 `None`，非有限浮点数记录为字符串以供异常识别。

文件模式每次追加一行，不启动线程，日志大小由调用方管理。HTTP 模式按需启动后台线程，空闲 10 秒后退出。每项最多排队 16 条，满时丢弃最旧的待发事件。每次请求最多 32 KiB，最多 100 个字段（含自动添加的字段），字符串值最多 2048 字符。建议把高频原始数据保存在原有实验日志中。

`log()` 返回 True 表示写入文件或进入发送队列。HTTP 模式下 `finish()` 和 `fail()` 最多等待 1.5 秒，返回最终事件是否确认，之前的发送失败请检查累计 `task.dropped` 和最近一次 `task.last_error`。失败时不会切换输出位置或无限重试。常见 HTTP 错误有 401（密钥错误）、400（字段或配置不符合要求）、409（该任务已停止监视）、429（任务数或上报频率超限）。

## 非 Python 客户端

`POST http://127.0.0.1:18769/v1/events`，设置 `Content-Type: application/json` 与 `Authorization: Bearer <接入密钥>`。每次发送一条事件及初始化配置，首次请求请包含完整配置。

```json
{
  "task_id": "point-a",
  "name": "点云分类 A",
  "kind": "training",
  "config": {"total": 200, "metric": "val_acc", "direction": "max", "target": 86, "scale": 100, "unit": "%"},
  "event": {"run_id": "a-01", "epoch": 120, "total_epochs": 200, "step": 12000, "phase": "val", "val_acc": 0.851}
}
```

返回 204 表示已接受并写入缓存。任务结束时在最后一条事件中附带相同坐标和 `"status":"done"` 或 `"status":"failed"`。另见[训练监控说明](TRAINING_MONITOR.md)。

## 在本机启动一次任务

在小汐的「工作台 → 科研监控 → 更多设置」开启接收并复制令牌。在训练脚本所在的 PowerShell 执行以下命令，把 train.py 替换成目标脚本。请确保剪贴板中只有刚复制的令牌，避免令牌以明文进入命令历史。关闭接收或重启小汐后需要重新复制。

```powershell
$env:XIAOXI_TOKEN = (Get-Clipboard -Raw).Trim()
try { python train.py } finally { Remove-Item Env:XIAOXI_TOKEN }
```

令牌只用于当前接收会话。接收器每秒最多持续处理约 40 次事件，短时突发最多 80 次，多个任务共享。缓存位于小汐数据目录 task-cache 下，按任务轮转，不替代训练存档。
