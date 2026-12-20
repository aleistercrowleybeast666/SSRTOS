"""Build the current acceptance index from actual, redacted lab records."""
import argparse
from collections import Counter
import json
import sys

from hardware_report import BOARDS, HARDWARE, ROOT
import soak_report
import endurance as followup
sys.path.insert(0, str(ROOT / "tests/host"))
import bench

FOLDER = HARDWARE / "results"
PATH = ROOT / "docs/TEST_REPORT.md"
GUARDS = {"memory": ("内存与栈", 4), "device": ("设备访问", 1),
          "recovery": ("应用恢复", 3), "timing": ("预算超限", 5), "access": ("跨应用通信与故障后进度", 1),
          "lifecycle": ("暂停恢复、故障停机、重启及清理", 1),
          "lifecycle-delta": ("公共代码调整后的生命周期复测", 1)}
LOADS = {"boot": "启动与休眠", "core": "浮点抢占、同步与 IPC", "realtime": "双周期任务",
         "frames": "消息、流与等待集", "blocks": "块池交接", "events": "级联事件与多源聚合",
         "services": "Shell、工作队列、日志、追踪、参数、文件、看门狗恢复",
         "telemetry": "IPv4/UDP 内存回环与 FAT16 内存盘",
         "firmware_check": "SSU1 分块接收与签名校验",
         "control_loop-cycles": "1 kHz 双应用模拟闭环",
         "service_load-cycles": "后台验签时的 250 Hz 控制调度",
         "adc": "片内参考电压", "timer": "内部 PWM 和权限", "dma-live": "DMA 超时后完成",
         "partition-cycles": "时间分区 SSP1", "observer-inspect": "运行快照 SSD1",
         "benchmark-cycles": "内核周期基准 SSC1", "jobs-cycles": "周期任务 SSJ1", "boot-quiet": "收尾休眠检查"}


def require(ok, why):
    if not ok:
        raise ValueError(why)


def read(board, case, preview=False):
    name = f"{board}-{case}.json"
    path = FOLDER / name
    if preview and not path.exists():
        return None
    record = json.loads(path.read_bytes())
    obs = record["observation"]
    expected = "bench_" + case.split("-")[0]
    require(obs["model"] == BOARDS[board][0], "board mismatch " + name)
    if case == "benchmark-cycles":
        require(obs["all_slots_filled"] and obs["benchmark_completed"] and len(obs["metrics"]) == 14,
                "partial benchmark " + name)
    else:
        require(obs["test"] == expected, "fixture mismatch " + name)
    if case in GUARDS:
        require(record["program"]["status"] == obs["status"] == "PROTECTED_DEV_UNVERIFIED"
                and len(obs["events"]) == GUARDS[case][1], "unexpected guard outcome")
    else:
        require(record["program"].get("status", "STANDARD") == "STANDARD", "wrong image mode " + name)
    return obs


def value(case, data):
    if case == "benchmark-cycles":
        return "14 × 32 个样本"
    if case == "observer-inspect":
        view = data["inspection"]
        return f'{len(view["threads"])} 线程，{len(view["faults"])} 条记录'
    if case == "control_loop-cycles":
        return f'{data["frames"]} 轮，{data["count"]} 次完成'
    if case == "service_load-cycles":
        return f'{data["response"]["releases"]} 次释放，{data["deadline_events"]} 次超期'
    if case == "partition-cycles":
        return f'{data["count"]:,} tick，{data["tick_switches"]} 次切换'
    if case == "jobs-cycles":
        return f'{data["count"]} 次完成'
    delta = data["delta"]
    require(0 < delta["rounds"] < 0x80000000 and 0 < delta["ticks"] < 0x80000000, "no progress")
    if case == "adc":
        return f'{delta["conversions"]:,} 次转换'
    if case == "blocks":
        return f'{delta["returned_blocks"]:,} 次归还'
    if case == "events":
        return f'{delta["deliveries"]:,} 次投递'
    if case == "firmware_check":
        return f'接受版本 {data["candidate"]["version"]}，+{delta["rounds"]} 次心跳'
    if case == "telemetry":
        return f'+{delta["packets"]:,} 条，{delta["file_bytes"]:,} B 追加与重读'
    if case == "services":
        return f'{data["services"]["commands"]} 次命令，恢复后 +{delta["rounds"]:,} 轮'
    if case == "access":
        return f'拒绝 {data["snapshots"][0]["acknowledged_denials"]} 项次，停止后 {data["snapshots"][1]["after_stop"]:,} 轮'
    if case in ("lifecycle", "lifecycle-delta"):
        return f'暂停 2 帧，清理 3 次，第 4 代 +{delta["pulse"]:,} 轮'
    if case in GUARDS:
        return f'{len(data["events"])} 条事件，监督 +{delta["rounds"]:,} 轮'
    return f'+{delta["rounds"]:,} 轮'


