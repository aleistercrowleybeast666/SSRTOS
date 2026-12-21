"""Guarded demonstrations. Project creation and replay do not open a probe."""
from pathlib import Path
import tomllib

import swd
import nor_fixture
import media_fixture
from service_probe import MODELS, require

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"
MULTI = "multiboard_demo"
DISPLAY = "display_demo"
STORAGE = "storage_demo"
NOR = {STORAGE: 0, **nor_fixture.CASES}
MEDIA = media_fixture.CASES
CASES = {MULTI, DISPLAY, *NOR, *MEDIA}


def template(case, name):
    if case in MEDIA:
        return tomllib.loads(media_fixture.inputs(case[4:])[name + ".toml"].decode())
    if case in nor_fixture.CASES:
        return tomllib.loads(nor_fixture.inputs(case)[name + ".toml"].decode("utf8"))
    return tomllib.loads((EXAMPLES / case / (name + ".toml")).read_text("utf8"))


def validate(hw, cfg):
    case = cfg["name"]
    require(case in CASES and cfg == template(case, "system"), "unexpected demonstration config")
    model = hw["mcu"]
    require(model in MODELS, "unexpected MCU")
    _, size, hz = MODELS[model]
    if case in MEDIA:
        require(model == "STM32F407VET6" and hw == template(case, "hardware") and cfg["mode"] == "Standard"
                and not cfg["kernel"]["mpu"] and cfg["services"]["storage"]["backend"] == "Ram",
                "expected the flat in-memory F407 profile")
    if case in NOR:
        require(model == "STM32H743ZIT6" and hw == template(STORAGE, "hardware")
                and hw["bindings"] == {"archive": "QUADSPI"} and hw["cpu_hz"] == 64000000,
                "unexpected flash board or wiring")
    if case == DISPLAY:
        require(model == "STM32F407VET6" and hw == template(case, "hardware")
                and hw["bindings"] == {"display": "I2C2"} and hw["pins"] == {
                    "PB10": "I2C2_SCL", "PB11": "I2C2_SDA"}, "unexpected panel wiring")
    if case == MULTI or case in MEDIA:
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


