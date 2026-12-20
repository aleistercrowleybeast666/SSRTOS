"""Recheck isolated service demonstrations without using external interfaces."""
from typing import Callable, NamedTuple
import swd

# main SRAM base, bytes, nominal clock in Hz
MODELS = {"STM32F407VET6": (0x20000000, 131072, 16000000),
          "STM32G474RCT6": (0x20000000, 98304, 16000000),
          "STM32H743ZIT6": (0x24000000, 524288, 64000000)}
DETAIL = ("commands", "overwritten", "releases", "alarm", "generation", "sampled_peak")
COUNTERS = ("rounds", "ticks", "published", "consumed", "switches")
WORDS = 2 + len(DETAIL) + len(COUNTERS) + 1


def require(ok, reason):
    if not ok:
        raise ValueError("service demonstration: " + reason)


def validate(hw, cfg):
    require(hw["mcu"] in MODELS, "unsupported core")
    _, ram, clock = MODELS[hw["mcu"]]
    require((hw["board"], hw["cpu_hz"], hw["flash_bytes"], hw["ram_bytes"])
            == ("SWD-HSI", clock, 131072, ram) and hw.get("ram_bank", "Main") == "Main"
            and not any(hw.get(k) for k in ("pins", "devices", "icache", "dcache", "sdram")),
            "unexpected board memory, clocks or devices")
    k = cfg["kernel"]
    require(cfg["name"] in PLANS and cfg["mode"] == "Standard"
            and k["tick_hz"] == 1000 and k["recovery"] and k["mpu"] and k["enforce_permissions"]
            and not k.get("tickless"), "unexpected kernel")
    apps = [(a["name"], a["sources"], a["flash_bytes"], a["ram_bytes"],
             [t["stack_bytes"] for t in a["threads"]]) for a in cfg["apps"]]
    if cfg["name"] == "bench_firmware_check":
        require(apps == [("updater", ["updater.rs"], 65536, 32768, [28672])]
                and cfg["apps"][0]["libraries"] == ["update"]
                and not cfg["apps"][0].get("permissions"), "unexpected candidate checker")
        return
    if cfg["name"] == "bench_telemetry":
        require(apps == [("recorder", ["recorder.rs"], 65536, 32768, [30720])]
                and cfg["apps"][0]["libraries"] == ["fat", "udp"]
                and not cfg["apps"][0].get("permissions"), "unexpected recorder")
        return
    require(apps == [("console", ["console.c"], 32768, 16384, [8192]),
                     ("sensor", ["sensor.c"], 8192, 8192, [4096])]
            and not any(a.get("permissions") for a in cfg["apps"]), "invalid app layout")
    s = cfg["services"]
    require(s["watchdog_apps"] == ["sensor"] and s["watchdog_ticks"] == 80
            and s["work_queue"] == 4 and s["shell"] == "console"
            and s["log"] and s["trace"] and s["filesystem"], "unexpected service selection")


def decode(row):
    require(len(row) == WORDS and all(type(n) is int and 0 <= n <= 0xffffffff for n in row),
            "damaged report")
    require(row[0] == 0x53535631 and row[1] == 0, f"magic {row[0]:#x}, failure {row[1]}")
    detail = dict(zip(DETAIL, row[2:]))
    counters = dict(zip(COUNTERS, row[2 + len(DETAIL):]))
    require(detail["commands"] == 49 and detail["overwritten"] == 2
            and detail["releases"] >= 4 and detail["alarm"] == 2
            and detail["generation"] == 3 and 0 < detail["sampled_peak"] < 8192,
            f"incomplete self-test {detail}")
    n = counters["rounds"]
    require(row[-1] == n > 0 and counters["consumed"] == n + 1
            and counters["published"] >= n + 1 and counters["switches"] >= n
            and counters["ticks"] >= 180 + 20 * n, "incoherent progress")
    return detail, counters


def analyze(rows):
    require(len(rows) == 2, "expected two observations")
    (detail, first), (later, last) = map(decode, rows)
    require(detail == later, "inconsistent diagnostics")
    delta = {k: last[k] - first[k] for k in COUNTERS}
    require(all(0 < n < 0x80000000 for n in delta.values())
            and delta["consumed"] == delta["rounds"]
            and delta["published"] >= delta["rounds"], "monitor stalled")
    return dict(services=detail, snapshots=[first, last], delta=delta)


