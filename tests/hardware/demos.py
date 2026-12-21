"""Guarded demonstrations. Project creation and replay do not open a probe."""
from pathlib import Path
import tomllib

import swd
from service_probe import MODELS, require

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"
MULTI = "multiboard_demo"
DISPLAY = "display_demo"
CASES = {MULTI, DISPLAY}


def template(case, name):
    return tomllib.loads((EXAMPLES / case / (name + ".toml")).read_text("utf8"))


def validate(hw, cfg):
    case = cfg["name"]
    require(case in CASES and cfg == template(case, "system"), "unexpected demonstration config")
    model = hw["mcu"]
    require(model in MODELS, "unexpected MCU")
    _, size, hz = MODELS[model]
    if case == DISPLAY:
        require(model == "STM32F407VET6" and hw == template(case, "hardware")
                and hw["bindings"] == {"display": "I2C2"} and hw["pins"] == {
                    "PB10": "I2C2_SCL", "PB11": "I2C2_SDA"}, "unexpected panel wiring")
    if case == MULTI:
        require(hw["flash_bytes"] == 131072 and hw["ram_bytes"] == size
                and hw["cpu_hz"] == hz and hw["board"] == "SWD-HSI"
                and hw.get("ram_bank", "Main") == "Main"
                and not any(hw.get(k) for k in ("clock", "devices", "pins", "bindings", "vendor",
                                               "sdram", "dcache", "icache", "external")),
                "the common service demo uses only HSI and internal RAM")


def multiboard(rows):
    require(len(rows) == 2, "two committed samples required")
    points = []
    for row in rows:
        require(len(row) == 14 and all(type(x) is int and 0 <= x <= 0xffffffff for x in row),
                "damaged service demo report")
        magic, version, failure, n, ticks, writes, reads, commit, logged, dropped, binary, faults, gen, end = row
        require((magic, version, failure, gen) == (0x53534d31, 1, 0, 1)
                and commit == end == logged == dropped == binary == faults == n > 0
                and writes == n - n // 2 and reads == n // 2 and ticks >= (n + 1) * 40,
                "partial service delivery, wrong generation or wrong period")
        points.append(dict(rounds=n, ticks=ticks, writes=writes, reads=reads, logs=logged,
                           dropped_full=dropped, binary=binary, synthetic_faults=faults))
    a, b = points
    delta = {k: b[k] - a[k] for k in b}
    require(all(0 < v <= 0x7fffffff for v in delta.values()), "no progress or counter regression")
    return dict(first=a, last=b, delta=delta)


def display(rows):
    require(len(rows) == 2, "two committed samples required")
    for row in rows:
        require(len(row) == 15 and all(type(x) is int and 0 <= x <= 0xffffffff for x in row),
                "malformed panel report")
        magic, version, fail, n, ticks, addr, contrast, commit, sent, total, lit, start, stop, off, end = row
        require((magic, version, fail, addr, contrast) == (0x53534f32, 2, 0, 0x3c, 1)
                and end == commit == n > 0 and (sent, total, lit, off) == (1060, 1024, 10, 0)
                and 100 <= start < stop <= ticks and 160 <= stop - start <= 166,
                "display sequence, transfer count, contrast, timing or sleep status")
    first, last = rows
    require(first[8:14] == last[8:14] and last[3] > first[3] and last[4] > first[4],
            "repeated wake-up or no progress")
    return dict(delta=dict(rounds=last[3] - first[3], ticks=last[4] - first[4]),
                bus="I2C2", pins=["PB10", "PB11"], address=60, contrast=1, data_bytes=total,
                acknowledged=sent, enabled_ticks=stop-start, last_command="AE", visual_confirmation=False)


def replay(data):
    case, model = data["test"], data["model"]
    require(case in CASES and model in MODELS, "unreviewed demo")
    base, size, hz = MODELS[model]
    address = int(data["status_address"], 16)
    require(data["vtor"] == "0x8000000" and data["cfsr"] == 0 and data["matched_elf"]
            and data["result"] == "PASS" and data["frequency_measured"] is False
            and data["halted_for_snapshots"] and data["hsi_field"] is True,
            "unexpected execution state")
    if case == MULTI:
        require(data["systick_load"] == hz // 500 - 1 and address % 4 == 0
                and base + size - 16384 <= address <= base + size - 8192 - 56,
                "bad multiboard sampler location or SysTick")
        points = multiboard(data["reports"])
        require(all(data[key] == value for key, value in points.items()), "derived counters changed")
        return points
    if case == DISPLAY:
        require(model == "STM32F407VET6" and data["systick_load"] == 15999 and address % 4 == 0
                and base + size - 8192 <= address <= base + size - 2048 - 60,
                "bad panel location or SysTick")
        points = display(data["reports"])
        require(all(data[key] == value for key, value in points.items()), "display summary changed")
        return points
    raise ValueError("missing decoder")


def observe(serial, model, out, folder, image, ranges, case, seconds, halt_check):
    require(halt_check, "use --halt-check for two isolated snapshots")
    require(not image["simulation"] and image["flash"]["capacity"] == 131072, "unexpected layout")
    if case == DISPLAY:
        require(image["mode"] == "Standard" and model == "STM32F407VET6", "wrong panel image")
        address = swd.application_symbol(out, folder, image, "panel", "s_bench_report", 60)
        info, groups = swd.read_status(serial, model, address, 15, seconds, ranges, folder, halt_check,
                                       phase_scan=True, bracket_commit=True)
        require(all(len(group) == 2 and group[0] == group[1] for group in groups),
                "unstable halted panel report")
        rows = [group[0] for group in groups]
        data = dict(info, test=case, status_address=hex(address), interval_s=seconds, reports=rows,
                    frequency_measured=False, result="PASS", **display(rows))
    elif case == MULTI:
        timer = image["time_enforcement"]
        require(image["mode"] == "Protected" and timer["source"] == "TIM5_CH1"
                and timer["forced_compare_vector"] and timer["unit_counts"] == MODELS[model][2] // 500,
                "physical budget compare missing")
        address = swd.application_symbol(out, folder, image, "sampler", "s_bench_report", 56)
        info, groups = swd.read_status(serial, model, address, 14, seconds, ranges, folder, halt_check,
                                       phase_scan=True, bracket_commit=True)
        require(all(len(group) == 2 and group[0] == group[1] for group in groups),
                "unstable halted report")
        rows = [group[0] for group in groups]
        data = dict(info, test=case, status_address=hex(address), interval_s=seconds, reports=rows,
                    frequency_measured=False, result="PASS", **multiboard(rows))
    else:
        raise ValueError("unknown demonstration")
    replay(dict(data, model=model))
    return data
