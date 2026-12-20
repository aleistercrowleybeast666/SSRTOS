"""Offline bench contract. No calls to a target, debugger or serial device."""
from pathlib import Path
from copy import deepcopy
import hashlib
from types import SimpleNamespace
import json
import re
import struct
import sys
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parents[2]
HARDWARE = ROOT / "tests/hardware"
sys.path.insert(0, str(HARDWARE))
import accept
import control_loop
import guard
import job_trace
import latency
import service_probe
import service_load
import prepare
import swd
import schedule_trace


def rejects(fn):
    try:
        fn()
    except (ValueError, SystemExit):
        return
    raise AssertionError("invalid board or ELF plan accepted")


def check_acceptance(folder):
    options = dict(board="f407ve", cases=["realtime"], seconds=1.0, execute=True,
                   confirm="STM32F407VET6@SWD-HSI", probe="FAKE_DAP",
                   protected_dev=False, observe_only=False, halt_check=False)
    def check(**override):
        accept.validate_options(SimpleNamespace(**(options | override)))
    check()
    check(execute=False, confirm=None, probe=None)
    check(cases=["endurance"], execute=False)
    check(cases=["memory"], protected_dev=True)
    for bad in (dict(board="g474rc"), dict(confirm=""), dict(probe=None),
                dict(probe="in valid"), dict(seconds=0), dict(seconds=float("nan")),
                dict(cases=["endurance"], halt_check=True), dict(cases=["endurance", "timer"]),
                dict(cases=["device"]), dict(cases=["realtime"] * 2),
                dict(cases=["frames", "events"], observe_only=True)):
        rejects(lambda: check(**bad))
    for board in accept.BOARDS:
        for case in accept.CASES:
            p = prepare.prepare(board, case, folder)
            assert accept.fixture(board, case, folder) == p
    sample = folder / "h743zi-adc/hardware.toml"
    sample.write_bytes(sample.read_bytes()+b'\n[pins]\nPA0="GPIO_Output"\n')
    rejects(lambda: accept.fixture("h743zi", "adc", folder))
    program = folder / "g474rc-realtime/control.c"
    program.write_bytes(program.read_bytes()+b"\n/* changed */\n")
    rejects(lambda: accept.fixture("g474rc", "realtime", folder))
    data = dict(test="bench_realtime", matched_elf=True, result="PASS", elf="abc",
                cfsr=0, delta={"ticks": 80, "rounds": 2})
    accept.validate_observation("realtime", "g474rc", data, "abc")
    for bad in (dict(elf="abc0"), dict(test="bench_frames"), dict(cfsr=1), dict(result="PARTIAL"),
                dict(matched_elf=False), dict(delta={}), dict(delta={"ticks": 0}), dict(delta={"rounds": 0xffffffff})):
        rejects(lambda: accept.validate_observation("realtime", "g474rc", data | bad, "abc"))
    live = dict(data, test="bench_core", halted_before_sampling=False,
                halted_for_snapshots=False, coherent_samples=[2, 4])
    accept.validate_observation("endurance", "h743zi", live, "abc")
    for changed in (dict(test="bench_jobs"), dict(halted_before_sampling=True),
                    dict(halted_for_snapshots=True), dict(coherent_samples=[2, 1])):
        rejects(lambda: accept.validate_observation("endurance", "h743zi", live | changed, "abc"))
    print(f"PASS {len(accept.BOARDS) * len(accept.CASES)} pin-free fixture comparisons and 25 selection, identity and result controls")


