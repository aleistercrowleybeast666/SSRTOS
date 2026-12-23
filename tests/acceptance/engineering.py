"""Reconcile engineering evidence, short non-halting runs and two-way traceability. Never opens a probe."""
import argparse
from contextlib import redirect_stdout
from functools import lru_cache
from io import StringIO
from copy import deepcopy
import json
from pathlib import Path
import re
import sys

import cache_pair
import dma_cache
import board_delta
import host_evidence
from physical import replay, swd
import adc_window
import scope
from scope import ROOT, DOC, CURRENT, require

sys.path.insert(0, str(ROOT / "tests/performance"))
import soak_report

sys.path.insert(0, str(ROOT / "tests/alpha"))
import alpha_support as alpha
import desktop as desktop_alpha
import host as host_alpha
import retest31
import templates as template_alpha

TRACE = DOC / "TRACEABILITY.md"
PAGE = DOC / "CURRENT.html"
PUBLIC = CURRENT.parent
BOARDS = ("f407ve", "g474rc", "h743zi")


def read(name):
    return json.loads((PUBLIC / (name + ".json")).read_bytes())


def entries(board, first, more, label):
    rows = [first["observation"], *more]
    return [(f"{board}-{label}" + (f"-point{i}" if i > 1 else "") + ".json",
             {"hardware": True, "program": first["program"], "observation": observation})
            for i, observation in enumerate(rows, 1)]


def pilot(board, first, more):
    # The historical soak ratio was actually tried on the first two records.
    # Keep that rejection reproducible, without splicing this into endurance.
    try:
        soak_report.validate(board, entries(board, first, more[:1], "soak"))
    except ValueError as error:
        require(board == "f407ve" and str(error) == "unexpected tick / round ratio f407ve-soak.json",
                "different pilot finding")
        return {"status": "FAIL", "check": "historical-ratio", "reason": str(error)}
    require(board != "f407ve", "lost F407 pilot mismatch")
    return {"status": "PASS", "check": "historical-ratio"}


def validate_series(board, first, more):
    require(len(more) >= 3, "fewer than four windows")
    rows = entries(board, first, more, "short")
    results = soak_report.validate(board, rows, campaign="short")
    baseline = first["observation"]
    for sample in more:
        require(all(sample[k] == baseline[k] for k in ("ccr", "hsi_field", "rcc_cfgr_raw", "frequency_measured"))
                and sample["frequency_measured"] is False and 2 <= sample["interval_s"] <= 3,
                "different clock options or observation interval")
    require(results[-1][2] >= 600 and results[-1][3] == 1, "short check duration or discontinuity")
    return results


def short_check(data, negative=False):
    base = read("board-changes")
    require(data["schema"] == 1 and set(data["observations"]) == set(data["pilot"]) == set(BOARDS),
            "wrong board list")
    results = {}
    for board in BOARDS:
        first = base[board + "-core"]
        more = data["observations"][board]
        require(pilot(board, first, more) == data["pilot"][board], "changed pilot outcome")
        results[board] = validate_series(board, first, more)
        if negative:
            for k, bad in (("elf", "f" * 64), ("matched_elf", False), ("halted_for_snapshots", True),
                           ("cfsr", 1), ("snapshots", first["observation"]["snapshots"]),
                           ("observed_utc", more[0]["observed_utc"]), ("systick_load", 1)):
                changed = deepcopy(more)
                changed[-1][k] = bad
                try:
                    validate_series(board, first, changed)
                except ValueError:
                    continue
                raise ValueError("accepted change to " + k)
    return results


def capture(folder, output):
    # Work from existing sanitized files only. Never replace the original record.
    first = read("board-changes")
    rows, attempts = {}, {}
    for board in BOARDS:
        start = first[board + "-core"]
        d = folder / (board + "-core")
        require(json.loads((d / "flash.json").read_bytes()) == start["program"] and
                json.loads((d / "observation.json").read_bytes()) == start["observation"], "different run")
        count = len(list(d.glob("point*.json")))
        more = [json.loads((d / f"point{i}.json").read_bytes()) for i in range(2, count + 2)]
        require(all(set(m) == set(start["observation"]) for m in more), "different observation fields")
        rows[board] = more
        attempts[board] = pilot(board, start, more)
    data = {"schema": 1, "pilot": attempts, "observations": rows}
    result = short_check(data, True)
    for board, series in result.items():
        print(board, len(series), "pairs", series[-1])
    with output.open("x", encoding="utf8", newline="\n") as f:
        json.dump(data, f, sort_keys=True, separators=(",", ":"))
        f.write("\n")


def diagnostic_counts(row):
    halted = row["halted"]
    limits = {"valid": 0, "rcc": 0, "failure": 0, "rcc_and_failure": 0}
    pauses = []
    require(len(row["samples"]) == 2, "missing acquisition group")
    for group in row["samples"]:
        require([r["bits"] for r in group] == [32, 16] * 4, "wrong transfer width or count")
        for r in group:
            t, fields = r["tag"], r["fields"]
            require(len(t) == 8 and len(fields) == 25
                    and all(type(n) is int and 0 <= n < 2**32 for n in t + fields)
                    and t[0] in ((0x30003,) if halted else (0x1010001, 0x1050001))
                    and t[1:5] == [0x20018000, 0x410fc241, 7, 0], "unexpected debug or target state")
            repeated = 0x080001d1
            limits["rcc"] += t[5] == repeated
            limits["failure"] += fields[3] == repeated
            limits["rcc_and_failure"] += fields[3] == t[5] == repeated
            if halted:
                require(t[5:] == [0x7e6791ff, 0x53534157, 1], "changed register or header during pause")
            try:
                stable = swd.stable_publications([fields], adc_window.WORDS)
                adc_window.snapshots([stable], "STM32F407VET6")
            except ValueError:
                require(not halted, "invalid paused sample")
            else:
                limits["valid"] += 1
        if halted:
            require(all(r["fields"] == group[0]["fields"] for r in group), "paused copies disagree")
            pauses.append(swd.stable_publications([r["fields"] for r in group], adc_window.WORDS))
        else:
            # Never promote the isolated decodable packets into an online PASS.
            for width in (32, 16):
                try:
                    swd.stable_publications([r["fields"] for r in group if r["bits"] == width], adc_window.WORDS)
                except ValueError as error:
                    require(str(error) in ("failure during SWD publication 0x80001d1",
                                           "inconsistent report between stable commit reads"), "different rejection")
                else:
                    raise ValueError("missing online rejection")
    if halted:
        snapshots = adc_window.snapshots(pauses, "STM32F407VET6")
        require(adc_window.progress(snapshots, "STM32F407VET6")["rounds"] == 5, "paused control progress")
    return limits


