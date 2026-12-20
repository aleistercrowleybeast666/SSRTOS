"""Independent checks for the four pin-free, protected-dev M4/M7 fixtures."""
import swd

CASES = {"bench_memory": (1, 4), "bench_device": (2, 1),
         "bench_recovery": (3, 3), "bench_timing": (4, 5)}
FIELDS = ("kind", "app", "thread", "generation", "tick", "pc", "sp", "status", "address", "exception_return")
WORDS = 8 + 5 * len(FIELDS)


# AXI / main SRAM base, bytes, first domain, stack guard, SysTick, CPU.
# Independent of fixture generation and of the linker script.
BOARDS = {
    "STM32F407VET6": (0x20000000, 131072, 0x2001c000, 0x20013000, 31999, "cortex-m4"),
    "STM32G474RCT6": (0x20000000, 98304, 0x20016000, 0x20011000, 31999, "cortex-m4"),
    "STM32H743ZIT6": (0x24000000, 524288, 0x2407c000, 0x24073000, 127999, "cortex-m7"),
}

# Pin-free counters supported by the individual platform backends.
TIMERS = {
    "STM32F407VET6": ("TIM2", 28, 0x40000024),
    "STM32G474RCT6": ("TIM1", 25, 0x40012C24),
    "STM32H743ZIT6": ("TIM1", 25, 0x40010024),
}


def validate_plan(hw, system):
    model = hw["mcu"]
    if model not in BOARDS or system["name"] not in CASES or system["mode"] != "Protected":
        raise ValueError("unknown guard fixture")
    name, irq, _ = TIMERS[model]
    devices = []
    if system["name"] == "bench_device":
        devices.append({"name": name, "irq": irq, "settings": {"init": 1, "period_us": 1000}})
    _, ram, _, _, reload, _ = BOARDS[model]
    if (hw.get("pins") or hw.get("dcache") or hw.get("devices", []) != devices
            or hw.get("ram_bank", "Main") != "Main" or hw.get("sdram")
            or hw.get("board") != "SWD-HSI" or hw.get("flash_bytes") != 131072
            or hw.get("ram_bytes") != ram or hw.get("cpu_hz") != (reload + 1) * 500
            or system["kernel"]["tick_hz"] != 500):
        raise ValueError("unexpected guard bench device, clock or memory settings")


def validate_layout(image, case, model):
    if model not in BOARDS or case not in CASES:
        raise ValueError("unknown guard fixture")
    base, size, peer, stack, _, cpu = BOARDS[model]
    if image["simulation"] or image["verified_protected"]:
        raise ValueError("dedicated protected-dev bench image required")
    if image["flash"]["base"] != 0x08000000 or image["flash"]["capacity"] != 131072:
        raise ValueError("unexpected bench Flash plan")
    if (image["ram"]["base"] != base or image["ram"]["capacity"] != size or
            image["cpu"] != cpu or image["ram_bank"] != "Main"):
        raise ValueError("unexpected bench SRAM plan")
    if case == "bench_memory":
        parts = {a["name"]: a["partition"] for a in image["applications"]}
        if (parts["kernel_read"]["ram"] != peer or
                parts["stack"]["stacks"] != [stack]):
            raise ValueError("unexpected isolation fixture layout")


def verify_events(case, raw, image, model):
    base, _, peer, bottom, _, _ = BOARDS[model]
    scenario, count = CASES[case]
    faults = [dict(zip(FIELDS, raw[n:n + 10], strict=True)) for n in range(0, count * 10, 10)]
    if any(raw[count * 10:]):
        raise ValueError("extra diagnostic records")
    for f in faults:
        if f["app"] >= len(image["applications"]) - 1 or f["generation"] == 0:
            raise ValueError(f"unexpected fault owner {f}")
        app = image["applications"][f["app"]]
        f["application"] = app["name"]
        if f["exception_return"] not in (0xfffffffd, 0xffffffed):
            raise ValueError("unexpected exception frame type")
        if app["name"] != "stack" and not any(
                s["flags"] & 1 and s["vma"] <= f["pc"] < s["vma"] + s["file_bytes"]
                for s in app["segments"]):
            raise ValueError(f"saved PC is outside the application text {f}")
    if scenario == 1:
        by_name = {f["application"]: f for f in faults}
        for name, addr in [("kernel_read", base), ("peer_read", peer)]:
            f = by_name[name]
            if f["kind"] != 4 or f["status"] & 0x82 != 0x82 or f["address"] != addr:
                raise ValueError("unexpected memory exception")
        stack = by_name["stack"]
        bounds = by_name["bounds"]
        if (bounds["kind"] != 6 or not bounds["status"] & 0x10000
                or stack["kind"] != 4 or not stack["status"] & 0x12
                or not bottom - 128 <= stack["sp"] < bottom + 128):
            raise ValueError("unexpected bounds or stack exception")
    elif scenario == 2:
        f = faults[0]
        _, _, counter = TIMERS[model]
        if (f["application"] != "untrusted" or f["kind"] != 4 or f["status"] & 0x82 != 0x82
                or f["address"] != counter):
            raise ValueError("unexpected timer exception")
    elif scenario == 3:
        if any(f["generation"] != 3 - i or f["kind"] != 6 or not f["status"] & 0x10000
               or f["application"] != "recorder" for i, f in enumerate(faults)):
            raise ValueError("unexpected sequence of restart generations")
    else:
        if ({f["kind"] for f in faults if f["application"] == "spin"} != {128, 129}
                or any(f["kind"] not in (128, 129) or f["status"] for f in faults)):
            raise ValueError("unexpected budget events")
    return faults