def check_isolation_reader():
    def row(n):
        return [0x53534732, 2, 0, n, 60*(n-1)+41, 1, 5, n, 6, 1, 1, 1, 261, 0x801c084,
                0x2001bfa8, 0x10000, 0, 0xfffffffd, 36, n, 0xffffffff ^ n, n-5, n]
    good = row(25)
    later = row(31)
    for index in [0, 1, 2, 3, 4, 5, 6, 7, 8, 13, 18, 19, 20, 21, 22]:
        bad = good.copy()
        bad[index] ^= 1 if index != 4 else 64
        rejects(lambda: guard.access_snapshots([[bad], [later]]))
    torn = good.copy()
    torn[-1] = 24
    snaps, words = guard.access_snapshots([[torn, good], [later]])
    assert words == good[8:18] and [s["rounds"] for s in snaps] == [25, 31]
    rejects(lambda: guard.access_snapshots([[row(24)], [later]]))
    text = [(0x801c080, bytes.fromhex("0000000000de7047"))]
    guard.check_instruction(words[5], text)
    for pc in (0x801c081, 0x801c082, 0x801c086, 0x801c088):
        rejects(lambda: guard.check_instruction(pc, text))
    rejects(lambda: guard.check_instruction(words[5], text + text))
    print("PASS IPC snapshot reader and 21 invalid reports or instruction sites")


def check_ranges():
    def elf(base, n, offset=96):
        buf = bytearray(112)
        buf[:6] = b"\x7fELF\x01\x01"
        struct.pack_into("<I", buf, 28, 52)
        struct.pack_into("<HH", buf, 42, 32, 1)
        struct.pack_into("<5I", buf, 52, 1, offset, base, base, n)
        return buf
    part = "STM32G474RCT6"
    def verify(buf):
        return swd.flash_ranges(buf, part, 262144)
    base = 0x08000000
    assert verify(elf(base, 16)) == [(base, bytes(16))]
    for bad in [elf(0, 8), elf(base, 17), elf(base + 0x20000, 4), elf(base, 0), elf(base, 4, 111)]:
        rejects(lambda: verify(bad))
    rejects(lambda: swd.flash_ranges(elf(base, 4), part, 524288))
    rejects(lambda: swd.interface("invalid probe"))
    for model in swd.DEVICES:
        plan = swd.program_command("BENCH", model)[-1]
        assert plan.index("CPU mismatch") < plan.index("reset halt") < plan.index("Flash density")
        assert plan.index("Flash read or write protection active") < plan.index("flash write_image erase")
        assert plan.index("verify_image") < plan.index("reset run")
        assert "mass_erase" not in plan and "unlock" not in plan
        read = swd.memory_command("BENCH", model)[-1]
        assert all(x not in read for x in ("halt", "reset", "write_memory", "mww "))