def check_adc_readback(data):
    source = read("reference-builds")
    adc, restored = data["adc"], data["restored"]
    for key, case in (("f407ve-adc_window", adc), ("f407ve-core", restored)):
        board_delta.same_receipt(key, source["runs"][key], source["extra"][key], case)
        board_delta.live_check(key, case)
    prog = adc["program"]
    events = data["earlier_attempts"]
    runs = data["samples"]
    require(data["id"] == read("adc-incidents")["id"] and data["schema"] == 1 and data["state"] == "OPEN"
            and data["functional_outcome"] == "UNKNOWN" and data["online_acquisition"] == "FAIL"
            and data["halted_acquisition"] == "PASS" and data["delay_ms"] == 427
            and data["elf_symbol"]["ss_kernel_thread_exit"] == "0x080001d1"
            and len(events) == 2 and all(e["operation"] == "FAIL" and e["sample"] == "UNKNOWN" for e in events)
            and events[0]["markers"] == [[0, 258, 0, 0, 0]] * 2 and events[0]["code"] == "SS721"
            and adc["observation"]["halted_for_snapshots"] and not restored["observation"]["halted_for_snapshots"]
            and adc["observation"]["delta"]["rounds"] == 25 and restored["observation"]["delta"]["rounds"] == 442,
            "missing or altered ADC observations")
    require([(r["speed"], r["halted"]) for r in runs] == [(500, False), (2000, False), (500, True), (2000, True)],
            "unpaired readbacks")
    times = [replay.utc(v) for v in (prog["observed_utc"], runs[0]["when"], runs[1]["when"],
             adc["observation"]["observed_utc"], runs[2]["when"], runs[3]["when"],
             restored["program"]["observed_utc"], restored["observation"]["observed_utc"])]
    require(times == sorted(set(times)), "different experiment order")
    checks = []
    for row in runs:
        require(row["elf"] == prog["elf"] and row["address"] == adc["observation"]["status_address"] == "0x20018000"
                and row["points"] == ["0xe000edf0", "0x8000000", "0xe000ed00", "0xe0042004", "0xe000ed28",
                                      "0x40023850", "0x20018000", "0x20018004"], "different control addresses")
        counts = diagnostic_counts(row)
        checks.append(tuple(counts[k] for k in ("valid", "rcc", "failure", "rcc_and_failure")))
    require(checks == [(1, 9, 12, 7), (1, 10, 9, 7), (16, 0, 0, 0), (16, 0, 0, 0)], "ADC counts")


def check_incidents():
    by_case = read("board-changes")
    rows = read("board-incidents")["incidents"]
    cases = {"f407ve-dma": None, "h743zi-adc": "0x08001906", "h743zi-adc_window": "0x080040be"}
    require(len(rows) == len(cases) and {r["case"] for r in rows} == cases.keys(), "missing incident")
    for r in rows:
        source = by_case[r["case"]]
        flash, obs = source["program"], source["observation"]
        require(r["elf"] == flash["elf"] == obs["elf"] and r["operation_status"] == "FAIL"
                and r["sample"] == "UNKNOWN" and r["reported_pc"] == cases[r["case"]]
                and r["recheck"] == obs["result"] == "PASS" and r["flash_utc"] == flash["observed_utc"]
                and r["recheck_utc"] == obs["observed_utc"] > r["flash_utc"]
                and r["status"] == ("OPEN" if r["reported_pc"] else "CORRECTED"), "incident binding")

