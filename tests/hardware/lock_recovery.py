"""Pin-free Protected mutex contention, fault-stop, restart and Queue isolation."""
from pathlib import Path
import hashlib
import shutil
import subprocess
import tomllib

import stepped

SOURCE = Path(__file__).resolve().parent / "stand" / "lock_recovery"
CASE = "bench_lock_recovery"
FAULT = ("kind", "app", "thread", "generation", "tick", "pc", "sp", "status", "address", "exception_return")
COUNTERS = ("pulse", "denied", "stopped", "generation", "local", "handoffs", "timeouts",
            "wait_ticks", "received", "rejected", "burst_sequence", "proof_sequence")
WORDS = 8 + len(FAULT) + len(COUNTERS) + 1
MAGIC = 0x53534c43


def require(ok, why):
    if not ok:
        raise ValueError(why)


def validate_plan(hw, system):
    board = stepped.NAMES.get(hw.get("mcu"))
    require(board and hw == stepped.layout(board) and
            system == tomllib.loads((SOURCE / "system.toml").read_text(encoding="ascii")),
            "expected exact pin-free mutex fixture, grants, queues and windows")


def materialize(board, dest):
    hw = tomllib.loads((dest / "hardware.toml").read_text(encoding="ascii"))
    require(hw == stepped.layout(board), "expected checked SWD-HSI layout")
    for name in ("worker.c", "beacon.c", "supervisor.c", "stand_plan.h", "system.toml"):
        target = dest / name
        require(target.absolute() == target.resolve(), "redirected lock recovery output")
        shutil.copyfile(SOURCE / name, target)
    validate_plan(hw, tomllib.loads((dest / "system.toml").read_text(encoding="ascii")))
    return dest


def top(model):
    require(model in stepped.NAMES, "unknown lock recovery MCU")
    base = 0x24000000 if model == "STM32H743ZIT6" else 0x20000000
    return base + stepped.layout(stepped.NAMES[model])["ram_bytes"]


def word(value):
    return type(value) is int and 0 <= value < 1 << 32


def check_loads(segments):
    require(len(segments) == 5, "expected two kernel and three application loads")
    prior = 0x08000000
    for i, (address, length) in enumerate(segments):
        require(isinstance(address, str) and word(length) and length > 0, "invalid load entry")
        start = int(address, 16)
        require(address == hex(start) and prior <= start and start + length <= 0x08020000,
                "overlapping or out-of-range load")
        if i == 0:
            require(start == 0x08000000, "wrong reset address")
        if i >= 2:
            require(start == 0x0801a000 + 8192 * (i - 2) and length <= 8192,
                    "wrong application partition")
        prior = start + length
    return segments[-1][1]


def check_site(site, worker_size):
    keys = {"pc", "inject_start", "inject_bytes", "text_bytes", "opcode_le", "worker_sha256"}
    require(isinstance(site, dict) and set(site) == keys and
            all(word(site[k]) for k in ("pc", "inject_start", "inject_bytes", "text_bytes")),
            "invalid injection metadata")
    digest = site["worker_sha256"]
    require(isinstance(digest, str) and len(digest) == 64 and
            all(c in "0123456789abcdef" for c in digest), "missing worker identity")
    lo, pc = site["inject_start"], site["pc"]
    require(site["opcode_le"] == "00de" and pc % 2 == lo % 2 == 0 and
            0x0801e000 <= lo <= pc and pc + 2 <= lo + site["inject_bytes"] <=
            0x0801e000 + site["text_bytes"] <= 0x0801e000 + worker_size,
            "expected the deliberate UDF 0 inside Worker_Inject")


def identify_site(out, image, ranges):
    """Bind the fault to the linked worker label, text and actual LOAD bytes."""
    size = check_loads([(hex(a), len(d)) for a, d in ranges])
    require([a["name"] for a in image["applications"]] == ["worker", "beacon", "supervisor"],
            "wrong recovery image")
    app = image["applications"][0]
    executables = [s for s in app["segments"] if s["flags"] & 1]
    require(len(executables) == 1 and executables[0]["vma"] == 0x0801e000,
            "unexpected worker text layout")
    elf = out / "app_0/app.elf"
    body = ranges[-1][1]
    digest = hashlib.sha256(body).hexdigest()
    require(hashlib.sha256(elf.read_bytes()).hexdigest() == app["elf_sha256"] and
            digest == app["bin_sha256"], "worker ELF or LOAD differs from verified image")
    names = subprocess.check_output(["arm-none-eabi-nm", "-S", elf], text=True, timeout=10)
    label = [line.split() for line in names.splitlines() if line.endswith(" Lock_UdfSite")]
    func = [line.split() for line in names.splitlines() if line.endswith(" Worker_Inject")]
    require(len(label) == len(func) == 1 and len(label[0]) == 3 and len(func[0]) == 4 and
            label[0][1] == "T" and func[0][2] == "t", "missing or ambiguous UDF site")
    pc = int(label[0][0], 16)
    offset = pc - 0x0801e000
    site = dict(pc=pc, inject_start=int(func[0][0], 16), inject_bytes=int(func[0][1], 16),
                text_bytes=executables[0]["file_bytes"], opcode_le=body[offset:offset+2].hex(),
                worker_sha256=digest)
    check_site(site, size)
    return site