def observe(serial, model, out, folder, image, ranges, case, seconds, halt_check):
    validate_layout(image, case, model)
    address = swd.application_symbol(out, folder, image, "supervisor", "s_bench_report", WORDS * 4)
    info, groups = swd.read_status(serial, model, address, WORDS, seconds, ranges, folder, halt_check)
    if info["systick_load"] != BOARDS[model][4]:
        raise ValueError("expected 500 Hz SysTick")
    scenario, count = CASES[case]
    snapshots = []
    raw = None
    for group in groups:
        valid = []
        for row in group:
            magic, version, fail, rounds, tick, n, tag, commit = row[:8]
            if (magic, version, fail, n, tag) != (0x53534731, 1, 0, count, scenario):
                raise ValueError(f"unexpected guard report {row}")
            if rounds and rounds == commit:
                if raw is not None and row[8:] != raw:
                    raise ValueError("committed fault history changed during sampling")
                raw = row[8:]
                valid.append(dict(rounds=rounds, ticks=tick))
        if not valid:
            raise ValueError(f"no committed snapshot {group[-1]}")
        snapshots.append(valid[-1])
    delta = {key: (snapshots[1][key] - snapshots[0][key]) & 0xffffffff for key in snapshots[0]}
    if any(not 0 < n < 0x80000000 for n in delta.values()):
        raise ValueError("supervisor failed to progress after handling faults")
    faults = verify_events(case, raw, image, model)
    return dict(info, test=case, status_address=hex(address), interval_s=seconds, snapshots=snapshots,
                delta=delta, result="PASS", frequency_measured=False, events=faults,
                monitored="supervisor periods" if scenario == 4 else "heartbeat sequence and generation",
                status="PROTECTED_DEV_UNVERIFIED", verified_protected=False)


def replay(program, result, system):
    """Recheck the public record against the stock fixture and LOAD ranges.

    The live check uses linked executable sections. Public records contain
    only flash ranges, so offline PC membership is deliberately coarser.
    """
    case = result["test"]
    model = result["model"]
    if (case != system["name"] or result["systick_load"] != BOARDS[model][4]
            or result["cfsr"] != 0 or result["vtor"] != "0x8000000"
            or not result["matched_elf"] or result["elf"] != program["elf"]
            or result["frequency_measured"] or result["verified_protected"]
            or result["status"] != "PROTECTED_DEV_UNVERIFIED"):
        raise ValueError("inconsistent guard record")
    scenario, count = CASES[case]
    events = result["events"]
    if len(events) != count:
        raise ValueError("missing or extra diagnostic events")
    parts = program["segments"]
    loads = {int(addr, 16): size for addr, size in parts}
    if len(loads) != len(parts) or len(loads) != len(system["apps"]) + 2:
        raise ValueError("unknown fixture memory partitioning")
    image = {"applications": []}
    owners = []
    edge = 0x08020000
    for index, app in enumerate(system["apps"]):
        size = app["flash_bytes"]
        edge -= size
        if size != 8192 or not 0 < loads.get(edge, 0) <= size:
            raise ValueError("missing application range")
        image["applications"].append(dict(name=app["name"],
            segments=[dict(flags=1, vma=edge, file_bytes=loads[edge])]))
        owners.extend([index] * len(app["threads"]))
    expected = {
        1: [("stack", 4), ("bounds", 6), ("peer_read", 4), ("kernel_read", 4)],
        2: [("untrusted", 4)],
        3: [("recorder", 6)] * 3,
        4: [("stop", 128), ("reset", 128), ("job", 128), ("spin", 129), ("spin", 128)],
    }[scenario]
    raw = []
    for i, f in enumerate(events):
        if (set(f) != set(FIELDS) | {"application"}
                or any(type(f[key]) is not int or not 0 <= f[key] <= 0xffffffff for key in FIELDS)
                or f["thread"] >= len(owners) or f["app"] != owners[f["thread"]]
                or (f["application"], f["kind"]) != expected[i]
                or (scenario != 3 and f["generation"] != 1)
                or (i > 0 and f["tick"] >= events[i-1]["tick"])):
            raise ValueError("invalid guard event, order or owner")
        raw.extend(f[key] for key in FIELDS)
    if scenario == 4 and [f["tick"] for f in events] != [186, 126, 66, 12, 6]:
        raise ValueError("unexpected first budget exhaustion timeline")
    if verify_events(case, raw, image, model) != events:
        raise ValueError("fault history changed")
    for key in ("ticks", "rounds"):
        values = [r[key] for r in result["snapshots"]]
        if len(values) != 2 or not 0 < values[1] - values[0] == result["delta"][key] < (1 << 31):
            raise ValueError("missing supervisor progress")
    if events[0]["tick"] >= result["snapshots"][0]["ticks"]:
        raise ValueError("fault history extends past observation")