# Requirement groups, design references, implementation, additional run filters,
# and board workload families. Old H numbers identify test intent only.
GROUPS = (
    ("A01 A02 A03 A04",
     "ARCHITECTURE READY_QUEUE",
     "kernel/src/scheduler.rs arch/arm/entry.S arch/arm/runtime.rs",
     "port_schedule.py ready_dynamic.py latency.py",
     "boot core compact latency"),
    ("A05 C05 C12",
     "REALTIME JOB_TRACE acceptance/ALPHA_TIMING acceptance/ALPHA_SUPPLY",
     "kernel/src/time.rs kernel/src/wall.rs tools/cli/src/realtime.rs proof/SSRealtime.lean tests/alpha/supply.py",
     "realtime.py job_sampling.py partition_trace.py control.py",
     "jobs realtime partition control_loop"),
    ("A06 A07 B27 B28 B29 B32",
     "PROTECTED RAM_RESTART",
     "arch/arm/apps.rs arch/arm/frame.rs arch/arm/regions.rs tools/verify/src/tables.rs",
     "guard_profiles.py self_test.py",
     "lifecycle recovery timing"),
    ("A08",
     "READY_QUEUE",
     "dynamic/src/lib.rs arch/arm/dynamic.rs",
     "ready_dynamic.py rust_sdk.py",
     ""),
    ("A09 B22",
     "BLOCKS IPC_VERIFICATION",
     "comm/src/leases.rs comm/src/transfer.rs arch/arm/blocks.rs",
     "block_ipc.py event_ipc.py",
     "blocks events lock_recovery"),
    ("A10 B30",
     "ARCHITECTURE",
     "comm/src/mutex.rs kernel/src/scheduler.rs",
     "lock_recovery.py",
     "lock_recovery lock_trace"),
    ("A11 A12 A13",
     "EVENTS IPC_VERIFICATION",
     "comm/src/sync.rs comm/src/events.rs comm/src/buffer.rs arch/arm/ipc.rs",
     "ipc_matrix.py byte_ipc.py event_ipc.py",
     "core events frames"),
    ("A14 A15 A16 A17 B06",
     "RECORD_PORTS",
     "app/src/ports.rs tools/config/src/records.rs arch/arm/ipc.rs",
     "record_ports.py rust_sdk.py byte_ipc.py",
     "access records multiboard"),
    ("A18 A20 B04 B05 B09",
     "DEVICE_PERMISSIONS",
     "tools/config/src/permissions.rs arch/arm/driver.rs driver/src/lib.rs",
     "device_grants.py stepped_io.py",
     "device access"),
    ("A19 B08 E03",
     "DRIVER_PACKAGES",
     "tools/config/src/packages.rs tools/cli/src/packages.rs",
     "packages.py tmp102.py",
     ""),
    ("A21 B12 B13b B21",
     "STEPPED_IO DRIVER_TIMING",
     "arch/arm/driver.rs driver/src/bus.rs platform/stm32/src/bus.rs platform/stm32/src/bus/tests.rs",
     "stepped_stand.py stepped_io.py",
     "stepped io_trace"),
    ("A22a",
     "STM32_PLATFORM",
     "examples/display_demo/ssd1306.c platform/stm32/src/bus_v1.rs",
     "demo_io.py",
     "display_demo"),
    ("A22b A58",
     "SERVICE_GUIDE",
     "examples/storage_demo platform/stm32/src/h743.rs tests/hardware/stand/nor community/storage",
     "demo_io.py",
     "storage_demo nor_scan nor_before nor_program nor_readback nor_cleanup nor_after nor_map nor_create nor_mount nor_clear nor_empty"),
    ("A22c",
     "DEVICE_PERMISSIONS STM32_PLATFORM",
     "platform/stm32/src/bus.rs platform/stm32/src/bus_v1.rs tests/alpha/links.py tests/alpha/link_run.py "
     "tests/alpha/relay.py tests/alpha/relay_display.py tests/alpha/relay",
     "",
     ""),
    ("A28",
     "DEVICE_PERMISSIONS STM32_PLATFORM",
     "platform/stm32/src/f407.rs platform/stm32/src/fdcan.rs platform/stm32/src/uart_rx.rs "
     "tests/alpha/links.py tests/alpha/lab_links.py tests/alpha/lab_can.py tests/alpha/four_results.py "
     "tests/alpha/field30.py tests/alpha/endpoints.py tests/alpha/endpoint_scope.py tests/alpha/mailboxes.py "
     "tests/alpha/after_night.py tests/alpha/relay.py tests/alpha/relay tests/alpha/duplex_can.py",
     "",
     ""),
    ("A30",
     "SD_READ STORAGE",
     "platform/stm32/src/sd.rs tests/alpha/links.py tests/alpha/link_run.py tests/alpha/tf_owner.py "
     "tests/alpha/lab_cards.py tests/alpha/field30.py tests/alpha/endpoints.py tests/alpha/followup.py "
     "tests/alpha/endpoint_scope.py",
     "",
     ""),
    ("A23 B13c",
     "STEPPED_IO DRIVER_TIMING",
     "driver/src/uart.rs platform/stm32/src/uart_rx.rs arch/arm/driver.rs",
     "console_rx.py stepped_stand.py",
     "io_trace"),
    ("A24 B10 B11 B13a B31",
     "DMA_MODEL",
     "driver/src/dma.rs arch/arm/driver.rs platform/stm32/src/dma.rs arch/arm/cache.rs",
     "device_grants.py",
     "dma dma_recovery"),
    ("B49",
     "DMA_MODEL acceptance/DEVICE_RECOVERY",
     "arch/arm/driver.rs platform/stm32/src/h743.rs platform/stm32/src/dma.rs arch/arm/cache.rs "
     "tests/acceptance/dma_cache.py tests/acceptance/fixtures/h743_dma/worker.c "
     "tests/acceptance/fixtures/h743_dma/supervisor.c",
     "device_grants.py",
     "cached_dma"),
    ("A25 B13d C09",
     "ANALOG",
     "driver/src/adc.rs platform/stm32/src/adc.rs arch/arm/driver.rs tests/alpha/adc.py tests/alpha/adc_idle.py tests/alpha/adc_witness.h "
     "tests/alpha/adc_path.py tests/alpha/lab_vcp.py tests/alpha/followup.py tests/alpha/adc_contrast.py",
     "adc.py adc_window.py",
     "adc adc_window adc_trace"),
    ("A26 B13e",
     "TIMER_CONTROL acceptance/DEVICE_RECOVERY",
     "platform/stm32/src/timer.rs arch/arm/driver.rs arch/arm/apps.rs tests/acceptance/controller_case.py",
     "timer_control.py",
     "timer timer-pll controller"),
    ("B13f",
     "DEVICE_PERMISSIONS acceptance/DEVICE_RECOVERY",
     "platform/stm32/src/ip.rs arch/arm/driver.rs arch/arm/apps.rs tests/acceptance/fixtures/retirement.rs",
     "device_grants.py",
     ""),
    ("A27 B13g",
     "DRIVER_TIMING acceptance/DEVICE_RECOVERY",
     "platform/stm32/src/f407.rs platform/stm32/src/fdcan.rs arch/arm/driver.rs tests/acceptance/controller_case.py",
     "device_grants.py",
     "fdcan controller"),
    ("A29",
     "SD_READ",
     "tools/config/src/validate.rs platform/stm32/src/sd.rs",
     "sd_read.py",
     ""),
    ("B13h",
     "STORAGE",
     "tools/config/src/storage.rs arch/arm/driver/media.rs arch/arm/media.S driver/src/media.rs "
     "platform/stm32/src/nor.rs platform/stm32/src/sd.rs sdk/c/src/ss_media.c "
     "tests/alpha/media_check.py tests/alpha/store_board.py tests/alpha/tf_owner.py tests/alpha/nor_revoke.py "
     "tests/alpha/sector7.py tests/alpha/sector7 tests/alpha/pair.py tests/alpha/pair_guard.c scripts/dual_media.py "
     "tests/alpha/media32.py tests/alpha/field30.py tests/alpha/lab_twins.py tests/alpha/lab_restore.py "
     "tests/alpha/withdraw.py tests/alpha/withdraw tests/alpha/after_night.py",
     "sd_read.py",
     ""),
    ("A31 A32 A33 A34",
     "SERVICES",
     "service/src/command.rs service/src/work.rs sdk/c/src/ss_shell.c arch/arm/inspection.rs",
     "service_policy.py service_matrix.py console_rx.py observer.py publications.py",
     "services observer"),
    ("A35 A36",
     "SERVICE_LOAD",
     "service/src/lib.rs arch/arm/services.rs",
     "loaded_control.py",
     "telemetry firmware_check service_load"),
    ("A37 A41 A42 A57",
     "APPLICATION_DEVELOPMENT",
     "tools/cli/src/project.rs tools/cli/src/source.rs tools/cli/src/build.rs sdk/rust",
     "cli_help.py all_examples.py source_editor.py tutorial.py rust_sdk.py",
     "records"),
    ("A38 A39",
     "WINDOWS APPLICATION_DEVELOPMENT",
     "tools/studio/src tools/vscode/src tools/cli/src/editor.rs",
     "editor.py studio.cjs",
     ""),
    ("A40 A55",
     "STM32_PLATFORM",
     "tools/config/src/ioc.rs tools/cli/src/ioc.rs tools/port/svd.py",
     "ioc_roundtrip.py editor.py port_contract.py",
     ""),
    ("A43 C10",
     "FOOTPRINT",
     "tools/cli/src/build.rs tools/verify/src/image.rs",
     "compact_profiles.py service_matrix.py ipc_matrix.py",
     "compact benchmark latency service_load"),
    ("A47 A48 A49 B39 B40 D02",
     "PORT_STATIC PORTING",
     "arch/common platform/stm32/src/f103.rs tools/config/src/platform.rs scripts/port_static",
     "port_contract.py port_static.py",
     ""),
    ("A50 A51 B15 B20 B46",
     "STM32_PLATFORM",
     "tools/config/src/platform.rs tools/config/src/clock.rs platform/stm32/src/clock.rs platform/stm32/src/budget.rs",
     "clock_tree.py budget_timer.py",
     "core-hsi core-pll quota quota-pll timer-pll"),
    ("A52 B47",
     "SERVICE_GUIDE",
     "examples/multiboard_demo tools/config/src/services.rs",
     "service_io.py",
     "multiboard"),
    ("A53 A54 B48",
     "SERVICE_GUIDE STORAGE",
     "sdk/c/src/ss_storage.c sdk/c/src/ss_diagnostics.c tools/config/src/services.rs community/storage "
     "sdk/c/src/ss_store.c tools/config/src/storage.rs sdk/rust/src/storage.rs examples/dual_storage "
     "tests/alpha/development.py tests/alpha/mixstore.py tests/alpha/mixstore scripts/storage_files.py scripts/dual_media.py",
     "service_io.py",
     "multiboard ram_fatfs ram_littlefs"),
    ("A56",
     "STM32_PLATFORM",
     "tools/config/src/vendor.rs tools/cli/src/vendor.rs tools/cli/src/vendor_time.c.in",
     "vendor.py",
     ""),
    ("B01 B02 B03",
     "PROTECTED",
     "arch/arm/mpu.rs arch/arm/frame.rs arch/arm/entry.S",
     "guard_profiles.py frames.py",
     "memory lifecycle"),
    ("B16 B17 B18 B19 B23 C01",
     "TIME_PROTECTION",
     "kernel/src/meter.rs kernel/src/wall.rs arch/arm/quota.rs arch/arm/quota_trace.rs",
     "quota_trace.py interval_trace.py",
     "quota quota-pll timing lock_trace"),
    ("B34 B35 B37 B38",
     "INCREMENTAL",
     "tools/config/src/validate.rs tools/cli/src/impact.rs tools/cli/src/evidence.rs tools/verify/src/image.rs",
     "scopes.py incremental.py firmware_identity.py",
     "records quota memory"),
    ("C03 C08 C11",
     "LATENCY DRIVER_TIMING PERFORMANCE acceptance/ALPHA_TIMING",
     "arch/arm/cycles.rs arch/arm/dispatch_trace.rs arch/arm/timing.rs "
     "tests/alpha/timing.py tests/alpha/pll.py tests/alpha/edges.py",
     "latency.py interval_trace.py",
     "latency benchmark benchmark-icache partition lock_trace io_trace adc_trace"),
    ("C06 C13",
     "SOAK",
     "tests/hardware/stand/core.c tests/performance/soak_report.py tests/alpha/night.py tests/alpha/mixed.py "
     "tests/alpha/four_soak.py tests/alpha/monitor_book.py tests/alpha/soak_can.py tests/alpha/soak_results.py "
     "tests/alpha/audit_can.py tests/alpha/duplex_can.py",
     "bench_runs.py",
     "core"),
    ("C02 C04 C07 D04",
     "TIMING_BOUNDS",
     "proof/SSMeter.lean arch/arm/entry.S arch/arm/quota.rs platform/stm32/src/budget.rs",
     "",
     ""),
    ("D01 D12",
     "WINDOWS",
     "tools/cli/src/inputs.rs tools/verify/src/hex.rs tests/acceptance/relocate.py tests/acceptance/protected_elf.py",
     "build_routes.py firmware_identity.py swd_identity.py kit.py",
     ""),
    ("D03",
     "DMA_MODEL RAM_RESTART",
     "proof/SSMeter.lean proof/SSCalendar.lean proof/SSDma.lean proof/SSProof.lean kernel/src/meter.rs driver/src/dma.rs "
     "tests/acceptance/SSTrace.lean tests/acceptance/accounts.py",
     "",
     ""),
    ("D05 D06 D07 D08 D11",
     "acceptance/QUALITY ALPHA_REVIEW",
     "tests/acceptance/source_inventory.py tests/acceptance/coverage_c.py tests/acceptance/coverage_kernel.py "
     "tests/alpha/review_packet.py tests/alpha/screen.py tests/alpha/origins.py",
     "service_io.py",
     ""),
    ("D09 D10 D13",
     "SAFETY_MANUAL acceptance/ENGINEERING",
     "tests/acceptance/scope.py tests/acceptance/engineering.py tests/acceptance/board_delta.py "
     "tests/alpha/impact.py tests/alpha/delta31.py tests/alpha/retest31.py scripts/check-alpha.py",
     "firmware_identity.py",
     ""),
    ("E01 E02 E04 E05",
     "SAFETY_MANUAL",
     "docs/KNOWN_ISSUES.md",
     "",
     ""),
)


