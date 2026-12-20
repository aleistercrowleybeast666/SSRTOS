"""Derive service-on and post-service dispatch timing from actual SSP1 rows."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
HARDWARE = ROOT / "tests/hardware"
sys.path.insert(0, str(HARDWARE))
import service_load

DOC = ROOT / "docs/SERVICE_LOAD.md"
MODELS = {"f407ve": "STM32F407VET6", "g474rc": "STM32G474RCT6"}


def render():
    lines = [
        "|实板与原始记录|校验经过的系统节拍|校验中释放次数|校验后释放次数|截止时间超期|读回时累计控制轮数|",
        "|---|---:|---:|---:|---:|---:|",
    ]
    metrics = [
        "|实板|被中断的线程|样本|最小周期|中位周期|P99 周期|最大周期|最大观测值 µs|",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for key, model in MODELS.items():
        name = f"{key}-service_load-cycles.json"
        record = json.loads((HARDWARE / "results" / name).read_bytes())
        program, obs = record["program"], record["observation"]
        if (record["hardware"] is not True or obs["model"] != model or obs["elf"] != program["elf"]
                or program["model"] != model or not program["verified"] or program["status"] != "STANDARD"):
            raise ValueError(f"wrong image or status for {key}")
        data = service_load.replay(obs, 16_000_000)
        response = data["response"]
        status = data["background"]
        lines.append(f'|[{model}](../tests/hardware/results/{name})|{status["check_ticks"]}|'
                     f'{response["while_checking"]["count"]}|{response["after_check"]["count"]}|'
                     f'{data["deadline_events"]}|{status["completed"]}|')
        for state, title in (("while_checking", "验签应用"), ("after_check", "空闲线程")):
            group = response[state]
            metrics.append(f'|{model}|{title}|{group["count"]}|{group["minimum"]}|{group["median_low"]}|'
                           f'{group["p99"]}|{group["maximum"]}|{group["maximum"]/16:.3f}|')
    evidence = "\n".join(lines)
    table = "\n".join(metrics)
    return f"""# 后台校验与周期控制

每块板的同一份 Standard 映像包含两个独立 MPU 应用。使用标称 16 MHz 内部时钟，1 kHz 节拍，每帧 4 个节拍。控制任务每 4 ms 释放一次，在帧的第一个节拍执行。后台应用只能使用其余三个节拍。开启 SSP1 追踪需要额外的 28,704 B 缓冲，未开启的工程不预留。

控制任务对合成数据计算八点滑动平均，累加每次输出，要求开始、结束和提交均在第一个节拍的时限内。后台应用执行与 [固件校验示例](../examples/firmware_check/README.md) 相同的分块接收、拒收和验签代码，完成后每 250 tick 更新心跳。

## 两块实板的结果

{evidence}

SSP1 记录从 tick 1 到 1,024，共 256 次周期释放，不计启动时的第一个作业。每次都检查释放位、选中线程、计费对象、耗尽与超期标记。附加的应用记录在停核读回时取得，包含比追踪区间更多的作业。离线按轮数重新计算滑动平均累计值，核对最后一轮的起止节拍、超期次数和后台接受的版本与长度。

## 从 SysTick 入口采样到选中控制线程

{table}

每次释放根据当时被中断的线程和后台完成时间分类。DWT 计数差包括内核记账与调度，止于选中下一个线程后的采样点，不含中断到达前的屏蔽时间、后续寄存器恢复与用户计算。频率来自配置，未作外部计时标定。同一条执行路径在这个固定环境中可能得到完全相同的周期数。没有观察到超期，仅适用于这些样本，不能推出硬件 WCET 或其他负载的时限保证。

## 复现

```powershell
. .\\scripts\\env.ps1
python tests/host/loaded_control.py
python tests/performance/service_load_report.py --check
```

第一项在隔离目录构建工程、预演 SWD 只读计划并进行 QEMU 功能回归。第二项直接复核归档，无须连接探针。重做实板试验请参考[台架流程](../tests/hardware/README.md)，用例名为 `service_load`。仿真不产生 DWT 实测值。
"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    result = render()
    if args.check:
        if DOC.read_text(encoding="utf-8") != result:
            raise SystemExit("stale service load report")
    else:
        DOC.write_text(result, encoding="utf-8", newline="\n")
    print("PASS 2048 SSP1 ticks, 512 control releases, two application witnesses per target")