def check_projects(folder):
    for board, tests in [
        ("f407ve", ["boot", "core", "adc", "timer", "soak", "latency", "compact", "services", "telemetry", "firmware_check", "service_load", "control_loop", "realtime", "partition", "observer", "frames", "blocks", "events", "benchmark", "oled", "uart", "bxcan", "dma", *prepare.GUARD]),
        ("g474rc", ["boot", "core", "adc", "timer", "soak", "latency", "compact", "services", "telemetry", "firmware_check", "service_load", "control_loop", "realtime", "partition", "observer", "frames", "blocks", "events", "benchmark", "fdcan", "dma", *prepare.GUARD]),
        ("h743zi", ["boot", "core", "adc", "timer", "soak", "latency", "compact", "services", "telemetry", "firmware_check", "service_load", "control_loop", "realtime", "partition", "observer", "frames", "blocks", "events", "benchmark", "fdcan", "qspi", "uart", "dma", *prepare.GUARD]),
    ]:
        for case in tests:
            p = prepare.prepare(board, case, folder)
            system = tomllib.loads((p / "system.toml").read_text())
            hardware = tomllib.loads((p / "hardware.toml").read_text())
            assert hardware["mcu"] == prepare.BOARDS[board][0]
            for app in system["apps"]:
                assert all((p / src).is_file() for src in app["sources"])
            assert (system["mode"] == "Protected") == (case in prepare.GUARD)
            if case not in ("oled", "qspi", "uart", "bxcan"):
                assert not hardware.get("pins")
            if case in prepare.GUARD or case in ("benchmark", "dma", "adc", "latency", "compact", "services", "telemetry", "firmware_check", "service_load", "control_loop", "realtime", "partition", "observer", "frames", "blocks", "events"):
                assert hardware["flash_bytes"] == 131072
            if case in prepare.GUARD:
                assert system["name"] in guard.CASES
                guard.validate_plan(hardware, system)
                for wrong in ({"flash_bytes": 262144}, {"pins": {"PA8": "TIM1_CH1"}},
                              {"dcache": True}, {"ram_bank": "Dtcm"}, {"cpu_hz": 1000000}):
                    rejects(lambda: guard.validate_plan(hardware | wrong, system))
                if case == "device":
                    timer, irq, address = guard.TIMERS[hardware["mcu"]]
                    wrong = dict(hardware["devices"][0], name="TIM1" if timer == "TIM2" else "TIM2")
                    rejects(lambda: guard.validate_plan(hardware | {"devices": [wrong]}, system))
                    assert hardware["devices"][0]["irq"] == irq
                    assert system["apps"][1]["permissions"][0]["device"] == timer
                    plan = (p / "stand_plan.h").read_text()
                    assert f"SS_DEVICE_{timer}" in plan and f"0x{address:08x}u" in plan
                assert system["build"]["lean"] and not system["build"]["lto"]
            if case == "oled":
                assert hardware["pins"] == {"PB10": "I2C2_SCL", "PB11": "I2C2_SDA"}
                assert "0xafu" not in (p / "oled.c").read_text().lower()
            if case == "uart":
                assert hardware["pins"] == {"PA9": "USART1_TX", "PA10": "USART1_RX"}
            if case == "dma":
                dev, = hardware["devices"]
                assert dev["name"] == "USART2" and dev["dma"] and dev["settings"]["internal_test"] == 1
                assert hardware.get("dcache", False) == (board == "h743zi")
            if case == "adc":
                adc, irq, endpoint, timer, irq_timer = prepare.ANALOG[board]
                unit, counter = hardware["devices"]
                assert unit == {"name":adc, "irq":irq, "settings":{"init":1, "vrefint":1}}
                assert counter == {"name":timer, "irq":irq_timer, "settings":{"init":1, "period_us":60000}}
                grant, tick = system["apps"][0]["permissions"]
                assert grant == {"device":adc, "rights":["read"], "first":endpoint, "last":endpoint}
                assert tick == {"device":timer, "rights":["read"]}
            if case == "observer":
                assert system["services"]["debug_snapshot"] and system["kernel"]["mpu"]
                assert system["name"] == "bench_observer" and system["services"]["shell"] == "console"
                assert not hardware.get("dcache") and not hardware.get("devices")
            if case == "control_loop":
                control_loop.validate(hardware, system)
                for altered in ({"windows": []}, {"connections": []}, {"mode": "Protected"}):
                    rejects(lambda: control_loop.validate(hardware, system | altered))
                for name in ("plant.c", "control.c"):
                    assert (p/name).read_bytes() == (ROOT/"examples"/"control_loop"/name).read_bytes()
            if case == "service_load":
                service_load.validate(hardware, system)
                rejects(lambda: service_load.validate(hardware, system | {"windows": []}))
                for name in ("updater.rs", "fixture.rs"):
                    assert (p/name).read_bytes() == (ROOT/"examples"/"firmware_check"/name).read_bytes()
            if case == "partition":
                assert system["kernel"]["schedule_trace"] and system["kernel"]["mpu"]
                assert not hardware.get("dcache") and not hardware.get("devices")
                assert system["name"] == "bench_partition"
            if case == "events":
                assert system["apps"][0]["sources"] == ["source.c","consumers.rs"]
                assert sum(len(o.get("links", [])) for o in system["apps"][0]["ipc"]) == 7
                assert system["name"] == "bench_events"
            if case == "blocks":
                assert system["apps"][0]["sources"] == ["source.c", "transform.rs"]
                assert system["name"] == "bench_blocks" and system["kernel"]["mpu"]
            if case == "frames":
                assert system["apps"][0]["sources"] == ["frames.c", "responder.rs"]
                assert len(system["apps"][0]["ipc"][0]["members"]) == 5
                assert system["name"] == "bench_frames"
            if system["name"] in service_probe.PLANS:
                service_probe.validate(hardware, system)
                rejects(lambda: service_probe.validate(hardware | {"pins": {"PA1": "GPIO"}}, system))
                rejects(lambda: service_probe.validate(hardware, system | {"mode": "Protected"}))
            if case in ("latency", "compact"):
                latency.validate(hardware, system)
                rejects(lambda: latency.validate(hardware | {"icache": True}, system))
                rejects(lambda: latency.validate(hardware, system | {"mode": "Protected"}))
            if case == "realtime":
                costs = system["kernel"]["latency"]
                assert costs["min_cpu_hz"] * 16 == hardware["cpu_hz"] * 15
                assert costs["tick_body_cycles"] * 6400 == hardware["cpu_hz"]
                assert not hardware.get("dcache", False) and system["build"]["lean"]
            if case == "bxcan":
                assert hardware["pins"] == {"PB8": "CAN1_RX"}
            if case in ("fdcan", "bxcan"):
                assert hardware["devices"][0]["settings"]["external"] == 0
    for board, case in [("h743zi", "bxcan"), ("g474rc", "uart"), ("f103c8", "dma"), ("h743zi", "oled"), ("f407ve", "fdcan"), ("g474rc", "qspi"), ("g474re", "memory")]:
        rejects(lambda: prepare.prepare(board, case, folder))
    (folder / "f103c8-boot").mkdir()
    rejects(lambda: prepare.prepare("f103c8", "boot", folder))