@lru_cache(maxsize=1)
def attempts():
    pack, changes = host_evidence.device_pack()
    host = [*pack["host"]["sessions"], changes["additional"], changes["supplement"]]
    latest = {}
    for session in host:
        for r in session["checks"]:
            key = r["command"]
            if key not in latest or r["started"] > latest[key]["started"]:
                latest[key] = r
    require(latest.keys() == host_evidence.REQUIRED.keys() | host_evidence.DEVICE_COMMANDS.keys(),
            "different host inventory")
    original = {}
    for line in (DOC / "HOST.md").read_text("utf8").splitlines():
        if not line.startswith('| <a id="h'):
            continue
        _, index, _, call, *_ = line.split("|")
        name = index.split("</a>")[1].strip()
        command = call.split("`")[1]
        if name == "H39":
            # Only the path following --output changed. Require the full new command.
            require(command == "tests/host/all_examples.py --stm32 --temporary --output target/acceptance/STM32.json",
                    "old template invocation changed")
            command = command.replace("target/acceptance/", "target/reconcile/checks/new-templates/")
        require(command in latest and name not in original, "unresolved historical test " + name)
        original[name] = command
    require(len(original) == 64, "historical host suite missing")
    # Preserve all 93 command identities and the old sessions on disk. Only overlay
    # checked newer observations. The relocated H39 run uses a fresh temp directory.
    with redirect_stdout(StringIO()):
        fresh = host_alpha.check(alpha.read(host_alpha.CURRENT), fresh=True)
        examples = alpha.read(template_alpha.CURRENT)
        template_alpha.check(examples, fresh=True)
    require(all(k in latest and v["started"] > latest[k]["started"] for k, v in fresh.items()),
            "unmatched or older host observation")
    latest.update(fresh)
    del latest[original["H39"]]
    original["H39"] = template_alpha.COMMAND
    latest[original["H39"]] = dict(examples["run"], status="PASS")
    return latest, original


def historical_tests(original):
    tests = {}
    for name in ("FUNCTIONS", "PROTECTION"):
        for line in (DOC / (name + ".md")).read_text("utf8").splitlines():
            m = re.match(r'^\| <a id="[fp]\d+"></a>\*\*([FP]\d+)\*\*', line)
            if m:
                tests[m[1]] = {original[n] for n in re.findall(r"\[(H\d+)\]", line)}
    require(tests.keys() == scope.historical().keys(), "missing test link")
    return tests


