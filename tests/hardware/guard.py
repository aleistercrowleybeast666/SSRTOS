"""Independent checks for the four pin-free, protected-dev F407VE fixtures."""
import swd

CASES = {"bench_memory": (1, 4), "bench_device": (2, 1),
         "bench_recovery": (3, 3), "bench_timing": (4, 5)}
FIELDS = ("kind", "app", "thread", "generation", "tick", "pc", "sp", "status", "address", "exception_return")
WORDS = 8 + 5 * len(FIELDS)


def validate_layout(image, case):
    if image["simulation"] or image["verified_protected"]:
        raise ValueError("dedicated protected-dev bench image required")
    if image["flash"]["base"] != 0x08000000 or image["flash"]["capacity"] != 131072:
        raise ValueError("unexpected bench Flash plan")
    if image["ram"]["base"] != 0x20000000 or image["ram"]["capacity"] != 131072:
        raise ValueError("unexpected bench SRAM plan")
    if case == "bench_memory":
        parts = {a["name"]: a["partition"] for a in image["applications"]}
        if (parts["kernel_read"]["ram"] != 0x2001c000 or
                parts["stack"]["stacks"] != [0x20013000]):
            raise ValueError("unexpected isolation fixture layout")


def verify_events(case, raw, image):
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
        for name, addr in [("kernel_read", 0x20000000), ("peer_read", 0x2001c000)]:
            f = by_name[name]
            if f["kind"] != 4 or f["status"] & 0x82 != 0x82 or f["address"] != addr:
                raise ValueError("unexpected memory exception")
        stack = by_name["stack"]
        bounds = by_name["bounds"]
        if (bounds["kind"] != 6 or not bounds["status"] & 0x10000
                or stack["kind"] != 4 or not stack["status"] & 0x12
                or not 0x20012f80 <= stack["sp"] < 0x20013080):
            raise ValueError("unexpected bounds or stack exception")
    elif scenario == 2:
        f = faults[0]
        if (f["application"] != "untrusted" or f["kind"] != 4 or f["status"] & 0x82 != 0x82
                or f["address"] != 0x40000024):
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
    if model != "STM32F407VET6":
        raise ValueError("guard bench requires F407VE")
    validate_layout(image, case)
    address = swd.application_symbol(out, folder, image, "supervisor", "s_bench_report", WORDS * 4)
    info, groups = swd.read_status(serial, model, address, WORDS, seconds, ranges, folder, halt_check)
    if info["systick_load"] != 31999:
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
    faults = verify_events(case, raw, image)
    return dict(info, test=case, status_address=hex(address), interval_s=seconds, snapshots=snapshots,
                delta=delta, result="PASS", frequency_measured=False, events=faults,
                monitored="supervisor periods" if scenario == 4 else "heartbeat sequence and generation",
                status="PROTECTED_DEV_UNVERIFIED", verified_protected=False)
