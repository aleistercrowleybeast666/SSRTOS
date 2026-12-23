"""Generate the Alpha handbook from checked observations and installed template builds."""
import argparse
from contextlib import redirect_stdout
from io import StringIO
import sys

import alpha_support as c
from alpha_support import require
import retest31
import endpoints
import field30
import templates
import pll

sys.path.insert(0, str(c.ROOT / "website"))
import site_data as site

OUT = c.ROOT / "docs/PERFORMANCE.md"


def number(value):
    return f"{value:.6f}".rstrip("0").rstrip(".")


def render():
    retests = c.read(retest31.RECORD)
    with redirect_stdout(StringIO()):
        current, matches = retest31.check(retests)
    changes = retests["runs"]
    require(len(matches) == 142 and len(changes) == 15, "unexpected transfer")
    runs = current["runs"]
    with redirect_stdout(StringIO()):
        images, qemu = templates.check(c.read(templates.CURRENT), fresh=True)
    observations = c.read(pll.RESULT)
    cases = site.measured()
    lines = [
        "# v0.1.0-alpha.1 性能与资源手册", "",
        "[八项时序与调度分析](acceptance/ALPHA_TIMING.md) · [原始样本](../tests/alpha/results/pll.json) · "
        "[制品比较](../tests/alpha/results/pll-reuse.json) · [测量方法](../tests/alpha/README.md) · "
        "[历史 HSI 参照](acceptance/MEASUREMENTS.md)", "",
        "## 先估算工程规模", "",
        "下表为完整目标镜像。Flash 是装载段的实际编程字节，RAM 是已装载或预留的空间，"
        "包含应用、分区、静态栈与计量缓冲。不能由此推导内核独立尺寸、实际栈峰值或动态剩余内存。"
        "同一芯片也需按实际型号、分区、时钟、编译策略和服务选择重新构建。", "",
        "下列台架配置以本轮目标构建为准，每格为 Flash / RAM 字节。"
        "`boot` 和 `compact` 使用不同测量或裁剪条件。Protected 使用 O0、禁 LTO。", "",
        "**G474 的型号与配置**　表格沿用 G474RC 构建标识。2026-12-22 复核的实物是 STM32G474RET6。"
        "同一台架的实测值仅适用于该样片和对应配置，独立 RCT6 实板仍待验证。见[型号更正](KNOWN_ISSUES.md)。", "",
        "| 工况 | 模式 | F407VE | G474RC | H743ZI |",
        "|---|---|---:|---:|---:|",
    ]
    for case in ("boot", "core-hsi", "compact", "control_loop", "services", "service_load", "multiboard",
                 "records", "quota-pll", "memory", "dma_recovery", "controller"):
        ids = [b + "-" + case for b in c.BOARDS]
        group = [runs[k] for k in ids]
        require(len({v["mode"] for v in group}) == 1, "different modes")
        sizes = [f"{r['image']['flash']:,} / {r['image']['ram']:,}" for r in group]
        lines.append(f"| `{case}` | {group[0]['mode']} | " + " | ".join(sizes) + " |")
    lines += [
        "", f"[{len(runs)} 个配置](../tests/alpha/results/rebuild31.json)中，{len(changes)} 项变化已按"
        "[影响范围](../tests/alpha/REBUILD31.md)逐项[实板复验](../tests/alpha/results/retest31.json)。其余通过 ELF、BIN、HEX、工具、配置、"
        "规范化命令和原证据适用性比对。表内名称可用 `python tests/acceptance/engineering.py "
        "--find g474rc-quota-pll` 回查。", "",
        "## PLL 下的 Standard 实测", "",
        "SSC1 对每个打点区间、每个配置采集 32 次启动，每次 32 个样本。"
        "P99 和 P99.9 按最近秩计算。重复启动高度相关，样本尾部可能等于最大值。"
        "未建立概率保证、实际频率下界或物理 WCET。周期换算按配置频率，DWT 可能在睡眠和暂停时停计。", "",
        "`switch` 只计内核选择区段。`budget_stop` 是切换路径的内部标记，"
        "`systick_phase` 是周期内相位。完整的 IRQ、不可抢占区、IPC、到期、窗口、"
        "恢复和 CPU 供应各自采用[独立的起止点](acceptance/ALPHA_TIMING.md)。"
        "不能把几张表的峰值相加作为最坏响应时间。", "",
        "每格先列 CPU 周期，再列按标称主频换算的微秒。四份原有实测已与当前 SDK 重建的目标制品核对。", "",
    ]
    for profile in cases:
        key = profile["id"]
        pll.check(key, observations[key])
        title = f"{profile['model']} · {profile['mhz']} MHz"
        if key.startswith("g474rc"):
            title = f"STM32G474RET6（{profile['model']} 配置） · {profile['mhz']} MHz"
        if key.startswith("h743"):
            title += " · I-cache " + ("开" if profile["cache"] else "关") + "，D-cache 关"
        lines += [f"### {title}", "",
                  f"ELF `{profile['elf']}`。{profile['distinct']} 组不同的启动观测。"
                  f"Flash {profile['flash']:,} B，RAM {profile['ram']:,} B。", "",
                  "| 区间 | 均值 | P99 | P99.9 | 最大观测值 |", "|---|---:|---:|---:|---:|"]
        for metric, labels in site.METRICS.items():
            v = profile["values"][metric]
            require(v["count"] == 1024, "incomplete sample")
            values = [number(v["cycles"][p]) + " / " + number(v["us"][p]) for p in ("mean", "p99", "p999", "maximum")]
            lines.append(f"| {labels[0]} `{metric}` | " + " | ".join(values) + " |")
        lines.append("")
    current_fields = endpoints.load()["current"]
    field = c.read(field30.SAVED)["records"]
    lines += [
        "## 四板工程的资源开销", "",
        "下表只选取与当前构建 ELF 相符的[实物短测](../tests/alpha/FIELD30.md)。"
        "各行都是包含观测代码的独立镜像。卡实验用单数据线 PIO。"
        "A 和 B 是不同的 F407 板。内存日志、双物理所有者和只读客户的任务集合不同。", "",
        "| 站点与工程 | 模式 | MHz | Flash B | RAM B | ELF 前缀 |", "|---|---|---:|---:|---:|---|",
    ]
    for name, title in (("can_request", "A · CAN 请求"), ("can_reply", "B · CAN 响应"),
                        ("owner_c", "C · TF 和内存日志"), ("tf_h7", "H7 · TF 只读"),
                        ("restore_h7", "H7 · TF 写后恢复"), ("twins", "H7 · TF 和外部 NOR")):
        sample = field[name]
        linked = current_fields[name]
        require(linked["elf"] == sample["program"]["elf"]
                and linked["image"] == c.identity(sample["image"]), "new fixture needs review " + name)
        lines.append(f"| {title} | {linked['mode']} | {sample['rates']['cpu_hz']//1_000_000} "
                     f"| {sample['image']['flash']:,} | {sample['image']['ram']:,} | `{linked['elf'][:12]}` |")
    lines += [
        "", "在 H743 的双物理所有者短测中，卡服务应用停止 5 轮，NOR 仍完成 4 次读取。"
        "控制调用实测最大间隔为 500 tick，未见漏期。"
        "[十组供应分析](acceptance/ALPHA_SUPPLY.md)另列相位、抖动、阻塞、IRQ、调度开销和预算余量。"
        "观测和配置均不足以给出无条件供应保证。", "",
        "## 按模板选起点", "",
        "数据来自[安装后重建](../tests/alpha/results/templates33.json)。目标制品经过独立检查。"
        "仿真列的 PASS 指单独生成的 QEMU 自检镜像。SS512 为预期的实板专用拒绝。"
        "表内的 VG、VE 等不同料号不能互相代替。", "",
        "| 示例 | 目标 | 模式 | Flash B | RAM B | 仿真 | 目标 ELF 前缀 |", "|---|---|---|---:|---:|---|---|",
    ]
    for name, row in sorted(images.items()):
        lines.append(f"| [{name}](../examples/{name}/system.toml) | {row['target']} | {row['mode']} | "
                     f"{row['flash_programmed']:,} | {row['ram_reserved']:,} | "
                     f"{'PASS' if name in qemu else 'SS512'} | `{row['elf_sha256'][:12]}` |")
    lines += ["", "## 复算与迁移", "",
              "在匹配版本的源码根目录运行 `python tests/alpha/performance.py`。"
              "本机站点的 `data/performance.csv` 提供同口径数值。"
              "自有工程先 `ss build <目录>`，再 `ss verify <目录>`，核对 `.ss/build/report.md`、"
              "时钟树、映射和实际装载段。栈、设备流量和任务执行成本按应用复核。"
              "要求确定性时须列出并验证最大阻塞、抢占延迟、总线干扰、时钟和截止期。", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--write", action="store_true")
    args = p.parse_args()
    text = render()
    if args.write:
        OUT.write_text(text, "utf8", newline="\n")
    require(OUT.read_bytes() == text.encode("utf8"), "refresh Alpha performance report")
    print("PASS 4 PLL profiles, 14 metrics, 12 platform cases and 43 template builds")