def test_ids(host, original):
    ids = {v: k for k, v in original.items()}
    additional = sorted(host.keys() - ids.keys() - host_evidence.DEVICE_COMMANDS.keys())
    additional.extend(sorted(host_evidence.DEVICE_COMMANDS))
    ids.update({v: f"N{i:02}" for i, v in enumerate(additional, 1)})
    return ids


def supplements():
    """Related examples only. Suffix build never constitutes a hardware observation."""
    readback = lambda name: alpha.read(alpha.RECORDS / (name + ".json"))
    extra = {}

    def add(ids, name, sha):
        require(re.fullmatch("[a-f0-9]{64}", sha), "image reference " + name)
        for claim in ids.split():
            group = extra.setdefault(claim, {})
            require(name not in group, "duplicate configuration " + name)
            group[name] = sha

    for b, r in readback("storage-boards").items():
        add("A53 A54 B47 B48" + (" B13h" if b == "h743zi" else ""), b+"-dual", r["program"]["elf"])
    for b, r in readback("installed")["boards"].items():
        add("A37 A38 A39 A57 D01 D12", b+"-installed", r["program"]["elf"])
    for b, r in readback("mixed-pll")["programs"].items():
        add("C06 C13 B28 B29 B32", b+"-mixed-pll", r["elf"])
    for b, r in readback("edges").items():
        add("C03 C11 C12", b+"-instrumented", r["binding"]["elf"])
    for key, r in readback("pll-reuse").items():
        add("C03 C10 C11" + (" C08" if key.startswith("h743") else ""), key+"-ssc1", r["row"]["elf"])
    for key, r in readback("media-builds")["builds"].items():
        add("B13h A53 B48", key+"-build", r["row"]["elf"])
    for key, r in readback("pair-guard")["builds"].items():
        add("B13h A53 B48", key+"-guarded-build", r["row"]["elf"])
    add("A53 A54 B28 B32 B47 B48", "mixstore-qemu", readback("mixstore")["success"]["elf"])
    for key, r in readback("storage-files").items():
        add("A53 A54 B48", "dual-"+key+"-qemu", r["simulation"]["elf"])
    for key, r in readback("links")["profiles"].items():
        group = "A30" if key == "tf_read" else "A28" if key.startswith(("uart", "can")) else "A22c"
        add(group, r["board"]+"-"+key+"-build", r["elf"])
    add("A30 B13h", "f407ve-tf-owner-build", readback("tf-owner")["elf"])
    add("A22c A25 C09", "f407ve-adc-witness", readback("adc-witness")["program"]["elf"])
    add("C09", "f407ve-adc-active-diagnostic", readback("adc-idle")["active"]["program"]["elf"])
    # Keep the negative observations in the review set. Links do not confer a passing grade.
    trial = readback("sector7")
    for n, (step, r) in enumerate(zip(trial["sequence"], trial["runs"], strict=True)):
        if step in ("program", "interrupt", "extended", "cleanup", "bounded"):
            result = r["observation"]["result"].lower()
            add("B13h", f"h743zi-sector7-{n}-{step}-{result}", r["program"]["elf"])
    add("A22c B13h B48 B28 A54", "h743zi-nor-revoke", readback("nor-revoke")["runs"][-1]["program"]["elf"])
    for entries in readback("four-fixtures")["links"].values():
        for name, r in entries.items():
            add("A28", "f407ve-first-" + name, r["program"]["elf"])
    groups = {
        "can_request": "A28", "can_reply": "A28", "vcp": "A25 C09",
        "owner_a": "A30 B13h B48", "owner_c": "A30 B13h B48",
        "restore_a": "B13h B48", "restore_h7": "B13h B48",
        "tf_h7": "A30", "twins": "A53 A54 B13h B47 B48",
    }
    field = readback("field30")["records"]
    require(groups.keys() == field.keys(), "missing field mapping")
    for key, r in field.items():
        board = "h743zi" if r["site"] == "H7" else "f407ve"
        add(groups[key], f"{board}-field30-{key}", r["program"]["elf"])
    for key, r in readback("endpoints")["current"].items():
        ids = "A28" if key.startswith("first_") else "A30" if key == "tf_f4" else groups[key]
        add(ids, key + "-endpoint-build", r["elf"])
    for key, r in readback("media32")["builds"].items():
        add("A53 B13h B48", key + "-media32-build", r["row"]["elf"])
    for b, r in readback("withdraw")["builds"].items():
        add("B13h B48", b + "-withdraw-build", r["elf"])
    for b, r in readback("withdraw-v2")["builds"].items():
        add("B13h B48", b + "-withdraw-v2-build", r["elf"])
    for name, r in readback("mailboxes")["builds"].items():
        add("A28", name + "-mailboxes-build", r["elf"])
    relay_claims = {"F4-A": "A28 B13h", "F4-B": "A28 A22c", "F4-C": "A28"}
    for name, r in readback("relay-builds")["builds"].items():
        add(relay_claims[name], name + "-relay-build", r["row"]["elf"])
    for name, r in readback("relay-builds-v2")["builds"].items():
        add(relay_claims[name], name + "-relay-v2-build", r["row"]["elf"])
    add("A22c", "f407ve-relay-display", readback("relay-display")["program"]["elf"])
    for name, r in readback("soak-pilot").items():
        add("A28 C06 C13", name + "-pilot", r["interval"]["programs"]["f407ve"]["elf"])
    for b, row in readback("installed34")["boards"].items():
        add("A37 A38 A39 A57 D01 D12", b + "-installed34", row["program"]["elf"])
    for key, row in readback("rerun-a")["runs"].items():
        add({"tf_f4": "A30", "vcp": "A25 C09"}[key], "f407ve-repeat-" + key, row["program"]["elf"])
    for name, row in readback("soak-night")["summary"]["cpu"].items():
        board = "h743zi" if name == "H7" else "f407ve"
        group = "C06 C13 B28 B29 B32" + (" C09" if name != "H7" else "")
        add(group + (" A28" if name in ("F4-A", "F4-B") else ""), board + "-overnight-" + name, row["elf"])
    for name, row in readback("withdraw-read")["records"].items():
        board = "h743zi" if name == "H7" else "f407ve"
        add("B13h B48", board + "-withdraw-" + name, row["program"]["elf"])
    for name, row in readback("mailboxes-live")["records"].items():
        add("A28", "f407ve-mailboxes-" + name, row["program"]["elf"])
    for name, row in readback("relay-live")["records"].items():
        add(relay_claims[name], "f407ve-relay-" + name, row["program"]["elf"])
    return extra


