"""Independent checks for pin-free, Protected M4/M7 fixtures."""
import swd
import clock_bench
import records
import stepped
import adc_window
import lock_recovery
import interval_trace

CASES = {"bench_memory": (1, 4), "bench_device": (2, 1),
         "bench_recovery": (3, 3), "bench_timing": (4, 5), "bench_access": (5, 1),
         "bench_lifecycle": (6, 1), "bench_records": (7, 1), "bench_quota": (8, 3), "bench_dma_recovery": (9, 1), "bench_stepped": (10, 0),
         "bench_adc_window": (11, 0), "bench_lock_recovery": (12, 1),
         "bench_io_trace": (13, 0), "bench_lock_trace": (14, 1), "bench_adc_trace": (15, 0)}
FIELDS = ("kind", "app", "thread", "generation", "tick", "pc", "sp", "status", "address", "exception_return")
WORDS = 8 + 5 * len(FIELDS)


# AXI / main SRAM base, bytes, first domain, stack guard, SysTick, CPU.
# Independent of fixture generation and of the linker script.
BOARDS = {
    "STM32F407VET6": (0x20000000, 131072, 0x2001c000, 0x20013000, 31999, "cortex-m4"),
    "STM32G474RCT6": (0x20000000, 98304, 0x20016000, 0x20011000, 31999, "cortex-m4"),
    "STM32G474RET6": (0x20000000, 98304, 0x20016000, 0x20011000, 31999, "cortex-m4"),
    "STM32H743ZIT6": (0x24000000, 524288, 0x2407c000, 0x24073000, 127999, "cortex-m7"),
}

# Pin-free counters supported by the individual platform backends.
TIMERS = {
    "STM32F407VET6": ("TIM2", 28, 0x40000024),
    "STM32G474RCT6": ("TIM1", 25, 0x40012C24),
    "STM32G474RET6": ("TIM1", 25, 0x40012C24),
    "STM32H743ZIT6": ("TIM1", 25, 0x40010024),
}


def check_profile(model, case):
    if model not in BOARDS or case not in CASES:
        raise ValueError("unknown guard fixture")
    if model == "STM32G474RET6" and case not in (
            "bench_memory", "bench_timing", "bench_quota", "bench_access",
            "bench_recovery", "bench_lifecycle", "bench_records"):
        raise ValueError("unsupported G474RE guard fixture")


def validate_plan(hw, system):
    model = hw["mcu"]
    check_profile(model, system["name"])
    if model == "STM32G474RET6" and (hw.get("package") != "LQFP64" or "clock" in hw or
            hw.get("icache") or hw.get("vendor") or hw.get("remap") or hw.get("bindings")):
        raise ValueError("G474RE requires the pin-free HSI fixture")
    if system["mode"] != "Protected":
        raise ValueError("unknown guard fixture")
    if system["name"] in interval_trace.FIXTURES:
        return interval_trace.validate_plan(hw, system)
    if system["name"] == "bench_lock_recovery":
        return lock_recovery.validate_plan(hw, system)
    if system["name"] == "bench_adc_window":
        return adc_window.validate_plan(hw, system)
    if system["name"] == "bench_stepped":
        return stepped.validate_plan(hw, system)
    name, irq, _ = TIMERS[model]
    devices = []
    if system["name"] == "bench_device":
        devices.append({"name": name, "irq": irq, "settings": {"init": 1, "period_us": 1000}})
    if system["name"] == "bench_dma_recovery":
        routes = {"STM32F407VET6": "DMA1_Stream6_Channel4",
                  "STM32G474RCT6": "DMA1_Channel1_DMAMUX1_Request27",
                  "STM32H743ZIT6": "DMA1_Stream0_DMAMUX1_Request44"}
        devices.append(dict(name="USART2", irq=38, dma=routes[model],
                            settings=dict(init=1, internal_test=1, baud=4800)))
        worker, peer = system["apps"]
        grant = dict(device="USART2", rights=["write", "dma"], first=0, last=0, exclusive=True)
        if (worker.get("permissions") != [grant] or peer.get("permissions")
                or not worker["threads"][0].get("notify")):
            raise ValueError("unexpected DMA lifecycle rights")
    _, ram, _, _, reload, _ = BOARDS[model]
    board = "SWD-HSI"
    if "clock" in hw:
        p = clock_bench.PLANS[model]
        if system["name"] != "bench_quota" or hw["clock"] != p.config:
            raise ValueError("unreviewed guard clock plan")
        board, reload = "SWD-PLL", p.cpu // 500 - 1
    if (hw.get("pins") or hw.get("dcache") or hw.get("devices", []) != devices
            or hw.get("ram_bank", "Main") != "Main" or hw.get("sdram")
            or hw.get("board") != board or hw.get("flash_bytes") != 131072
            or hw.get("ram_bytes") != ram or hw.get("cpu_hz") != (reload + 1) * 500
            or system["kernel"]["tick_hz"] != 500):
        raise ValueError("unexpected guard bench device, clock or memory settings")


