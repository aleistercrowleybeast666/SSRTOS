"""Measure feature cost using checked ELF contents, not binary padding."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "host"))
from editor import run
from flash_layout import check_flash

COMMON = """#include "ss_kernel.h"
#include "ss_config.h"

void Sample_Run(void)
{
    for (;;)
    {
        (void)ss_kernel_time_sleep(10u);
    }
}
"""
SHELL = """#include "ss_kernel.h"
#include "ss_service.h"

void Sample_Run(void)
{
    char buffer[1024];
    for (;;)
    {
        (void)ss_service_shell_execute("help", buffer, sizeof(buffer));
        (void)ss_kernel_time_sleep(100u);
    }
}
"""
PEER = """#include "ss_kernel.h"

void Peer_Run(void)
{
    for (;;)
    {
        (void)ss_kernel_time_sleep(10u);
    }
}
"""
DUO = """
[[apps]]
name="peer"
sources=["peer.c"]
threads=[{entry="Peer_Run",priority=7,stack_bytes=2048}]
ports=[
    {name="state", direction="Input",data_type="u32",accepts=["State"]},
    {name="history",direction="Input",data_type="u32",accepts=["Queue"]}
]
"""
OUTPUT = 'ports=[{name="data",direction="Output",data_type="u32",accepts=["State","Queue"]}]'
WIRE = """
[[connections]]
from="sample.data"
to="peer.state"
channel="State"
capacity=1
shared=true
"""
TOPIC = """
[[topics]]
name="mirror"
source="sample.data"
"""
FANOUT = """
[[connections]]
from="@mirror"
to="peer.history"
channel="Queue"
capacity=8
overflow="drop_oldest"
"""
TIMER = """
[[devices]]
name="TIM2"
irq=28
settings={init=1,period_us=1000}
"""
SD = """
[pins]
PC8="SDIO_D0"
PC12="SDIO_CK"
PD2="SDIO_CMD"
[[devices]]
name="SDIO"
pins=["PC8","PC12","PD2"]
settings={init=1,read_blocks=0}
"""
TIMING = "budget_ticks=15\nreplenish_ticks=100"
DEADLINE = ", budget_ticks=10, replenish_ticks=100, period_ticks=100, deadline_ticks=100"
WINDOW = """
[[windows]]
app="sample"
start_ticks=0
length_ticks=50
"""
MPU = "mpu=true\nenforce_permissions=true\nrecovery=true"
PARTITION = 'flash_bytes=32768\nram_bytes=8192\nrecovery="stop_app"'

BASE = "One"
CASES = {
    "Regular407": dict(template="minimal", base=None, regular=True),
    "Minimal407": dict(template="minimal", base="Regular407"),
    "Regular103": dict(template="f103", base=None, regular=True),
    "Minimal103": dict(template="f103", base="Regular103"),
    BASE: dict(base=None),
    "NoLTO": dict(lto=False),
    "TwoThreads": dict(thread2=True),
    "Notify": dict(thread=", notify=true", field="notifications"),
    "Tickless": dict(kernel="tickless=true"),
    "Quantum": dict(base="TwoThreads", thread2=True, kernel="quantum_ticks=3"),
    "Semaphore": dict(app='ipc=[{name="gate",kind="Semaphore",capacity=1}]', field="ipc"),
    "Mutex": dict(app='ipc=[{name="lock",kind="Mutex"}]', field="ipc"),
    "Queue8": dict(app='ipc=[{name="words",kind="Queue",capacity=8}]', field="ipc"),
    "Events": dict(app='ipc=[{name="flags",kind="Event"}]', field="ipc"),
    "Stream64": dict(app='ipc=[{name="data",kind="Stream",capacity=64}]',field="ipc"),
    "Message64": dict(app='ipc=[{name="data",kind="Message",capacity=64}]',field="ipc"),
    "Wait1": dict(base="Events",app='ipc=[{name="flags",kind="Event"},'
                   '{name="watch",kind="WaitSet",members=["flags"]}]',field="ipc"),
    "Pool4": dict(app='ipc=[{name="buffers",kind="Pool",capacity=4,block_bytes=64}]',field="ipc"),
    "Dynamic": dict(app='dynamic={heap_bytes=128,allocations=4,threads=0,stack_bytes=0,objects=2,total_bytes=512}',
                    field="dynamic_metadata"),
    "DynamicThread": dict(base="Dynamic", worker=True, field="dynamic_metadata",
                          app='dynamic={heap_bytes=128,allocations=4,threads=1,entries=["Worker_Run"],stack_bytes=1024,objects=2,total_bytes=1664}'),
    "Timed": dict(app=TIMING, thread=DEADLINE, field="timing"),
    "Window": dict(base="Timed", app=TIMING, thread=DEADLINE, kernel="frame_ticks=100", extra=WINDOW, field="timing"),
    "Timer2": dict(hardware=TIMER, app='permissions=[{device="TIM2",rights=["read"]}]',
                   field="device_manager"),
    "SDIdentify": dict(hardware=SD, kernel="enforce_permissions=true",
                       app='permissions=[{device="SDIO",rights=["read","write"],first=0,last=0,exclusive=true}]',
                       field="device_manager"),
    "SDRead": dict(hardware=SD.replace("read_blocks=0","read_blocks=1"), kernel="enforce_permissions=true",
                   app='permissions=[{device="SDIO",rights=["read"],first=0,last=0,exclusive=true}]',
                   base="SDIdentify",field="device_manager"),
    "Work4": dict(services="work_queue=4", field="work_queues"),
    "Log": dict(services="log=true", field="logs"),
    "Watchdog": dict(services='watchdog_ticks=50\nwatchdog_apps=["sample"]', field="watchdog"),
    "Parameter": dict(services='parameters=[{owner="sample",name="p",minimum=1,maximum=10,initial=5}]',field="parameters"),
    "Shell": dict(services='shell="sample"', console=True, field="services"),
    "Trace": dict(base="Shell", services='shell="sample"\ntrace=true', console=True, field="trace"),
    "RomFS": dict(base="Shell", services='shell="sample"\nfilesystem=true\nfiles={"status.txt"="SSRTOS demo"}',console=True),
    "TwoApps": dict(app=OUTPUT, extra=DUO, lto=False, base="NoLTO"),
    "State": dict(app=OUTPUT, extra=DUO + WIRE, lto=False, base="TwoApps",field="port_fabric"),
    "Topic1": dict(app=OUTPUT, extra=DUO + TOPIC + WIRE.replace("sample.data", "@mirror"),
                   lto=False, base="State",field="port_fabric"),
    "Topic2": dict(app=OUTPUT, extra=DUO + TOPIC + WIRE.replace("sample.data","@mirror") + FANOUT,
                   lto=False, base="Topic1",field="port_fabric"),
    "Lifecycle": dict(app='supervises=["peer"]\n' + OUTPUT, extra=DUO, lto=False, base="TwoApps",field="applications"),
    "MPU": dict(app=PARTITION, kernel=MPU, lto=False, base="NoLTO",field="fault_log"),
    "DWT": dict(app=PARTITION, kernel=MPU + "\ncycle_trace=true", lto=False,base="MPU"),
}


def project(tmp, config):
    if "template" in config:
        run("new", tmp, config["template"])
        if config.get("regular"):
            system = tmp / "system.toml"
            text = system.read_text(encoding="utf-8")
            assert "compact_stack = true" in text
            system.write_text(text.replace("compact_stack = true", "compact_stack = false"),
                              encoding="utf-8", newline="\n")
        return
    tmp.mkdir()
    base = (ROOT / "examples/minimal/hardware.toml").read_text()
    (tmp / "hardware.toml").write_text(base + config.get("hardware", ""))
    code = SHELL if config.get("console") else COMMON
    second = ""
    if config.get("thread2"):
        second = ',{entry="Peer_Run",priority=5,stack_bytes=2048}'
        code += PEER
    if config.get("worker"):
        code += PEER.replace("Peer_Run", "Worker_Run")
    (tmp / "sample.c").write_text(code)
    if DUO in config.get("extra", ""):
        (tmp / "peer.c").write_text(PEER)
    (tmp / "system.toml").write_text(f"""version=1