def trace():
    rows = scope.catalogue(scope.historical())
    records = read("current")
    by_id = {item["id"]: item["record"] for item in records["checks"]}
    results = scope.evaluate(rows, records)
    require(scope.OUTPUT.read_bytes() == scope.render(evaluated=results).encode(), "matrix needs refreshing")
    host, original = attempts()
    inherited = historical_tests(original)
    aliases = test_ids(host, original)
    with redirect_stdout(StringIO()):
        checked, readings = retest31.check(alpha.read(retest31.RECORD))
    builds, extra = checked["runs"], supplements()
    require(len(builds) == 142 and all(v[0] == "PASS" for v in readings.values()), "incomplete recheck")
    output = {}
    for claims, plans, paths, tests, samples in GROUPS:
        sources = paths.split()
        design = ["docs/" + doc + ".md" for doc in plans.split()]
        for item in design + sources:
            require((ROOT / item).exists() and (ROOT / item).resolve().is_relative_to(ROOT), "missing " + item)
        commands = set()
        for filename in tests.split():
            found = {k for k in host if "tests/host/" + filename in k.split()}
            require(found, "host command missing " + filename)
            commands.update(found)
        # Report-generation and acceptance replays run independently from the workload.
        filters = {
            "A22a": ("demos_live.py --case display_demo",),
            "A22b": ("demos_live.py --case storage_demo", "demos_live.py --case scratch"),
            "A52": ("demos_live.py",), "A53": ("demos_live.py --case media",),
            "A50": ("physical.py", "physical.py --file tests/acceptance/validation/clock-m7.json"),
            "C03": ("measured.py --check",), "D05": ("coverage_c.py --check",),
            "B16": ("protection_runs.py --check --negative",),
            "D09": ("history.py --previous",),
        }
        commands.update("tests/acceptance/" + cmd for cmd in filters.get(claims.split()[0], ()))
        if "D13" in claims.split():
            commands.add("scripts/check-review.py --records-only --assurance")
        device_links = {
            "B49": ["tests/acceptance/dma_cache.py --negative"],
            "A20": ["tests/acceptance/retirement.py"],
            "B13f": ["tests/acceptance/retirement.py"],
            "B13e": ["tests/acceptance/controller_case.py --negative", "tests/acceptance/retirement.py"],
            "B13g": ["tests/acceptance/controller_case.py --negative", "tests/acceptance/retirement.py"],
            "D07": ["cargo fmt --all -- --check"],
        }
        for key in claims.split():
            commands.update(device_links.get(key, ()))
        require(commands <= host.keys(), "unresolved replay")
        board_cases = {}
        for sample in samples.split():
            found = {k: v["elf"] for k, v in builds.items() if k.split("-", 1)[1] == sample}
            require(found, "no specimen for " + sample)
            board_cases.update(found)
        for key in claims.split():
            require(key in rows and key not in output, "duplicate or unknown trace " + key)
            title, old = rows[key]
            cases = commands.union(*(inherited[k] for k in old))
            grade = scope.outcome(key, results)
            evidence = [{"id": k, "result": status, "path": by_id[k]} for k, status in results.get(key, [])]
            if grade == "PASS":
                require(evidence and all(host[c]["status"] == "PASS" for c in cases), "bad chain " + key)
            output[key] = dict(requirement=key, title=title, history=old, design=design, implementation=sources,
                               related_commands=[{"id": aliases[k], "command": k, "result": host[k]["status"],
                                                  "stdout_sha256": host[k]["stdout_sha256"]} for k in sorted(cases)],
                               related_images={**board_cases, **extra.get(key, {})}, evidence=evidence, result=grade)
    require(output.keys() == rows.keys(), "incomplete trace")
    require(set(builds).union(*(s.keys() for s in extra.values())) ==
            {k for r in output.values() for k in r["related_images"]}, "unmapped board case")
    require({c["command"] for r in output.values() for c in r["related_commands"]} == host.keys(),
            "unmapped host case")
    return dict(sorted(output.items()))

def select(chains, query):
    """Search sources, test invocations, evidence keys, IDs or artifact digests."""
    token = query.strip().replace("\\", "/").casefold()
    require(token, "empty query")
    if token.upper() in chains or any(k.casefold() == token for k in chains):
        return [v for k, v in chains.items() if k.casefold() == token]
    if re.fullmatch(r"[hn]\d+", token):
        return [r for r in chains.values() if any(c["id"].casefold() == token for c in r["related_commands"])]
    selected = []
    for row in chains.values():
        candidates = [*row["history"], *row["design"], *row["implementation"], row["title"],
                      *row["related_images"], *row["related_images"].values(),
                      *(c["command"] for c in row["related_commands"]),
                      *(c["stdout_sha256"] for c in row["related_commands"]),
                      *(e[k] for e in row["evidence"] for k in ("id", "path"))]
        if (any(token in candidate.casefold() for candidate in candidates)
                or any(token.startswith(d.casefold() + "/") for d in row["implementation"])):
            selected.append(row)
    return selected


def validate_tools():
    with redirect_stdout(StringIO()):
        candidate = alpha.read(desktop_alpha.CURRENT)
        desktop_alpha.check(candidate, fresh=True)
        desktop_alpha.check_frontend(alpha.read(alpha.RECORDS / "frontend34.json"), candidate)
    desktop = read("desktop-retest")
    kit = read("editor-current")["archive"]
    old, new = desktop["earlier"], desktop["later"]
    require(old["source"] == kit["git"] and old["archive"] == kit["sha256"]
            and old["studio"] == kit["assets"]["dist/SSStudio.exe"]
            and old["studio"]["bytes"] == new["studio"]["bytes"] == 68608
            and old["studio"]["sha256"] != new["studio"]["sha256"]
            and old["timestamp"] != new["timestamp"] and old["mvid"] != new["mvid"]
            and desktop["identical_assets"] == sorted(kit["assets"].keys() - {"dist/SSStudio.exe"})
            and desktop["results"][-1] == "PASS portable Windows SDK " + new["source"]
            and any(new["archive"] in item for item in desktop["results"])
            and "PASS WebView2 native self-test" in desktop["results"]
            and "PASS isolated VS Code install and host checks" in desktop["results"], "desktop retest identity")
    tools = read("tools-current")["executables"]
    builds = read("reference-builds")
    require(len(tools) == 17 and all(t["version"] and t["bytes"] > 0 and re.fullmatch("[a-f0-9]{64}", t["sha256"])
                                    for t in tools.values()), "tool inventory")
    require(tools["arm-none-eabi-objdump"]["version"] == read("objects-device")["disassembler"],
            "different disassembler")
    for info in builds["tools"].values():
        for key, exe in (("rustc", "rustc"), ("gcc", "arm-none-eabi-gcc"), ("lean", "lean"),
                         ("assembler", "arm-none-eabi-as"), ("ld", "arm-none-eabi-ld"),
                         ("objcopy", "arm-none-eabi-objcopy")):
            ver = info["versions"][key]
            if key == "lean" and ver is None and info["policy"] == "standard":
                continue
            # The binary snapshot uses --version, build evidence retains full rustc -Vv.
            actual = ver.splitlines()[0] if key == "rustc" else ver
            require(actual == tools[exe]["version"], "tool version " + key)
    style = read("style-current")
    bundle = read("editor-current")
    require(style["command"] == "cargo fmt --all -- --check" and style["exit"] == 1
            and style["assessment"] == "FAIL" and style["candidate"]["status"] == "PASS"
            and style["candidate"]["applies"] == "PASS" and style["revision"] == bundle["archive"]["git"]
            and len(style["files"]) == len({c["source"] for c in style["files"]}) == 9
            and all(c["original"] == builds["sdk"][c["source"]] != c["candidate"] for c in style["files"]),
            "format discrepancy or different tested source")
    require(attempts()[0][style["command"]]["status"] == "PASS", "missing format recheck")
    assets, editor, native = bundle["archive"]["assets"], bundle["vscode"], bundle["native"]
    require(bundle["report"][-1] == "PASS portable Windows SDK " + bundle["archive"]["git"]
            and len(bundle["incidents"]) == 2 and all(i["status"] == "FAIL" and i["recheck"] == "PASS"
                                                      for i in bundle["incidents"])
            and editor["checks"] == "passed" and editor["commands"] == 23 and len(editor["assertions"]) == 13
            and editor["version"] == "1.136.1" and native["version"] == "159.0.4402.72"
            and native["ok"] is True and len(set(native["checked"])) == 15
            and {"source-edit", "build", "load", "light-dark", "language", "verify"} <= set(native["checked"])
            and len(assets) == 14 and {"dist/SSStudio.exe", "dist/ss.exe", "dist/ss-verify.exe",
                                       "dist/ssrtos-0.1.0.vsix", "dist/web/studio.js"} <= assets.keys()
            and all(x["bytes"] > 0 and re.fullmatch("[a-f0-9]{64}", x["sha256"]) for x in assets.values()),
            "editor test identity changed")


