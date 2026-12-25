"""Collect the existing SSC1 benchmark in complete 32-sample blocks. No programming here."""
import argparse
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import re
import struct
import tempfile

import alpha_support as c
from alpha_support import require, swd
import clock_bench
import samples

CASES = (*c.BOARDS, "h743zi-i")
BLOCKS = 32
RESULT = c.RECORDS / "pll.json"
# Same HSI oscillator, bus dividers, voltage scales and RCC masks as the reviewed
# PLL plans. These expected fields are independent of the command generator.
NEW = {
    "f407ve": (144, 288, 7, {0x40023804: 0x0a004810, 0x40023c00: 7}),
    "g474rc": (120, 60, 4, {0x4002100c: 0x01003c32, 0x40022000: 4}),
    "h743zi": (160, 80, 1, {0x58024430: 0x24f}),
}


def plan(case):
    board = case.split("-")[0]
    old = clock_bench.PLANS[c.prepare.BOARDS[board][0]]
    mhz, n, ws, fields = NEW[board]
    registers = tuple((a, m, fields.get(a, v)) for a, m, v in old.registers)
    return replace(old, mhz=mhz, m=16 if board == 'f407ve' else old.m, n=n, div=2, ws=ws, registers=registers)


def make(folder, case):
    require(case in CASES, "invalid board")
    c.from_stand(folder, case.split("-")[0], "benchmark")
    file = folder / "hardware.toml"
    p = plan(case)
    hw = re.sub(r"(?m)^cpu_hz = \d+$", f"cpu_hz = {p.cpu}", file.read_text("ascii"))
    hw = hw.replace('board = "SWD-HSI"', 'board = "SWD-PLL"')
    if case == "h743zi-i":
        hw += "\nicache = true\n"
    hw += f"""
[clock]
source = "PLL_HSI"
pll = {{ m = {p.m}, n = {p.n}, div = {p.div} }}
ahb_div = {p.ahb}
apb1_div = {p.apb1}
apb2_div = 2
voltage_scale = {p.vos}
flash_wait_states = {p.ws}
"""
    file.write_text(hw, "ascii", newline="\n")
    require(c.config(folder)[0]["clock"] == p.config, "unexpected clock input")