name="measure"
mode="Standard"
[kernel]
tick_hz=1000
{config.get('kernel', '')}

[build]
opt="s"
lto={str(config.get('lto', True)).lower()}

[services]
{config.get('services', '')}

[[apps]]
name="sample"
sources=["sample.c"]
threads=[{{entry="Sample_Run",priority=5,stack_bytes=2048{config.get('thread','')}}}{second}]
{config.get('app','')}
{config.get('extra','')}
""")


def measure(case):
    options = CASES[case]
    with tempfile.TemporaryDirectory(prefix="ss size ") as home:
        path = Path(home) / options.get("template", "measure")
        project(path, options)
        run("build", path)
        verified = run("verify", path)
        out = path / ".ss/build"
        info = json.loads((out / "image.json").read_bytes())
        assert info["elf_sha256"] == verified["elf_sha256"]
        ram = info["ram"]
        layout = ram["compiler_layout"]
        flash = info["flash"]
        check_flash(out, flash)
        if "field" in options:
            assert layout[options["field"]], case
        compact = case.startswith("Minimal")
        assert ram["compact_stack_requested"] == ram["compact_stack_active"] == compact
        if case in ("Minimal407", "Minimal103", "Regular407", "Regular103", BASE):
            for field in ("applications", "command_mailbox", "device_manager", "dynamic_metadata",
                          "fault_log", "ipc", "logs", "notifications", "parameters", "port_fabric",
                          "services", "timing", "trace", "watchdog", "work_queues"):
                assert not layout[field], (case, field, layout[field])
            assert flash["programmed_bytes"] <= 10240
            assert layout["runtime"] <= 2048
            assert not info["cycle_trace"]
        if case in ("Semaphore", "Mutex", "Queue8", "Events"):
            assert layout["ipc"] == dict(Semaphore=4, Mutex=8, Queue8=40, Events=4)[case]
        if case in ("Stream64","Message64"):
            assert layout["ipc"] == 72 and info["applications"][0]["ipc_byte_payload"] == 64
        if case == "Wait1":
            assert layout["ipc"] == 4 and info["applications"][0]["ipc_wait_sources"] == 1
        if case == "Pool4":
            assert layout["ipc"] == 60 and info["applications"][0]["ipc_pool_payload"] == 256
        if case == "Notify":
            assert layout["notifications"] == 4
        if case == "DWT":
            assert info["cycle_trace"]["bytes"] == 1872
        if case == "RomFS":
            assert b"SSRTOS demo" in (out / "firmware.bin").read_bytes()
        elif b"SSRTOS demo" in (out / "firmware.bin").read_bytes():
            raise AssertionError("ROM file retained while disabled")
        symbols = subprocess.check_output(["arm-none-eabi-nm", out / "firmware.elf"], text=True)
        assert ("ss_driver_sd_read_try" in symbols) == (case == "SDRead"), case
        if case in ("SDIdentify", "SDRead"):
            assert (layout["device_manager"] >= 512) == (case == "SDRead"), case
        if compact:
            assert ram["msp"] == 1536 and ram["loaded_or_reserved"] - ram["thread_stacks"] <= 2048
            assert flash["programmed_bytes"] <= 3072
            for absent in ("ss_comm_stream_", "ss_comm_message_", "ss_comm_waitset_","ss_comm_pool_",
                           "ss_table_IPC_MEMBERS","ss_table_POOL_BASE", "ss_comm_mutex_lock", "ss_comm_queue_send", "ss_service_", "ss_app_heap",
                           "ss_arch_cycle_samples", "ss_dma_staging", "ss_table_ROUTES"):
                assert absent not in symbols, (case, absent)
        config = {p.name: p.read_text(encoding="utf-8") for p in path.iterdir() if p.suffix in (".toml", ".c")}
        data = {"flash": flash["programmed_bytes"], "bin": flash["raw_bin_bytes"],
                "elf_load": flash["elf_load_bytes"], "inside": flash["segment_padding_bytes"],
                "gaps": flash["bin_gap_bytes"], "padding": flash["padding_bytes"], "ram": ram["loaded_or_reserved"],
                "msp": ram["msp"], "thread_stacks": ram["thread_stacks"], "idle": ram["idle_stack"],
                "layout": layout, "system_sha256": info["configuration_sha256"], "elf_sha256": verified["elf_sha256"],
                "input": config}
        print(f"PASS {case} flash={data['flash']} ram={data['ram']} runtime={layout['runtime']}", flush=True)
        return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, choices=range(1, 5), default=2)
    parser.add_argument("--output", type=Path, default=ROOT / "target/acceptance")
    args = parser.parse_args()
    with ThreadPoolExecutor(max_workers=args.jobs) as workers:
        results = dict(zip(CASES, workers.map(measure, CASES)))
    rows = ["# SSRTOS · 裁剪对照", "",
            "普通交叉构建和独立镜像复核。单位均为字节，Flash 只计 HEX 有效数据字节。ELF 装载含段内填充，BIN 另含段间空洞。RAM 含线程栈、Idle、MSP 和固定分区。"
            "各行差值只对该行的对照工程有效，不能相加估算组合镜像。", "",
            "| 工程 | 对照 | Flash | 增量 | RAM | 增量 | Runtime | MSP | 线程栈 | ELF 装载 | BIN |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for name, data in results.items():
        base = CASES[name].get("base", BASE)
        data["base"] = base
        delta = {}
        for key in ["flash", "ram"]:
            delta[key] = None if base is None else data[key] - results[base][key]
        data["delta"] = delta
        f, r = [f"{n:+d}" if n is not None else "—" for n in delta.values()]
        rows.append(f"| {name} | {base or '—'} | {data['flash']} | {f} | {data['ram']} | {r} | "
                    f"{data['layout']['runtime']} | {data['msp']} | {data['thread_stacks']} | {data['elf_load']} | {data['bin']} |")
    assert results["State"]["ram"] == results["Topic1"]["ram"]
    assert results["Topic2"]["ram"] > results["Topic1"]["ram"]
    for case in ("Minimal407", "Minimal103"):
        result = results[case]
        assert result["ram"] >= result["msp"] + result["thread_stacks"] + result["layout"]["runtime"] + result["idle"]
        control = results[CASES[case]["base"]]
        assert control["ram"] - result["ram"] == 4096-1536
        assert control["layout"] == result["layout"] and control["msp"] == 4096
    rows += ["", "Minimal 使用对应模板，Regular 在相同源码上关闭精简异常栈。两者的应用栈相同，精简模式额外填充并检查栈底。One 为 F407 单线程、2048 字节应用栈、-Os、LTO，NoLTO 仅关闭 LTO。"
             "除 Shell 工程执行 help 解析、DynamicThread 添加线程入口外，同组复用相同应用代码。"
             "TwoThreads 额外创建同优先级线程。选项只声明时，链接器可以去除未引用的普通辅助函数。", "",
             "Stream64 和 Message64 各保留 64 B 字节空间，消息长度前缀计入容量。Wait1 监听一个事件。"
             "Pool4 预留 4 个 64 B 的应用块，内核只存放所有权记录与队列。", "",
             "Topic1 把一条直连改为同一发布者和接收者的单订阅主题。Topic2 加入 8 项历史队列。"
             "MPU 包含独立 Flash/RAM、异常栈调整、恢复与保护日志。DWT 是只开采样开关的对照。"
             "Runtime 是目标编译器给出的内核运行状态结构尺寸，属于 RAM 总预留的一部分。"
             "完整输入、分项布局和 ELF 摘要见 [size.json](size.json)。这些数据均不表示运行峰值。", ""]
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "size.json").write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    (args.output / "size.md").write_text("\n".join(rows), encoding="utf-8", newline="\n")
    print(f"PASS {len(results)} checked configurations")


if __name__ == "__main__":
    main()