def validate_layout(image, case, model):
    check_profile(model, case)
    if model == "STM32G474RET6" and image.get("clock_tree", {}).get("source") != "HSI":
        raise ValueError("G474RE requires an HSI image")
    base, size, peer, stack, _, cpu = BOARDS[model]
    if image["simulation"] or image.get("mode") != "Protected":
        raise ValueError("dedicated Protected bench image required")
    pll = clock_bench.profile(model, image)
    if pll and case != "bench_quota":
        raise ValueError("unexpected PLL profile")
    if image.get("time_enforcement") != dict(source="TIM5_CH1", billing="dispatch intervals", irq=50,
            unit_counts=pll.counter // 500 if pll else BOARDS[model][4] + 1, forced_compare_vector=True, hardware_status="UNKNOWN",
            proven_stop_bound=None):
        raise ValueError("missing physical budget compare")
    if case == "bench_quota" or case in interval_trace.FIXTURES:
        trace = image.get("budget_trace")
        if (not trace or trace.get("bytes") != 16480 or trace.get("format") != "SSBT1"
                or trace.get("capacity") != 512 or trace.get("source") != "TIM5_CH1"
                or not base <= trace["address"] < trace["address"] + trace["bytes"] <= base + size
                or trace["address"] % 4):
            raise ValueError("invalid privileged budget trace layout")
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
    elif scenario in (6, 9):
        f = faults[0]
        if (f["application"] != "worker" or f["thread"] != 0 or f["generation"] != 1
                or f["kind"] != 6 or not f["status"] & 0x10000 or not 200 <= f["tick"] < 220):
            raise ValueError("expected a single pre-restart worker UsageFault in frame 6")
    elif scenario in (5, 7):
        f = faults[0]
        if (f["application"] != "candidate" or f["thread"] != 1 or f["generation"] != 1
                or f["kind"] != 6 or not f["status"] & 0x10000 or not 260 <= f["tick"] < 280):
            raise ValueError("expected a single candidate UsageFault in frame 5")
    else:
        if ({f["kind"] for f in faults if f["application"] == "spin"} != {128, 129}
                or any(f["kind"] not in (128, 129) or f["status"] for f in faults)):
            raise ValueError("unexpected budget events")
    return faults


ACCESS_WORDS = 23


def validate_access(snapshot):
    expected = {"rounds", "ticks", "acknowledged_denials", "queue", "state", "after_stop"}
    if set(snapshot) != expected or any(type(v) is not int or not 0 <= v < 2**32 for v in snapshot.values()):
        raise ValueError("malformed isolation report")
    n = snapshot["rounds"]
    if (n < 25 or not 40 <= snapshot["ticks"] - 60 * (n - 1) < 60
            or snapshot["acknowledged_denials"] != 36 or snapshot["queue"] != n
            or snapshot["state"] != (0xffffffff ^ n) or snapshot["after_stop"] != n - 5):
        raise ValueError("inconsistent IPC or recovery counters")