def stats(blocks, mhz):
    """Nearest-rank quantiles; a 32-entry single boot cannot resolve a tail."""
    def one(seq):
        values = sorted(seq)
        count = len(values)
        cycles = dict(mean=round(sum(values) / count, 6),
                      p99=values[(99 * count - 1) // 100],
                      p999=values[(999 * count - 1) // 1000], maximum=values[-1])
        return dict(count=count, cycles=cycles, us={k: round(v / mhz, 6) for k, v in cycles.items()})
    return {name: one(x for block in blocks for x in block["metrics"][name]) for name in samples.METRICS}


def capture_plan(p, model, area, finish, segments, blocks):
    # Only run the firmware after the three-way preflight (source, target ID,
    # read-back). No flash programming or changes to the option bytes.
    chip = swd.DEVICES[model]
    registers = [0xe000ed08, 0xe000e014, 0xe000ed28, 0xe000ed14, finish, *(a for a, _, _ in p.registers)]
    witness = " ".join("[ss_read " + hex(a) + " 32]" for a in registers)
    pattern = " ".join(["%08x"] * len(registers))
    held = [*swd.identity(model), "verify_image firmware.elf", "echo SS_READBACK"]
    for i in range(blocks):
        held.extend([
            "reset halt",
            f'echo [format "SS_PRE {i} %08x %08x" [ss_read {chip.rcc_cfgr:#x} 32] [ss_read 0xe000e010 32]]',
            "resume", "sleep 350", "halt 3000",
            f'dump_image trace{i}.bin {area:#x} {samples.LENGTH}',
            f'echo [format "SS_OBS {i} {pattern}" {witness}]',
        ])
    held += [*c.dump_segments(segments, "after"), "echo SS_END"]
    return ["init", *swd.identity(model, core_only=True), "halt 3000",
            "set failed [catch {" + "\n".join(held) + "} details]",
            "resume", "if {$failed} {echo $details; shutdown error}", "shutdown"]


def parse_block(i, p, folder, log):
    def values(label):
        line, = re.findall(rf"(?m)^SS_{label} {i} ([0-9a-fA-F ]+)\s*$", log)
        return [int(x, 16) for x in line.split()]
    reset, control = values("PRE")
    vtor, load, cfsr, ccr, done, *registers = values("OBS")
    pll = {hex(a): hex(value) for (a, _, _), value in zip(p.registers, registers, strict=True)}
    raw = samples.decode((folder / f"trace{i}.bin").read_bytes(), p.cpu)
    require(raw["all_slots_filled"], f"incomplete DWT block {i}")
    return dict(index=i, reset_cfgr=hex(reset), reset_ctrl=hex(control), vtor=hex(vtor),
                systick_load=load, cfsr=cfsr, ccr=hex(ccr), finish=hex(done), pll=pll,
                sha256=raw["sha256"], metrics={k: v["cycles"] for k, v in raw["metrics"].items()})


def verify_block(case, b, i):
    p = plan(case)
    model = c.prepare.BOARDS[case.split("-")[0]][0]
    d = swd.DEVICES[model]
    require(b["index"] == i and (int(b["reset_cfgr"], 16) & d.sws_mask) == d.hsi
            and not int(b["reset_ctrl"], 16) & 1, "no reset HSI/disabled SysTick")
    require(b["vtor"] == "0x8000000" and b["cfsr"] == 0 and b["systick_load"] == p.cpu // 1000 - 1
            and b["finish"] == "0x53530000", "unsuccessful benchmark block")
    p.check(b["pll"])
    require(int(b["ccr"], 16) & 0x30000 == (0x20000 if case == "h743zi-i" else 0), "cache mismatch")
    metrics = b["metrics"]
    require(set(metrics) == set(samples.METRICS), "missing metric")
    raw = struct.pack("<4s5I", b"SSC1", 1, 1, p.cpu, len(metrics), samples.CAPACITY)
    for name in samples.METRICS:
        series = metrics[name]
        require(len(series) == samples.CAPACITY and all(type(x) is int and 0 <= x <= 0xffffffff for x in series),
                "bad counter data")
        require(name != "systick_phase" or max(series) <= b["systick_load"], "phase outside tick")
        raw += struct.pack("<33I", samples.CAPACITY, *series)
    require(samples.decode(raw, p.cpu)["sha256"] == b["sha256"], "counter hash mismatch")


def acquire(case, project, serial, program, elf, blocks=BLOCKS):
    fixture = c.describe(make, case)
    _, hw, system = fixture
    out, image, ranges = c.confirmed(project, fixture, elf)
    model, p = hw["mcu"], plan(case)
    trace = image["cycle_trace"]
    base = swd.DEVICES[model].ram
    require(program["verified"] is True and program["elf"] == elf and program["model"] == model
            and program["config"] == image["configuration_sha256"] and 1 <= blocks <= BLOCKS, "wrong flash receipt")
    require(trace["bytes"] == samples.LENGTH and trace["format"] == "SSC1"
            and base <= trace["address"] <= base + hw["ram_bytes"] - samples.LENGTH, "wrong capture region")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        finish = swd.application_symbol(out, folder, image, "bench", "s_bench_finish", 4)
        (folder / "firmware.elf").write_bytes((out / "firmware.elf").read_bytes())
        require(c.digest(folder / "firmware.elf") == elf, "ELF changed during preparation")
        lines = capture_plan(p, model, trace["address"], finish, ranges, blocks)
        core = swd.confirm_core(serial, model)
        require(all(core[k] == program[k] for k in ("cpuid", "idcode")), "different target")
        started = c.now()
        log = c.connection(serial, model, folder, lines)
        ids = re.findall(r"(?m)^SS_LIVE (\w+) (\w+) (\d+)\s*$", log)
        require(ids == [(core["cpuid"], core["idcode"], str(program["flash_kib_observed"]))]
                and log.count("SS_READBACK") == log.count("SS_END") == 1, "incomplete board identity")
        c.verify_segments(folder, ranges, "after")
        data = [parse_block(i, p, folder, log) for i in range(blocks)]
        for i, item in enumerate(data):
            verify_block(case, item, i)
    obs = c.observation(program, system["name"], test_started=started, matched_elf=True,
                        cfsr=0, vtor=data[0]["vtor"], systick_load=data[0]["systick_load"],
                        result="PASS" if blocks == BLOCKS else "PARTIAL",
                        clock_hz_measured=None, physical_bound=None, address=hex(trace["address"]),
                        finish_address=hex(finish), boots=data, summary=stats(data, p.mhz))
    row = c.receipt(program, project, obs)
    if blocks == BLOCKS:
        check(case, row)
    return row


def check(case, row):
    fixture = c.describe(make, case)
    obs = c.check_receipt(row, fixture)
    p = plan(case)
    rates = row["rates"]
    require(obs["clock_hz_measured"] is None and obs["physical_bound"] is None
            and rates["source"] == "PLL_HSI" and rates["ahb_hz"] == p.cpu // p.ahb
            and rates["apb1_hz"] == rates["ahb_hz"] // p.apb1 and rates["apb2_hz"] == rates["ahb_hz"] // 2
            and rates["budget_hz"] == p.counter and rates["flash_wait_states"] == p.ws, "wrong PLL assumptions")
    require(row["image"]["cache"]["instruction_requested"] is (case == "h743zi-i")
            and row["image"]["cache"]["data_requested"] is False, "unconfirmed cache policy")
    require(c.replay.utc(row["program"]["observed_utc"]) <= c.replay.utc(obs["test_started"])
            <= c.replay.utc(obs["observed_utc"]) and obs["test"] == "benchmark", "bad run interval")
    require(len(obs["boots"]) == BLOCKS, "short sample set")
    for i, item in enumerate(obs["boots"]):
        verify_block(case, item, i)
    require(obs["summary"] == stats(obs["boots"], p.mhz), "bad percentiles or time conversion")
    return obs["summary"]


def negative(rows):
    n = 0
    for case, item in rows.items():
        obs = item["observation"]
        def alter(*keys, value):
            nonlocal n
            bad = deepcopy(item)
            parent = bad["observation"]
            for key in keys[:-1]:
                parent = parent[key]
            parent[keys[-1]] = value
            try:
                check(case, bad)
            except ValueError:
                n += 1
                return
            raise ValueError("incorrectly accepted mutation " + str(keys))
        alter("boots", value=obs["boots"][:-1])
        alter("boots", 0, "reset_ctrl", value="0x1")
        alter("boots", 1, "finish", value="0x53530001")
        alter("boots", 0, "pll", value={})
        alter("boots", 0, "metrics", "switch", 0, value=0)
        alter("boots", 0, "ccr", value="0x30000")
        alter("summary", "switch", "cycles", "p999", value=0)
        alter("summary", "restart", "us", "mean", value=0)
        alter("physical_bound", value=1)
    print("PASS", n, "altered captures rejected")


def review(rows, controls=False):
    require(set(rows) == set(CASES), "missing clock/cache profile")
    for case, item in rows.items():
        summary = check(case, item)
        distinct = len({b["sha256"] for b in item["observation"]["boots"]})
        print(case, len(summary), "metrics x", summary["switch"]["count"], "values,",
              distinct, "distinct blocks, switch us", summary["switch"]["us"])
    if controls:
        negative(rows)


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("--prepare", choices=CASES)
    cli.add_argument("--capture", choices=CASES, help="reset a confirmed, already flashed target 32 times")
    cli.add_argument("--probe")
    cli.add_argument("--confirm-reset")
    cli.add_argument("--flash-receipt", type=Path)
    cli.add_argument("--project", type=Path)
    cli.add_argument("--out", type=Path)
    cli.add_argument("--negative", action="store_true")
    args = cli.parse_args()
    live = [args.probe, args.confirm_reset, args.flash_receipt, args.project]
    if args.prepare or args.capture:
        if not args.out or args.out.exists() or args.negative or (args.prepare and args.capture):
            cli.error("select one operation with a new output path")
        if args.prepare and not any(live):
            make(args.out, args.prepare)
        elif args.capture and all(live) and args.out.parent.is_dir():
            receipt = c.read(args.flash_receipt)
            if receipt.get("probe", args.probe) != args.probe:
                cli.error("different programmed adapter")
            result = acquire(args.capture, args.project.resolve(strict=True), args.probe,
                             receipt, args.confirm_reset)
            c.write_new(args.out, result)
        else:
            cli.error("capture requires an exact probe, project, ELF SHA-256 and programming receipt")
    elif any(live) or args.out:
        cli.error("no live operation selected")
    else:
        review(c.read(RESULT), args.negative)


if __name__ == "__main__":
    main()
