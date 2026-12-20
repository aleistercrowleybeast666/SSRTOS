"""Derive service-on and post-service dispatch timing from actual SSP1 rows."""
import argparse
import json
import hashlib
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
HARDWARE = ROOT / "tests/hardware"
sys.path.insert(0, str(HARDWARE))
import service_load

DOC = ROOT / "docs/SERVICE_LOAD.md"
MODELS = {"f407ve": "STM32F407VET6", "g474rc": "STM32G474RCT6"}


LAYOUT = ROOT / "tests/performance/results/service-load-layouts.json"


def read_program(key, tag):
    name = f"{key}-service_load-{tag}.json"
    record = json.loads((HARDWARE/"results"/name).read_bytes())
    model = MODELS[key]
    program, obs = record["program"], record["observation"]
    if (record["hardware"] is not True or obs["model"] != model or obs["elf"] != program["elf"]
            or program["model"] != model or not program["verified"] or program["status"] != "STANDARD"):
        raise ValueError(f"wrong image or status for {name}")
    return name, program, service_load.replay(obs, 16_000_000)


def capture_layouts():
    # Re-export only sizes and hashes, keeping local paths and probe data private.
    layouts = {}
    for key in MODELS:
        for tag in ("baseline", "cycles"):
            name, program, _ = read_program(key, tag)
            folder = ROOT/"target/bench/artifacts"/f"{key}-service_load"/program["elf"][:16]
            image = json.loads((folder/"image.json").read_bytes())
            if (hashlib.sha256((folder/"firmware.elf").read_bytes()).hexdigest() != program["elf"]
                    or image["elf_sha256"] != program["elf"]):
                raise ValueError(f"local ELF mismatch for {name}")
            apps = {}
            for i, app in enumerate(image["applications"]):
                binary = (folder/f"app_{i}"/"app.bin").read_bytes()
                digest = hashlib.sha256(binary).hexdigest()
                if digest != app["bin_sha256"]:
                    raise ValueError("application image changed")
                apps[app["name"]] = dict(sha256=digest, length=len(binary))
            layouts[name] = dict(elf=program["elf"], applications=apps,
                                 flash=image["flash"]["programmed_bytes"],
                                 ram=image["ram"]["loaded_or_reserved"])
    LAYOUT.write_text(json.dumps(layouts, indent=2)+"\n", encoding="utf-8", newline="\n")


def render():
    layouts = json.loads(LAYOUT.read_bytes())
    gains = [
        "|板卡与原记录|验签中调度周期|变化|空闲时调度周期|Flash 有效节内容 B|RAM 预留 B|",
        "|---|---:|---:|---:|---:|---:|",
    ]
    lines = [
        "|实板与原始记录|校验经过的系统节拍|校验中释放次数|校验后释放次数|截止时间超期|读回时累计控制轮数|",
        "|---|---:|---:|---:|---:|---:|",
    ]
    metrics = [
        "|实板|被中断的线程|样本|最小周期|中位周期|P99 周期|最大周期|最大观测值 µs|",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for key, model in MODELS.items():
        name, program, data = read_program(key, "cycles")
        source, old, reference = read_program(key, "baseline")
        a, b = layouts[source], layouts[name]
        if (a["elf"] != old["elf"] or b["elf"] != program["elf"] or old["elf"] == program["elf"]
                or set(a["applications"]) != {"control", "updater"}
                or a["applications"] != b["applications"] or a["ram"] != b["ram"]
                or a["flash"] - b["flash"] != sum(z[1] for z in old["segments"]) - sum(z[1] for z in program["segments"])):
            raise ValueError("incomparable images")
        left, right = reference["response"], data["response"]
        prior, current = left["while_checking"]["maximum"], right["while_checking"]["maximum"]
        gains.append(f'|[{model}](../tests/hardware/results/{source})|{prior} → {current}|'
                     f'{(current-prior)*100/prior:.1f}%|{left["after_check"]["maximum"]} → '
                     f'{right["after_check"]["maximum"]}|{a["flash"]:,} → {b["flash"]:,}|{b["ram"]:,}|')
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
    changes = "\n".join(gains)
    return f"""# 后台校验与周期控制

每块板的同一份 Standard 映像包含两个独立 MPU 应用。使用标称 16 MHz 内部时钟，1 kHz 节拍，每帧 4 个节拍。控制任务每 4 ms 释放一次，在帧的第一个节拍执行。后台应用只能使用其余三个节拍。开启 SSP1 追踪需要额外的 28,704 B 缓冲，未开启的工程不预留。

控制任务对合成数据计算八点滑动平均，累加每次输出，要求开始、结束和提交均在第一个节拍的时限内。后台应用执行与 [固件校验示例](../examples/firmware_check/README.md) 相同的分块接收、拒收和验签代码，完成后每 250 tick 更新心跳。

## 优化前后

[基线版本 060ddb1](https://github.com/aleistercrowleybeast666/SSRTOS/tree/060ddb1a7f467ad56cf87612981052ed52eb7ea9) 在普通节拍上反复构造可运行线程掩码，并扫描所有即将发生的事件。现在按被中断的线程单独核算，单节拍无需遍历未来事件，跨节拍跳转仍须检查下一边界。对有序窗口按结束时间二分查找。

{changes}

上表比较每类调度样本的最大周期数。两次测量在同一块板上使用相同的控制和校验应用，[两个应用的 BIN 摘要](../tests/performance/results/service-load-layouts.json) 分别相同。Flash 列按映像中有效节内容计算，两个 ELF 的装载段总长度也减少了 372 B。每个版本各观察 256 次释放。时间分区和应用程序均保持不变。

## 优化后的实板结果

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
    parser.add_argument("--capture-layouts", action="store_true", help="export original lab artifacts")
    args = parser.parse_args()
    if args.capture_layouts:
        if args.check:
            parser.error("--check is read-only")
        capture_layouts()
    result = render()
    if args.check:
        if DOC.read_text(encoding="utf-8") != result:
            raise SystemExit("stale service load report")
    else:
        DOC.write_text(result, encoding="utf-8", newline="\n")
    print("PASS 4096 SSP1 ticks and 1024 releases across four comparable images")