def check_archive():
    reports = list((HARDWARE / "results").glob("*.json"))
    seen = set()
    for file in reports:
        row = json.loads(file.read_bytes())
        flashed, observed = row["program"], row["observation"]
        assert row["hardware"] and flashed["verified"] and observed["matched_elf"]
        assert "probe" not in flashed and "probe" not in observed
        assert flashed["rdp"] == "aa" and not flashed["write_protection"]
        assert observed["result"] == "PASS" and observed["cfsr"] == 0
        for k in ("elf", "board", "model", "cpuid", "idcode", "flash_kib_observed"):
            assert flashed[k] == observed[k]
        assert re.fullmatch("[0-9a-f]{64}", flashed["elf"])
        model = flashed["model"]
        part = swd.DEVICES[model]
        assert (int(flashed["cpuid"], 16) >> 4) & 4095 == part.part
        assert int(flashed["idcode"], 16) & 4095 == part.device
        for addr, length in flashed["segments"]:
            maximum = 128 if model == "STM32G474RCT6" else part.kib
            assert 0x8000000 <= int(addr, 16) < int(addr, 16) + length <= 0x8000000 + maximum * 1024
        if "snapshots" in observed:
            first, second = observed["snapshots"]
            for name in (observed["delta"] if observed.get("test") == "bench_access" else first):
                assert (second[name] - first[name]) & 0xffffffff == observed["delta"][name] > 0
        case = observed.get("test")
        if case == "bench_realtime":
            assert (observed["period_ticks"], observed["tick_hz"], observed["jobs_per_frame"]) == (40, 500, 2)
            assert observed["sampled_deadline_misses"] == observed["sampled_exhaustions"] == 0
            assert not observed["physical_wcet_proven"] and len(observed["snapshots"]) == 2
            for snap in observed["snapshots"]:
                assert snap["sequence"] == snap["rounds"] > 0
                assert (snap["ticks"] - 40 * (snap["rounds"] - 1)) % (1 << 32) < 32
        if case == "bench_timer":
            assert observed["timer"] == ("TIM2" if model == "STM32F407VET6" else "TIM1")
            assert observed["channel"] == 1 and not observed["routed_pads"]
            assert observed["internal_compare"] and not observed["external_waveform_measured"]
            assert observed["peer_checks_per_publication"] == 6
            assert len(observed["batches"]) == len(observed["snapshots"]) == 2
            for batch, snap in zip(observed["batches"], observed["snapshots"]):
                count = batch["rounds"]
                assert count == snap["rounds"] > 0 and snap["peer_sequence"] > 0
                period = 1000 + 250 * (count % 4)
                assert batch["period_us"] == period and batch["pulse_us"] == period * (1 + count % 7) // 8
                assert 0 <= batch["stopped"] < period and batch["compared"] == batch["updated"] == 1
        if case == "bench_adc":
            adc, endpoint, timer = {
                "STM32F407VET6": ("ADC1", 17, "TIM2"),
                "STM32G474RCT6": ("ADC1", 18, "TIM1"),
                "STM32H743ZIT6": ("ADC3", 19, "TIM1"),
            }[model]
            assert (observed["adc"], observed["endpoint"], observed["timer"]) == (adc, endpoint, timer)
            assert not observed["pins"] and observed["source"] == "VREFINT" and observed["bits"] == 12
            assert observed["denied_neighbor"] and not observed["calibrated_voltage"]
            assert observed["delta"]["conversions"] == observed["delta"]["rounds"] * 32
            assert len(observed["batches"]) == len(observed["snapshots"]) == 2
            for batch, snap in zip(observed["batches"], observed["snapshots"]):
                samples = batch["samples"]
                assert batch["rounds"] == snap["rounds"] and 0 < batch["elapsed_us"] < 60000
                assert snap["conversions"] == snap["rounds"] * 32 and snap["ticks"] >= 20 * (snap["rounds"] - 1)
                assert len(samples) == 32 and sum(samples) / 32 == batch["mean"]
                assert 900 <= batch["minimum"] == min(samples) <= max(samples) == batch["maximum"] <= 3200
        if case == "bench_observer":
            check = observed["inspection"]
            assert not observed["halted_for_sampling"] and not observed["writes"]
            assert observed["generation"] == check["generation"] and not check["simulation"]
            assert hashlib.sha256(bytes.fromhex(observed["raw_hex"])).hexdigest() == check["sha256"]
            assert check["available"] and len(check["threads"]) == 4 and int(check["ticks"]) >= 100
            assert [f["age"] for f in check["faults"]] == [1, 3, 5, 7]
            assert all(f["entry"] == "Load_Run" and f["kind"] == 128 for f in check["faults"])
        if case in service_probe.PLANS:
            service_probe.replay(observed)
            for row in range(2):
                for i in range(service_probe.PLANS[case].words):
                    bad = deepcopy(observed)
                    bad["reports"][row][i] ^= 1
                    rejects(lambda: service_probe.replay(bad))
        if case in ("bench_latency", "bench_compact"):
            assert latency.replay(observed)["count"] == 256
        if case == "bench_jobs":
            hz = 64_000_000 if model == "STM32H743ZIT6" else 16_000_000
            check = job_trace.replay(observed, hz)
            assert [row["jobs"] for row in check["grouped"]] == [32, 32]
            assert observed["halted_for_sampling"] and not observed["physical_wcet_proven"]
        if case == control_loop.CASE:
            hz = service_probe.MODELS[model][2]
            checked = control_loop.replay(observed, hz)
            assert checked["dispatches_per_job"] == (2 if "baseline" in file.stem else 1)
            assert checked["controller"]["rounds"] >= 128
            for index in range(18):
                bad = deepcopy(observed)
                chunk = bytearray.fromhex(bad["state_hex"])
                chunk[index*4] ^= 1
                bad["state_hex"] = chunk.hex()
                rejects(lambda: control_loop.replay(bad, hz))
            for column in [0, 1, 2, 6, 7, 10]:
                bad = deepcopy(observed)
                row = bytearray.fromhex(bad["rows_hex"][2])
                row[column*4] ^= 1
                bad["rows_hex"][2] = row.hex()
                rejects(lambda: control_loop.replay(bad, hz))
            # A halt inside a report cannot make an incomplete result current.
            older = struct.pack("<8I", *control_loop.reference(254))
            newer = bytearray(struct.pack("<8I", *control_loop.reference(253)))
            struct.pack_into("<I", newer, 0, 255)
            assert control_loop.history(bytes(8) + older + newer)["rounds"] == 254
            assert control_loop.reference(128)[1:6] == (1119, 1084, 10198, 1068451882, 14)
        if case == service_load.CASE:
            hz = 64_000_000 if model == "STM32H743ZIT6" else 16_000_000
            service_load.replay(observed, hz)
            for key in ("control_hex", "updater_hex"):
                for i in range(8):
                    bad = deepcopy(observed)
                    row = bytearray.fromhex(bad[key])
                    row[4*i] ^= 1
                    bad[key] = row.hex()
                    rejects(lambda: service_load.replay(bad, hz))
            for column in (0, 4, 5, 6, 7, 8, 12, 16, 20):
                bad = deepcopy(observed)
                row = bytearray.fromhex(bad["rows_hex"][3])
                row[column] ^= 1
                bad["rows_hex"][3] = row.hex()
                rejects(lambda: service_load.replay(bad, hz))
        if case == "bench_partition":
            hz = 64_000_000 if model == "STM32H743ZIT6" else 16_000_000
            check = schedule_trace.replay(observed, hz, simulated=False)
            assert check["deadline_events"] == check["exhaustion_events"] == 384
            assert check["tick_switches"] == 512 and observed["halted_for_sampling"]
        if case == "bench_events":
            assert observed["links"] == 7 and observed["consume_before_waitset"] and observed["aggregate"]
            assert observed["delta"]["deliveries"] == observed["delta"]["rounds"] * 2
        if case == "bench_blocks":
            assert observed["mpu"] and observed["checked_addresses"] and observed["generation_checks"]
            assert observed["delta"]["returned_blocks"] == observed["delta"]["rounds"] * 3
        if case == "bench_frames":
            assert observed["sources"] == 31 and observed["non_consuming_wait"]
        if case in guard.CASES:
            assert not observed["verified_protected"] and not flashed["verified_protected"]
            assert observed["status"] == flashed["status"] == "PROTECTED_DEV_UNVERIFIED"
            assert flashed["lean_theorems"] > 0
            assert len(observed["events"]) == guard.CASES[case][1]
            board = next(k for k in accept.BOARDS if prepare.BOARDS[k][0] == model)
            with tempfile.TemporaryDirectory(prefix="ss-replay-") as tmp:
                p = prepare.prepare(board, case[6:], Path(tmp).resolve())
                config = tomllib.loads((p / "system.toml").read_text(encoding="utf-8"))
            guard.replay(flashed, observed, config)
            for field, value in (("kind", 0), ("thread", 255), ("generation", 0),
                                 ("application", "supervisor"), ("exception_return", 0),
                                 ("tick", 0xffffffff)):
                bad = deepcopy(observed)
                bad["events"][0][field] = value
                rejects(lambda: guard.replay(flashed, bad, config))
            if case == "bench_access":
                for key in observed["snapshots"][0]:
                    bad = deepcopy(observed)
                    bad["snapshots"][0][key] = 0
                    rejects(lambda: guard.replay(flashed, bad, config))
            seen.add(case)
    assert seen == set(guard.CASES)
    print(f"PASS {len(reports)} physical measurement records, probe plans and ELF boundaries checked offline")


if __name__ == "__main__":
    check_ranges()
    check_isolation_reader()
    with tempfile.TemporaryDirectory(prefix="ss-plans-") as tmp:
        check_acceptance(Path(tmp).resolve())
    with tempfile.TemporaryDirectory(prefix="ss-fixtures-") as tmp:
        check_projects(Path(tmp))
    check_archive()