def storage(rows, case):
    stage = NOR[case]
    region = 0x7ff000 if case == STORAGE else nor_fixture.SCRATCH
    require(len(rows) == 2, "two committed snapshots required")
    for row in rows:
        require(len(row) == 22 and all(type(x) is int and 0 <= x <= 0xffffffff for x in row),
                "malformed storage report")
        magic, version, fail, n, ticks, jedec, sig, commit, density, param, offset, sr1, sr2, sr3 = row[:14]
        before, after, size, action, programs, erases, elapsed, end = row[14:]
        require((magic, version, fail, action) == (0x53534e31, 1, 0, stage) and end == commit == n > 0
                and jedec == 0xef4017 and sig == 0x50444653 and density == 0x03ffffff
                and param & 0xff03 == 0x2001
                and max(sr1, sr2, sr3) <= 255 and not sr1 & 3 and elapsed > 0,
                "unexpected geometry, transfer count or status")
        if case in nor_fixture.TRIALS:
            expected = {
                5: (1, 2, 26656, 13, 0),  # real library creates then reopens
                6: (2, 2, 25152, 0, 0),   # independent read-only firmware
                7: (2, 1, 24576, 0, 2),   # exact plan → blank
                8: (1, 1, 24576, 0, 0),   # independent empty verification
            }
            require(offset == 0x6000 and (sr1, sr2, sr3) == (0, 2, 96) and param == 0xfff920e5
                    and (before, after, size, programs, erases) == expected[stage],
                    "unexpected littlefs region, transaction counts or status")
            continue
        if stage == 4:
            require(offset == programs == erases == 0 and size == 65536 and before == after <= 255,
                    "invalid read-only blank map")
            continue
        if stage == 3:
            sectors = after or 2048
            expected = 0x7ff000 - (sectors - 1) * 4096
            full = 1 + int(after > 1)
            require(before <= 4096 and programs == erases == 0 and 0 <= after <= 2048
                    and full * 4096 + (sectors - full) * 16 <= size <= sectors * 4096 and size % 16 == 0
                    and offset == (expected if after else 0)
                    and (before == 0) == (after == 1), "unconfirmed scratch survey")
            continue
        require(offset == region and size == 8192, "unexpected test area")
        if stage == 0:
            require(before == after and before in (1, 2, 3) and programs == erases == 0, "read-only mismatch")
            expected = {"nor_before": 1, "nor_readback": 2, "nor_after": 1}.get(case)
            require(expected is None or before == expected, "unexpected persistence state")
        elif stage == 1:
            require((before, after, programs, erases) == (1, 2, 1, 0), "program verification failed")
        elif stage == 2:
            require((before, after, programs, erases) == (2, 1, 0, 1), "sector cleanup failed")
        else:
            raise ValueError("unknown storage action")
    a, b = rows
    require(a[8:-1] == b[8:-1] and b[3] > a[3] and b[4] > a[4], "storage check repeated or stalled")
    if stage == 4:
        return dict(delta=dict(rounds=b[3] - a[3], ticks=b[4] - a[4]), jedec=hex(jedec),
                    blank_mask=before, bytes_read=size, programs=programs, erases=erases,
                    status_bytes=[sr1, sr2, sr3])
    if stage == 3:
        return dict(delta=dict(rounds=b[3] - a[3], ticks=b[4] - a[4]), jedec=hex(jedec),
                    last_sector_used=before, searched_sectors=after or 2048,
                    blank_offset=offset if after else None, bytes_read=size,
                    programs=programs, erases=erases, status_bytes=[sr1, sr2, sr3])
    states = {1: "blank", 2: "littlefs" if case in nor_fixture.TRIALS else "marker", 3: "other"}
    return dict(delta=dict(rounds=b[3] - a[3], ticks=b[4] - a[4]), jedec=hex(jedec), mode="1-1-1",
                duration_ticks=elapsed, status_bytes=[sr1, sr2, sr3], offset=offset,
                region_bytes=8192 if case in nor_fixture.TRIALS else 4096,
                bytes_read=size, before=states[before], after=states[after],
                programs=programs, erases=erases, capacity_bytes=(density + 1) // 8)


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
    if case in MEDIA:
        require(model == "STM32F407VET6" and data["systick_load"] == hz // 500 - 1 and address % 4 == 0
                and base <= address <= base + size - 56, "unexpected RAM test address")
        points = multiboard(data["reports"])
        require(all(data[key] == value for key, value in points.items()), "changed RAM test counters")
        return points
    if case == DISPLAY:
        require(model == "STM32F407VET6" and data["systick_load"] == 15999 and address % 4 == 0
                and base + size - 8192 <= address <= base + size - 2048 - 60,
                "bad panel location or SysTick")
        points = display(data["reports"])
        require(all(data[key] == value for key, value in points.items()), "display summary changed")
        return points
    if case in NOR:
        require(model == "STM32H743ZIT6" and data["systick_load"] == 63999 and address % 4 == 0
                and base <= address <= base + size - 88, "bad flash report location or SysTick")
        points = storage(data["reports"], case)
        require(all(data[key] == value for key, value in points.items()), "flash summary changed")
        return points
    raise ValueError("missing decoder")


def observe(serial, model, out, folder, image, ranges, case, seconds, halt_check):
    require(halt_check, "use --halt-check for two isolated snapshots")
    require(not image["simulation"] and image["flash"]["capacity"] == 131072, "unexpected layout")
    if case == DISPLAY:
        require(image["mode"] == "Standard" and model == "STM32F407VET6", "wrong panel image")
        words, decode = 15, display
        address = swd.application_symbol(out, folder, image, "panel", "s_bench_report", words * 4)
    elif case in MEDIA:
        require(image["mode"] == "Standard" and model == "STM32F407VET6", "wrong RAM profile")
        words, decode = 14, multiboard
        address = swd.address_of(folder / "firmware.elf", "s_bench_report", words * 4, 0x20000000, 0x20020000)
    elif case == MULTI:
        timer = image["time_enforcement"]
        require(image["mode"] == "Protected" and timer["source"] == "TIM5_CH1"
                and timer["forced_compare_vector"] and timer["unit_counts"] == MODELS[model][2] // 500,
                "physical budget compare missing")
        words, decode = 14, multiboard
        address = swd.application_symbol(out, folder, image, "sampler", "s_bench_report", words * 4)
    elif case in NOR:
        require(image["mode"] == "Standard" and model == "STM32H743ZIT6", "wrong external flash image")
        words = 22
        decode = lambda rows: storage(rows, case)
        address = swd.address_of(folder / "firmware.elf", "s_bench_report", words * 4, 0x24000000, 0x24080000)
    else:
        raise ValueError("unknown demonstration")
    info, groups = swd.read_status(serial, model, address, words, seconds, ranges, folder, halt_check,
                                   phase_scan=True, bracket_commit=True)
    require(all(len(group) == 2 and group[0] == group[1] for group in groups), "unstable halted report")
    rows = [group[0] for group in groups]
    data = dict(info, test=case, status_address=hex(address), interval_s=seconds, reports=rows,
                frequency_measured=False, result="PASS", **decode(rows))
    replay(dict(data, model=model))
    return data