def render(chains, series):
    host, original = attempts()
    aliases = test_ids(host, original)
    text = ["# 工程追踪与短测复核", "",
            "[当前矩阵](MATRIX.md) · [工程复用资料](ENGINEERING.md) · [142 项增量复核](../../tests/alpha/README.md) · [原 137 个配置](BOARD_CHANGES.md) · "
            "[独立 I-cache 对照](../../tests/acceptance/validation/icache.json) · "
            "[原主机结果](../../tests/acceptance/validation/engineering-host.json) · [设备变更复验](../../tests/acceptance/validation/device-host.json) · [恢复配置](DEVICE_RECOVERY.md)", "",
            "每个编号链接到对应判据、结论和原始证据。按功能组列出需要一起复查的设计、实现和用例。"
            "相关用例提供影响分析入口，不能把一个用例通过理解为同组所有能力都通过。精确的验收依赖由"
            "[记录清单](../../tests/acceptance/validation/current.json)逐项列出。", "",
            "查询任一需求、新旧编号、源文件、用例、板卡工况、记录或镜像摘要会输出 JSON。"
            "返回的 related_commands 和 related_images 是复核线索，evidence 给出直接依据。"
            "未接线、未支持和集成方范围的条目也可查到边界。", "",
            "```powershell",
            "python tests/acceptance/engineering.py --find B13a",
            "python tests/acceptance/engineering.py --find driver/src/dma.rs",
            "python tests/acceptance/engineering.py --find g474rc-quota-pll",
            "```", "",
            "含 `-build` 的关联镜像仅代表构建，`-qemu` 代表 CPU 仿真。"
            "补充示例和同制品的重复检查可以有不同名称，数量不能解释为独立的实物配置数。"
            "[差异表](../../tests/alpha/results/rebuild31.json)和[重测](../../tests/alpha/results/retest31.json)"
            "对应 142 项主表。试验或诊断固件不得作为普通应用直接发布。", "",
            "## 同一镜像短测（历史 HSI）", "",
            "[首次烧写与快照](../../tests/acceptance/validation/board-changes.json) · "
            "[后续不停核快照](../../tests/acceptance/validation/continuity.json) · "
            "[较早同类参照](../../tests/acceptance/checkpoints/D19a.json)", "",
            "三板 Standard，HSI，1 kHz，bench_core。每轮包含调度、整数和浮点寄存器、排队、递归互斥、"
            "信号量、事件及通知。每个观察点读取两份一致快照。间隔和跨度取主机 UTC 整秒，"
            "按标称频率对相邻区间和累计偏差检查，容差为 2 秒加区间长度的 3%。"
            "短测至少四对快照，跨度不少于 600 秒，同一制品且无允许中断。"
            "这是采样窗口间的进展证据，不能排除两次观察之间发生后又消失的异常。", "",
            "| 目标 | ELF 前缀 | UTC 末次 | 编程后秒数 | 快照对 | 末次 tick | 末次轮数 |",
            "| --- | --- | --- | ---: | ---: | ---: | ---: |"]
    first = read("board-changes")
    for board, rows in series.items():
        _, end, elapsed, _, _, ticks, rounds, _ = rows[-1]
        elf = first[board + "-core"]["program"]["elf"][:12]
        text.append(f"| {board} | `{elf}` | {end} | {elapsed} | {len(rows)} | {ticks} | {rounds} |")
    text += ["", "首次沿用长测检查器时 F407 比例检查 FAIL，G474 和 H743 通过。旧长测以每轮 4 tick 核对 F407，"
             "D19a 和本次核心负载在 F407 都观察到 3 tick。按较早的 D19a 分板复核，"
             "F407、G474、H743 的 tick 分别为轮数乘 3、4、3 再加 2。该经验关系只约束这套负载。"
             "原检查器保留旧比例，H743 的[历史中断](../SOAK.md)仍单独跟踪。", "",
             "## 从需求到实现", "",
             "| 需求和当前结论 | 设计 | 实现或边界 | 关联主机命令 | 实板工况 |",
             "| --- | --- | --- | --- | --- |"]
    for claims, plans, paths, _, samples in GROUPS:
        links = " ".join(f"[{k} {chains[k]['result']}](MATRIX.md#{k.lower()})" for k in claims.split())
        docs = " ".join(f"[{p.split('/')[-1]}](../{p}.md)" for p in plans.split())
        impl = "<br>".join(f"[{Path(p).name}](../../{p})" for p in paths.split())
        selected = {aliases[c["command"]] for k in claims.split() for c in chains[k]["related_commands"]}
        tests = " ".join(f"[{n}](#{n.lower()})" for n in sorted(selected))
        text.append(f"| {links} | {docs} | {impl} | {tests or '—'} | {samples or '—'} |")
    text += ["", "## 从用例回查需求", "",
             "H 编号沿用历史用例名称，当前结论独立按本批实际命令和时间选择。"
             "H39 指安装后真实执行的临时目录命令。N 编号沿用前次新增命令。[14 项更新](../../tests/alpha/results/host32.json)与[模板更新](../../tests/alpha/results/templates33.json)按原命令号关联。主机、QEMU、构建和存档核对均不触碰探针。"
             "最新状态不覆盖此前的失败。", "",
             "| 编号 | 实际命令 | 最新 | 关联需求 |", "| --- | --- | --- | --- |"]
    for command, ident in sorted(aliases.items(), key=lambda x: x[1]):
        claims = " ".join(k for k, rec in chains.items() if any(c["command"] == command for c in rec["related_commands"]))
        text.append(f'| <a id="{ident.lower()}"></a>{ident} | `{command}` | {host[command]["status"]} | {claims} |')
    return "\n".join(text) + "\n"