def table(cases, preview):
    rows = ["| 项目 | " + " | ".join(b[0] for b in BOARDS.values()) + " |", "|---|---|---|---|"]
    for case, label in cases.items():
        entries = [label]
        for board in BOARDS:
            data = read(board, case, preview or (case in ("services", "telemetry", "firmware_check", "service_load-cycles", "control_loop-cycles") and board == "h743zi"))
            if data is None:
                entries.append("未归档")
            else:
                link = f"../tests/hardware/results/{board}-{case}.json"
                entries.append(f"[{value(case, data)}]({link})")
        rows.append("| " + " | ".join(entries) + " |")
    return "\n".join(rows)


def duration(seconds):
    return f"{seconds // 3600} 小时 {(seconds//60)%60} 分 {seconds%60} 秒"


def endurance():
    lines = []
    for board, (model, _) in BOARDS.items():
        captures = soak_report.records(board)
        events = soak_report.gaps(board)
        rows = soak_report.validate(board, captures, events)
        require(rows[-1][2] >= 12*3600, f"{board} missing 12-hour checkpoint")
        text = f"{len(rows)} 组，距烧录 {duration(rows[-1][2])}。"
        if events:
            longest = max(row[4] for row in rows)
            text += f"分成 {len(events)+1} 段，最长一段 {duration(longest)}。存在计数回退，原因未知。"
        else:
            text += f"各相邻采样点均符合进度检查，最后累计 {rows[-1][6]:,} 轮。"
        lines.append(f"- **{model}**　{text}")
    _, repeated = followup.evaluate()
    lines.append(f'- **H743 独立复测**　[重新烧录后的 {len(repeated)} 份观测](ENDURANCE.md)'
                 f'覆盖 {duration(repeated[-1][4])}，最后累计 {repeated[-1][6]:,} 轮。此前的回退仍保留。')
    return "\n".join(lines)


def peripherals():
    screen = read("f407ve", "oled-after-clear")
    flash = read("h743zi", "qspi")
    require(screen["address_7bit"] == "0x3c" and screen["command"] == "0xae", "display command")
    require(flash["capacity_bytes"] == 8388608 and flash["jedec"] == "ef4017"
            and flash["sfdp_signature"] == "0x50444653", "external flash identification")
    can = {"f407ve": "bxcan", "g474rc": "fdcan", "h743zi": "fdcan"}
    lines = ["- F407 的 [I²C2 台架](../tests/hardware/results/f407ve-oled-after-clear.json)只向 PB10/PB11 上地址 0x3C 的 OLED 发送关屏命令。ACK 无法验证屏幕亮度。",
             "- H743 [只读识别外置 Flash](../tests/hardware/results/h743zi-qspi.json)，JEDEC ID 为 EF4017，SFDP 声明 8 MiB，未修改数据。"]
    for b, case in can.items():
        item = read(b, case)
        lines.append(f'- [{BOARDS[b][0]} {case}](../tests/hardware/results/{b}-{case}.json) '
                     f'内部回环完成 {item["delta"]["frames"]:,} 帧。未验证外部总线。')
    for b in ("f407ve", "h743zi"):
        item = read(b, "uart")
        count = item["serial_witness"]["expected_frames_received"]
        lines.append(f'- [{BOARDS[b][0]} USART1](../tests/hardware/results/{b}-uart.json) '
                     f'发送计数增加 {item["delta"]["bytes_submitted"]:,} 字节，主机收到 {count} 帧符合预期的数据。'
                     + ("物理串口链路未证实。" if not item["serial_witness"]["serial_verified"] else "已见到预期串口帧。"))
    return "\n".join(lines)