def telemetry(rows):
    require(len(rows) == 2, "expected two batches")
    snapshots, durations = [], []
    for row in rows:
        require(len(row) == 10 and all(type(n) is int and 0 <= n <= 0xffffffff for n in row),
                "damaged telemetry report")
        magic, error, n, ticks, packets, size, total, sectors, duration, commit = row
        require(magic == 0x53535431 and error == 0, f"recorder error {error}")
        require(commit == n > 0 and packets == n * 40 and size == packets * 32
                and 0 < sectors <= 1024 and total == n * sectors and 80 <= duration <= ticks,
                "invalid packet, file or sector counts")
        snapshots.append(dict(rounds=n, ticks=ticks, packets=packets, file_bytes=size, sectors=total))
        durations.append(duration)
    first, last = snapshots
    delta = {k: last[k] - first[k] for k in first}
    require(all(0 < n < 0x80000000 for n in delta.values())
            and rows[1][7] == rows[0][7] and delta["ticks"] >= 580 * delta["rounds"],
            "stalled batch or inconsistent disk traffic")
    return dict(snapshots=snapshots, delta=delta,
                telemetry=dict(batch_ticks=durations, sectors_per_remount=rows[0][7]))


def firmware(rows):
    require(len(rows) == 2, "expected two heartbeats")
    snapshots = []
    for row in rows:
        require(len(row) == 8 and all(type(n) is int and 0 <= n <= 0xffffffff for n in row),
                "damaged update report")
        magic, error, n, ticks, version, length, duration, commit = row
        require(magic == 0x53535531 and error == 0, f"candidate check error {error}")
        require(commit == n > 0 and version == 4 and length == 16
                and 0 < duration <= ticks and ticks >= duration + 250 * (n - 1),
                "invalid acceptance, timing or heartbeat")
        snapshots.append(dict(rounds=n, ticks=ticks))
    first, last = snapshots
    delta = {k: last[k] - first[k] for k in first}
    require(all(0 < n < 0x80000000 for n in delta.values())
            and rows[0][4:7] == rows[1][4:7] and delta["ticks"] >= 250 * delta["rounds"],
            "inconsistent check or stalled application")
    return dict(snapshots=snapshots, delta=delta,
                candidate=dict(version=version, body_bytes=length, check_ticks=duration))


class Plan(NamedTuple):
    owner: str
    symbol: str
    words: int
    counter: int
    ram: int
    stack: int
    decode: Callable[[list], dict]


PLANS = {
    "bench_services": Plan("console", "s_service_report", WORDS, 2 + len(DETAIL), 16384, 8192, analyze),
    "bench_firmware_check": Plan("updater", "UPDATE_REPORT", 8, 2, 32768, 28672, firmware),
    "bench_telemetry": Plan("recorder", "TELEMETRY_REPORT", 10, 2, 32768, 30720, telemetry),
}


def replay(data):
    require(data["model"] in MODELS and data["test"] in PLANS, "wrong model or case")
    plan = PLANS[data["test"]]
    base, ram, hz = MODELS[data["model"]]
    address = int(data["status_address"], 16)
    require(address % 4 == 0 and base + ram - plan.ram <= address <= base + ram - plan.stack - plan.words * 4,
            "report outside private data")
    require(data["systick_load"] == hz // 1000 - 1 and data["matched_elf"]
            and data["cfsr"] == 0 and data["vtor"] == "0x8000000"
            and not data["frequency_measured"] and data["result"] == "PASS",
            "clock or image mismatch")
    checked = plan.decode(data["reports"])
    require(all(data[k] == v for k, v in checked.items()), "derived values changed")
    return checked


def observe(serial, model, out, folder, image, ranges, case, seconds, halt_check):
    plan = PLANS[case]
    address = swd.application_symbol(out, folder, image, plan.owner, plan.symbol, plan.words * 4)
    info, groups = swd.read_status(serial, model, address, plan.words, seconds, ranges, folder, halt_check)
    rows = []
    for group in groups:
        # A non-halting read can straddle a commit. Never ignore a latched failure.
        require(not any(row[1] for row in group), f"self-test error {max(row[1] for row in group)}")
        complete = [row for row in group if row[plan.counter] == row[-1] != 0]
        require(complete, f"no committed report {group[-1]}")
        rows.append(complete[-1])
    data = dict(info, test=case, status_address=hex(address), interval_s=seconds,
                frequency_measured=False, reports=rows, result="PASS", **plan.decode(rows))
    replay(dict(data, model=model))
    return data