def review_page(chains):
    """Publish the exact decisions from scope.py. The viewer filters rows, it cannot grant credit."""
    table = scope.catalogue(scope.historical())
    database = read("current")
    results = scope.evaluate(table, database)
    presets = (
        ("Protected", "", "共同参考范围", "B35"),
        ("Standard", "", "共同参考范围", "A01"),
        ("Protected", "A23 A24 A25 A52 A53 A54 B11 D12", "串口、DMA、ADC 与应用服务", "A52"),
        ("Standard", "A22a A22b A58", "F407 屏幕总线与 H743 外置存储", "A22a"),
        ("Protected", "A53 A54 B47 B48", "独立 RAM 存储服务与记录通道", "A53"),
        ("Protected", "A29 A30", "实验性原生存储和实卡", "B13h"),
        ("Protected", "A24 B49", "H743 开数据缓存后撤销 DMA", "B49"),
        ("Protected", "A20 A26 A27", "GPIO 授权、内部定时器与回环恢复", "B13e"),
        ("Standard", "A22c", "通用 SPI 与 I²C 组合事务", "A22c"),
        ("Standard", "A28 A30", "外部 CAN、UART 和 TF 卡读取", "A28"),
        ("Protected", "A28", "外部 CAN 与 UART 的受保护访问", "A28"),
        ("Protected", "A25 C09", "F407 运行中读取 ADC 报告", "C09"),
        ("Protected", "C12", "示例 4 ms 硬时限", "C12"),
        ("Standard", "C08 C10 C11 C13", "资源、性能与短时进展", "C13"),
        ("Protected", "D01 D02 D09 D10 D11 D12 D13", "工程追踪与复用资料", "D09"),
        ("Standard", "D07", "含 Rust 格式要求的基础检查", "D07"),
    )
    scenarios = []
    for mode, ids, title, start in presets:
        result = scope.assess(mode, ids.split(), table, results)
        keys = list(result["criteria"])
        require(start in keys and not set(keys) & scope.EXTENSIONS and
                all(result["criteria"][k] == chains[k]["result"] for k in keys), "invalid review scenario")
        command = "python tests/acceptance/scope.py --assess " + mode
        scenarios.append(dict(name=f"{mode} · {title}", focus=start, keys=keys, result=result["result"],
                              command=command + (" --include " + ids if ids else "")))
    rows, images, commands = {}, {}, {}
    for key, item in chains.items():
        images.update(item["related_images"])
        commands.update({c["id"]: c for c in item["related_commands"]})
        rows[key] = dict(title=item["title"], history=item["history"], status=item["result"],
                         category="R" if key in scope.EXTENSIONS else key[0],
                         design=item["design"], paths=item["implementation"],
                         checks=[e["id"] for e in item["evidence"]], samples=sorted(item["related_images"]),
                         tests=sorted(c["id"] for c in item["related_commands"]))
    grades = {key: value for entries in results.values() for key, value in entries}
    checks = {r["id"]: dict(status=grades[r["id"]], scope=r["scope"], path=r["record"], sha256=r["sha256"])
              for r in database["checks"]}
    data = dict(scenarios=scenarios, rows=rows, images=images, commands=commands, checks=checks,
                titles={**scope.TITLES, "R": "研究扩展"}, index=scope.checksum(CURRENT))
    template = Path(__file__).with_name("review.html.in").read_text("utf8")
    require(template.count("@@DATA@@") == 1, "missing review placeholder")
    source = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return template.replace("@@DATA@@", source.replace("<", "\\u003c"))


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--capture", type=Path, help="read sanitized, existing non-halting observation files")
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--write", action="store_true", help="regenerate trace report and offline review")
    mode.add_argument("--find", help="source, command, requirement, run, evidence path or image SHA-256")
    parser.add_argument("--output", type=Path, help="new observation record, only with --capture")
    args = parser.parse_args()
    if not __debug__ or bool(args.capture) != bool(args.output):
        parser.error("enable assertions and use --capture with --output")
    if args.capture:
        return capture(args.capture, args.output)
    chains = trace()
    check_incidents()
    check_adc_readback(read("adc-readback"))
    validate_tools()
    cache_pair.check(read("icache"), True)
    dma_cache.check(read("h743-dma"))
    series = short_check(read("continuity"), True)
    report = render(chains, series)
    for path, content in ((TRACE, report), (PAGE, review_page(chains))):
        if args.write:
            path.write_text(content, encoding="utf8", newline="\n")
        else:
            require(path.read_bytes() == content.encode(), "stale report " + path.name)
    if args.find is not None:
        rows = select(chains, args.find)
        print(json.dumps(rows, sort_keys=True, ensure_ascii=False))
        if not rows:
            raise SystemExit(1)
        return
    for query, key in (("driver/src/dma.rs", "B13a"), ("g474rc-quota-pll", "B16"),
                       ("h743zi-benchmark-icache", "C08"), ("H39", "A41"), ("h743zi-cached_dma", "B49"),
                       ("P13", "B13g"), ("F44", "D01"), ("ss_storage.c", "A53"),
                       ("ss_store.c", "B48"), ("nor_revoke.py", "B13h"), ("h743zi-nor-revoke", "B13h"),
                       ("f407ve-tf-owner-build", "A30"), ("mixed-pll", "C06"),
                       ("f407ve-field30-can_request", "A28"), ("h743zi-field30-tf_h7", "A30"),
                       ("F4-B-relay-build", "A28"), ("adc_contrast.py", "C09"), ("supply.py", "C12"),
                       ("h743zi-overnight-H7", "C06"), ("f407ve-relay-F4-B", "A28"),
                       ("f407ve-repeat-tf_f4", "A30"), ("h743zi-withdraw-H7", "B13h")):
        require(key in {r["requirement"] for r in select(chains, query)}, "trace query " + query)
    require(select(chains, "N01") and select(chains, "N29") and not select(chains, "N30"), "new command numbering")
    images = {k for r in chains.values() for k in r["related_images"]}
    print("PASS", len(chains), "requirements, 93 tests,", len(images),
          "linked examples, 142 reference configurations, 64 earlier ADC reads, 21 short-run negative checks")


if __name__ == "__main__":
    main()