def report(preview=False):
    bench.check_archive()
    records = [json.loads(p.read_bytes()) for p in FOLDER.glob("*.json")]
    unique = {r["program"]["elf"] for r in records}
    counts = Counter(r["program"]["model"] for r in records)
    require(set(counts) == {v[0] for v in BOARDS.values()}, "unexpected board set")
    end = max(r["observation"]["observed_utc"] for r in records)
    return f"""# SSRTOS V0.1 测试报告

截至 {end}，三块实板归档 {len(records)} 份观测记录，对应 {len(unique)} 个不同的固件 ELF。一个固件可有多次观测。各行链接到原始结果，保留芯片型号、烧录镜像摘要、时钟和观测方式，移除了探针序号。新增代码在独立复核或重新上板前不继承旧镜像的结论。

## 实板与验收口径

使用 DAPLink / CMSIS-DAP，经 SWD 检查内核、芯片系列与容量，型号和封装由板主确认。加载后校验 Flash，在采集时重新比对 ELF 段。每项只要求本用例的预期结果。进度类单元格列出两次有效快照之间的增量，观测间隔各异，不能直接作为吞吐量比较。各用例独立计时。调试器在 H743 读取块池、事件和内存用例时曾出现暂停超时，成功记录来自复查。H743 内存用例的旧读取器在不停核时未输出暂停标志。详见[采样限制](PROTECTED.md)。

{table(LOADS, preview)}

[1 kHz 闭环测量](CONTROL_LOOP.md)比较端口写入引起的再次分派。[双线程实时响应](LATENCY.md)记录普通节拍间隔、睡眠到期唤醒和通知恢复的跨线程耗时。内核区间的原始周期和按标称频率换算的最大值见 [DWT 基准](PERFORMANCE_HARDWARE.md)。周期任务的指令路径、额外开销与实测值见[路径检查](JOB_PATHS.md)、[采样范围](JOB_TRACE.md)和[任务测量](JOB_MEASUREMENTS.md)。样本最大值不能证明 WCET。ADC 未连接标准源，TIM 只验证内部比较，DMA 使用内部测试模式。

## 隔离与恢复

{table({k:v[0] for k,v in GUARDS.items()}, preview)}

表中均为 `PROTECTED_DEV_UNVERIFIED` 开发镜像。观察应用在预期异常后是否继续推进。内存用例包含栈、越界、其他应用和内核访问。设备用例检查定时器隔离。恢复用例检查重启代数，时间用例检查预算事件。通信测试的拒绝次数仅统计故障前确认的四轮。停止后逐轮核对另一应用的独立队列及状态值。异常数量不是测试失败数。普通 MPU 无法保证 DMA 或物理外设隔离，合法但错误的输出仍需业务检查。正式 Protected 和功能安全认证均未完成。

## 长时间观察

{endurance() if not preview else "离线预览，最终时长见持续运行报告。"}

[逐次观测和不连续记录](SOAK.md)单独检查时间、计数和镜像一致性。离散取样无法排除两次取样之间未被记录的瞬态。

## 板载和外部接口

{peripherals()}

G474 与 ESP32-S3 间的串口不属于这组测试。未更改 ESP32-S3 程序。没有在 F103 上烧录。QEMU 的 CPU 代理不覆盖实际板上引脚、电气条件或时序。

## 其他证据与复现

- [处理器执行记录](SCHEDULER_TRACES.md)和[架构时序假设](ARCHITECTURE_TARGETS.md)分别记录仿真、代理型号与条件证明。
- [配置与验证边界](VERIFICATION.md)、[实时性契约](REALTIME_TARGETS.md)、[就绪队列](READY_QUEUE.md)和[IPC 检查](IPC_VERIFICATION.md)列出模型范围和可信假设。
- [固件体积](../tests/performance/results/size.md)、[IPC 组合](IPC_SIZE.md)和[示例构建清单](../tests/performance/results/examples.json)分别报告链接结果，不作为硬件正确性的证明。
- [阶段状态](STATUS.md)列出各版本的构建、主机和仿真回归进度。最新限制见[已知问题](KNOWN_ISSUES.md)。

```powershell
. .\\scripts\\env.ps1
python tests/host/bench.py
python tests/performance/soak_report.py --check
python tests/performance/endurance.py --check
python tests/performance/hardware_report.py --check
python tests/performance/job_report.py --check --records
python tests/performance/jobs_hardware.py --check
python tests/performance/control_loop_report.py --check
python tests/performance/board_report.py --check
```

以上是离线复核，不需要连接实板。新一轮烧录和采样步骤见[台架说明](../tests/hardware/README.md)。
"""


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--preview", action="store_true")
    args = cli.parse_args()
    current = report(args.preview)
    if args.check:
        require(PATH.read_text(encoding="utf-8") == current, "acceptance report needs regeneration")
    elif args.preview:
        print(current)
    else:
        PATH.write_text(current, encoding="utf-8", newline="\n")
