# 两路采样完成后唤醒控制与记录线程

在工程根目录执行 `ss test examples/events`。普通工程运行在内部时钟上，不访问引脚。仿真完成 300 轮后以 `RESULT 0 FAULTS 0` 结束。

```mermaid
flowchart LR
  Raw[raw] -->|位 0| Axis[axis]
  Raw -->|位 1| Feedback[feedback]
  Axis -->|置位 0| Pair[pair]
  Feedback -->|置位 1| Pair
  Pair -->|两位齐备| Command[command]
  Pair -->|置位 2| Audit[audit]
  Command -->|置位 0 和 1| Audit
  Command -->|直接等待并消费| Control[Control_Run]
  Audit -->|watch 等待集| Record[Recorder_Run]
```

C 线程 `Sample_Run` 轮换三种顺序。两路同时发布、先到轴位置再到反馈、先到反馈再到轴位置。分两次发送时，第一路到达只能在 `pair` 留下一位。对 `raw` 或 `pair` 发布无关位不应触发下游。

`Control_Run` 直接消费 `command` 的最高位。桥接到 `audit` 的两条链已经完成，因此 `Recorder_Run` 在等待集上只看到第二个成员，读取 `audit` 时则能同时消费低三位。两线程分别归还一个信号量，C 线程核对两次完成并清空 `pair`。这一步定义应用的一轮。未清除的旧事件不代表下一轮有新样本。

将 `pair` 链路的 `all = true` 改为 `false`，就会在数据不全时提前触发。观察自检结果可区分配置合法和业务逻辑正确。改动只应在示例的独立副本中进行。详见[事件链规则](../../docs/EVENTS.md)。