def check_fault(event, model, site):
    require(set(event) == set(FAULT) and all(word(x) for x in event.values()),
            "invalid saved fault")
    require((event["kind"], event["app"], event["thread"], event["generation"]) == (6, 0, 2, 1)
            and 64 <= event["tick"] < 104 and event["pc"] == site["pc"]
            and event["status"] == 0x10000 and event["address"] == 0
            and event["exception_return"] == 0xfffffffd, "fault was not the held-lock UDF")
    end = top(model) - 2 * 4096
    require(event["sp"] % 8 == 0 and end - 4096 + 32 <= event["sp"] <= end - 32,
            "fault frame outside low-priority owner's stack")


def check_snapshot(row, model, site):
    require(set(row) == {"rounds", "ticks", "fault", *COUNTERS}
            and all(word(v) for k, v in row.items() if k != "fault"), "invalid lock report")
    check_fault(row["fault"], model, site)
    n = row["rounds"]
    require(n >= 4 and (n-1) * 64 + 48 <= row["ticks"] < n * 64,
            "need four completed frames in the supervisor window")
    require(row["pulse"] == row["denied"] == n and row["stopped"] == row["generation"] == 2
            and row["local"] == n - 3 and row["handoffs"] == row["proof_sequence"] == n - 2
            and row["timeouts"] == 1 and 7 <= row["wait_ticks"] <= 15,
            "heartbeat, lifecycle, contention or timeout mismatch")
    require(row["received"] == 2 * (n-2) and row["burst_sequence"] == 2 * (n-1)
            and row["rejected"] == 4 * (n-2), "bad FIFO, rejected or invalidated publication count")


def snapshots(groups, model, site):
    pair = []
    for group in groups:
        last = None
        for raw in group:
            require(len(raw) == WORDS and all(word(v) for v in raw), "invalid lock report word")
            magic, version, failure, n, tick, records, scenario, commit = raw[:8]
            require(not failure, f"lock recovery assertion {failure:#x}")
            if not commit or commit != n or raw[-1] != commit:
                continue
            require((magic, version, records, scenario) == (MAGIC, 1, 1, 12),
                    "wrong lock recovery report header")
            row = dict(rounds=n, ticks=tick, fault=dict(zip(FAULT, raw[8:18], strict=True)),
                       **dict(zip(COUNTERS, raw[18:-1], strict=True)))
            check_snapshot(row, model, site)
            if last:
                require(last["rounds"] <= n and (last["rounds"] != n or last == row)
                        and last["fault"] == row["fault"] and last["wait_ticks"] == row["wait_ticks"],
                        "lock report regressed, split, or repeated the fault")
            last = row
        require(last is not None, "no complete lock recovery publication")
        pair.append(last)
    return pair


def progress(pair, model, site):
    require(len(pair) == 2, "two observation groups required")
    for row in pair:
        check_snapshot(row, model, site)
    a, b = pair
    require(a["fault"] == b["fault"] and a["wait_ticks"] == b["wait_ticks"],
            "different fault or timeout history")
    keys = ("rounds", "ticks", "pulse", "denied", "local", "handoffs", "received", "rejected",
            "burst_sequence", "proof_sequence")
    delta = {k: b[k] - a[k] for k in keys}
    require(all(0 < v < 1 << 31 for v in delta.values()), "stalled or reset lock recovery workload")
    return delta


def replay(result, model, segments):
    """Recheck counters and the captured instruction witness, without the whole ELF."""
    end = top(model)
    require(result["test"] == CASE and result["result"] == "PASS" and
            result["matched_elf"] is True and result["frequency_measured"] is False and
            result["vtor"] == "0x8000000" and result["cfsr"] == 0 and
            result["systick_load"] == stepped.BOARDS[stepped.NAMES[model]][2] // 500 - 1 and
            result["status_address"] == hex(end - 3 * 16384), "wrong lock fixture identity")
    site = result["fault_site"]
    check_site(site, check_loads(segments))
    change = progress(result["snapshots"], model, site)
    require(result["events"] == [result["snapshots"][1]["fault"]] and change == result["delta"]
            and all(word(v) for v in result["delta"].values()), "wrong lock recovery event or progress")


def observe(serial, model, out, folder, image, ranges, case, seconds, halt_check, *, frozen_trace=None):
    import swd
    require(case == CASE and model in stepped.NAMES and image.get("mode") == "Protected"
            and image.get("simulation") is False, "wrong physical lock fixture")
    site = identify_site(out, image, ranges)
    status = swd.application_symbol(out, folder, image, "supervisor", "s_bench_report", WORDS * 4)
    require(status == top(model) - 3 * 16384, "unexpected supervisor status address")
    info, groups = swd.read_status(serial, model, status, WORDS, seconds, ranges, folder,
                                   halt_check, phase_scan=True, frozen_trace=frozen_trace, bracket_commit=True)
    pair = snapshots(groups, model, site)
    result = dict(info, test=case, status_address=hex(status), interval_s=seconds, snapshots=pair,
                  delta=progress(pair, model, site), result="PASS", frequency_measured=False,
                  events=[pair[1]["fault"]], fault_site=site,
                  monitored="priority donation order, mutex handoff and timeout, owner UDF, "
                  "fault stop, two-slot queue pressure, restart and an independent heartbeat")
    replay(result, model, [(hex(a), len(d)) for a, d in ranges])
    return result