def access_snapshots(groups):
    snapshots = []
    previous = None
    for group in groups:
        valid = []
        for row in group:
            magic, version, failure, n, ticks, records, scenario, commit = row[:8]
            if (magic, version, failure, records, scenario) != (0x53534732, 2, 0, 1, 5):
                raise ValueError(f"unexpected IPC guard header {row[:8]}")
            if not n or commit != n or row[-1] != n:
                continue
            if previous is not None and previous != row[8:18]:
                raise ValueError("fault history changed")
            previous = row[8:18]
            snap = dict(rounds=n, ticks=ticks, acknowledged_denials=row[18],
                        queue=row[19], state=row[20], after_stop=row[21])
            validate_access(snap)
            valid.append(snap)
        if not valid:
            raise ValueError("no coherent isolation snapshot")
        snapshots.append(valid[-1])
    return snapshots, previous


LIFECYCLE_WORDS = 24


DMA_FIELDS = ("fresh", "busy", "success", "timeouts", "held", "denied")


def validate_lifecycle(snapshot, dma=False):
    expected = {"rounds", "ticks", "paused", "resumed", "cleaned", "generation", "pulse"}
    if dma:
        expected.update(DMA_FIELDS)
    if set(snapshot) != expected or any(type(v) is not int or not 0 <= v < 2**32 for v in snapshot.values()):
        raise ValueError("malformed lifecycle report")
    n = snapshot["rounds"]
    if (n < 25 or not 20 <= snapshot["ticks"] - 40 * (n - 1) < 40
            or snapshot["paused"] != 2 or snapshot["resumed"] != 2
            or snapshot["cleaned"] != 3 or snapshot["generation"] != 4
            or snapshot["pulse"] != n - 11):
        raise ValueError("unexpected lifecycle counters")
    if dma:
        local = n - 11
        counters = (4, 2, 2 + (local - 1) // 2, local // 2, 1, n)
        if tuple(snapshot[key] for key in DMA_FIELDS) != counters:
            raise ValueError("incorrect TX DMA completion, timeout, cleanup or authorization counts")


def lifecycle_snapshots(groups, dma=False):
    header = (0x53534439, 1, 0, 1, 9) if dma else (0x53534733, 3, 0, 1, 6)
    snapshots = []
    history = None
    for group in groups:
        valid = []
        for row in group:
            if len(row) != LIFECYCLE_WORDS + (len(DMA_FIELDS) if dma else 0):
                raise ValueError("truncated lifecycle report")
            magic, version, failure, n, ticks, records, scenario, commit = row[:8]
            if (magic, version, failure, records, scenario) != header:
                raise ValueError(f"unexpected lifecycle header {row[:8]}")
            if not n or commit != n or row[-1] != n:
                continue
            if history is not None and history != row[8:18]:
                raise ValueError("lifecycle fault record changed")
            history = row[8:18]
            snap = dict(rounds=n, ticks=ticks, paused=row[18], resumed=row[19],
                        cleaned=row[20], generation=row[21], pulse=row[22])
            if dma:
                snap.update(zip(DMA_FIELDS, row[23:-1], strict=True))
            validate_lifecycle(snap, dma)
            valid.append(snap)
        if not valid:
            raise ValueError("no coherent lifecycle snapshot")
        snapshots.append(valid[-1])
    if len(snapshots) != 2:
        raise ValueError("two lifecycle snapshots required")
    return snapshots, history


def check_instruction(pc, ranges):
    opcodes = [data[pc-base:pc-base+2] for base, data in ranges
               if base <= pc and pc+2 <= base + len(data)]
    if pc % 2 or opcodes != [b"\x00\xde"]:
        raise ValueError("recorded PC must point to the deliberate UDF 0")


def observe_partition(serial, model, out, folder, image, ranges, case, seconds, halt_check):
    lifecycle = case in ("bench_lifecycle", "bench_dma_recovery")
    count, decoder = {
        "bench_lifecycle": (LIFECYCLE_WORDS, lifecycle_snapshots),
        "bench_dma_recovery": (LIFECYCLE_WORDS + len(DMA_FIELDS), lambda rows: lifecycle_snapshots(rows, True)),
        "bench_access": (ACCESS_WORDS, access_snapshots),
        "bench_records": (records.WORDS, records.snapshots),
    }[case]
    address = swd.application_symbol(out, folder, image, "supervisor", "s_bench_report", count * 4)
    # All four reports use word 7 as the final commit and duplicate it
    # in their last word. Reject a changing publication before decoding.
    info, groups = swd.read_status(serial, model, address, count, seconds, ranges, folder, halt_check,
                                   phase_scan=True, bracket_commit=True)
    if info["systick_load"] != BOARDS[model][4]:
        raise ValueError("expected 500 Hz SysTick")
    snapshots, raw = decoder(groups)
    check_instruction(raw[5], ranges)
    keys = ("rounds", "ticks", "pulse") if lifecycle else ("rounds", "ticks", "after_stop", "queue")
    delta = {key: snapshots[1][key] - snapshots[0][key] for key in keys}
    if not all(0 < n < 2**31 for n in delta.values()):
        raise ValueError("IPC sequence did not progress")
    return dict(info, test=case, status_address=hex(address), interval_s=seconds, snapshots=snapshots,
                delta=delta, result="PASS", frequency_measured=False, events=verify_events(case, raw, image, model),
                monitored=("UART DMA during pause, UDF, restart, stop and timeout reuse" if case == "bench_dma_recovery"
                           else "pause, resume, fault, start, restart, stop and generation-4 pulses" if lifecycle
                           else "independent Queue and State delivery after candidate stop"),
                status="PROTECTED", mode="Protected")


def observe(serial, model, out, folder, image, ranges, case, seconds, halt_check):
    validate_layout(image, case, model)
    if case == "bench_quota":
        import quota
        data = quota.observe(serial, model, out, folder, image, ranges, case, seconds, halt_check)
        return dict(data, status="PROTECTED", mode="Protected")
    if case in interval_trace.FIXTURES:
        data = interval_trace.observe(serial, model, out, folder, image, ranges, case, seconds, halt_check)
        return dict(data, status="PROTECTED", mode="Protected")
    decoders = {"bench_stepped": stepped, "bench_adc_window": adc_window, "bench_lock_recovery": lock_recovery}
    if case in decoders:
        module = decoders[case]
        data = module.observe(serial, model, out, folder, image, ranges, case, seconds, halt_check)
        return dict(data, status="PROTECTED", mode="Protected")
    if case in ("bench_access", "bench_lifecycle", "bench_dma_recovery", "bench_records"):
        return observe_partition(serial, model, out, folder, image, ranges, case, seconds, halt_check)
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
                status="PROTECTED", mode="Protected")


def replay(program, result, system):
    """Recheck the public record against the stock fixture and LOAD ranges.

    The live check uses linked executable sections. Public records contain
    only flash ranges, so offline PC membership is deliberately coarser.
    """
    case = result["test"]
    model = result["model"]
    if model == "STM32G474RET6":
        check_profile(model, case)
        if (program.get("model") != model or program.get("mode") != "Protected" or
                any(row.get("board") != model + "@SWD-HSI" or row.get("flash_kib_observed") != 512
                    for row in (program, result)) or "pll_registers" in result):
            raise ValueError("G474RE requires its own matched HSI observation")
    # Legacy labels are accepted only for replay of the old public records.
    if program.get("status") == "PROTECTED_DEV_UNVERIFIED":
        valid = (result.get("status") == program["status"] and program.get("verified_protected") is False
                 and result.get("verified_protected") is False and "artifact" not in program)
    else:
        valid = (program.get("mode") == result.get("mode") == "Protected"
                 and program.get("status") == result.get("status") == "PROTECTED"
                 and program.get("artifact") == "PASS" and bool(program.get("lean_theorems")))
    pll = clock_bench.confirmed(result, model)
    if pll and (case != "bench_quota" or program["board"] != model + "@SWD-PLL"):
        raise ValueError("unexpected PLL guard replay")
    reload = pll.cpu // 500 - 1 if pll else BOARDS[model][4]
    if (not valid or case != system["name"] or result["systick_load"] != reload
            or result["cfsr"] != 0 or result["vtor"] != "0x8000000"
            or not result["matched_elf"] or result["elf"] != program["elf"]
            or result["frequency_measured"]):
        raise ValueError("inconsistent guard record")
    scenario, count = CASES[case]
    if "publication_checks" in result:
        groups = result["publication_checks"]
        expected = 2 if result["halted_for_snapshots"] else 32
        if (scenario not in (5, 6, 7, 9, 10, 11, 12, 13, 14, 15) or not isinstance(groups, list) or len(groups) != 2
                or not all(isinstance(g, dict) and set(g) == {"attempts", "stable"}
                           and type(g["attempts"]) is type(g["stable"]) is int
                           and 0 < g["stable"] <= g["attempts"] == expected for g in groups)):
            raise ValueError("inconsistent publication sampling history")
    events = result["events"]
    if len(events) != count:
        raise ValueError("missing or extra diagnostic events")
    if case in interval_trace.FIXTURES:
        interval_trace.replay(result, model, program["segments"], system)
        return
    if scenario == 8:
        import quota
        quota.replay(result, model, program["segments"])
        return
    if scenario == 12:
        lock_recovery.replay(result, model, program["segments"])
        return
    if scenario in (10, 11):
        (stepped if scenario == 10 else adc_window).replay(result, model)
        return
    parts = program["segments"]
    loads = {int(addr, 16): size for addr, size in parts}
    if len(loads) != len(parts):
        raise ValueError("duplicate physical LOAD address")
    # A full Rust application slot can share a PT_LOAD with the next
    # application. Split only at the configured edge for this exact fixture.
    if (scenario == 7 and 0x801e000 not in loads
            and 8192 < loads.get(0x801c000, 0) <= 16384):
        loads[0x801e000] = loads[0x801c000] - 8192
        loads[0x801c000] = 8192
    if len(loads) != len(system["apps"]) + 2:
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
        5: [("candidate", 6)],
        6: [("worker", 6)],
        9: [("worker", 6)],
        7: [("candidate", 6)],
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
    if scenario == 4:
        ticks = [f["tick"] for f in events]
        if program.get("status") == "PROTECTED_DEV_UNVERIFIED":
            if ticks != [186, 126, 66, 12, 6]:
                raise ValueError("unexpected historical sampling timeline")
        else:
            # Wall tick position is not consumed CPU time. Every forced
            # stop must occur within the first assigned 60-tick slot.
            for tick, start, granted in zip(ticks, (180, 120, 60, 0, 0), (6, 6, 6, 12, 6)):
                if not start + granted - 1 <= tick < start + 60:
                    raise ValueError("budget event outside the first assigned slot")
    if verify_events(case, raw, image, model) != events:
        raise ValueError("fault history changed")
    if scenario in (6, 9):
        for snapshot in result["snapshots"]:
            validate_lifecycle(snapshot, scenario == 9)
        delta = result["delta"]
        if set(delta) != {"rounds", "ticks", "pulse"} or delta["pulse"] != delta["rounds"]:
            raise ValueError("invalid generation-4 progress")
    if scenario in (5, 7):
        for snapshot in result["snapshots"]:
            (validate_access if scenario == 5 else records.validate)(snapshot)
        delta = result["delta"]
        if (set(delta) != {"rounds", "ticks", "after_stop", "queue"}
                or not delta["after_stop"] == delta["queue"] == delta["rounds"]):
            raise ValueError("invalid progress after stop")
    for key in ("ticks", "rounds"):
        values = [r[key] for r in result["snapshots"]]
        if len(values) != 2 or not 0 < values[1] - values[0] == result["delta"][key] < (1 << 31):
            raise ValueError("missing supervisor progress")
    if events[0]["tick"] >= result["snapshots"][0]["ticks"]:
        raise ValueError("fault history extends past observation")
