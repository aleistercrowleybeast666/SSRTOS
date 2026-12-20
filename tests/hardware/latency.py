"""Replay tick and notification timing on a fixed, pin-free M4 workload."""
from hashlib import sha256
from pathlib import Path
import struct

import swd

COUNT = 256
LENGTH = 24 + COUNT * 16
MODELS = {"STM32F407VET6": 16_000_000, "STM32G474RCT6": 16_000_000,
          "STM32H743ZIT6": 64_000_000}
NAMES = ("gap", "wake", "notify")


def check(condition, message):
    if not condition:
        raise ValueError(message)


def validate(hw, system):
    check(hw["mcu"] in MODELS and hw["cpu_hz"] == MODELS[hw["mcu"]]
          and hw["board"] == "SWD-HSI" and hw["flash_bytes"] == 131072
          and not any(hw.get(k) for k in ("devices", "pins", "icache", "dcache", "sdram"))
          and hw.get("ram_bank", "Main") == "Main", "invalid latency stand")
    k = system["kernel"]
    check(system["name"] in ("bench_latency", "bench_compact") and system["mode"] == "Standard"
          and k.get("compact_stack", False) == (system["name"] == "bench_compact")
          and system["build"]["opt"] == "s" and system["build"]["lto"]
          and not system.get("services") and k["tick_hz"] == 1000
          and not any(k.get(key) for key in ("mpu", "tickless", "job_trace", "schedule_trace", "cycle_trace")),
          "unexpected workload")
    app, = system["apps"]
    check(app["name"] == "clock" and app["sources"] == ["latency.c"]
          and [(item["entry"], item["priority"], item["stack_bytes"], item.get("notify", False))
               for item in app["threads"]] == [("Latency_Run", 2, 1024, True), ("Latency_Work", 9, 1024, False)],
          "invalid thread configuration")


def analyze(raw, hz, version=2):
    check(len(raw) == LENGTH, "truncated latency trace")
    magic, error, period, first, count, complete = struct.unpack_from("<6I", raw)
    check(version in (1, 2) and magic == 0x53534C30 + version and error == 0, f"board latency error {error}, magic {magic:#x}")
    check(period * 1000 == hz and first < period and count == COUNT and complete == 0x53530000,
          f"inconsistent clock, missing rows or uncommitted capture ({count})")
    rows = list(struct.iter_unpack("<4I", raw[24:]))
    for i, row in enumerate(rows):
        check(row[0] == first + 2 * (i + 1) and all(0 < x < period for x in row[1:])
              and row[2] + row[3] < period, f"late or invalid round {i + 1}")
    metrics = {}
    for column, name in enumerate(NAMES, 1):
        v = sorted(x[column] for x in rows)
        metrics[name] = dict(min=v[0], median=(v[127]+v[128])/2, p99=v[253], max=v[-1])
    return dict(raw_sha256=sha256(raw).hexdigest(), samples=[list(row) for row in rows],
                cpu_hz=hz, tick_hz=1000, first=first, count=count, metrics=metrics)


def stack_floor(model, image):
    base, size = {"STM32F407VET6": (0x20000000, 131072),
                  "STM32G474RCT6": (0x20000000, 98304),
                  "STM32H743ZIT6": (0x24000000, 524288)}[model]
    ram = image["ram"]
    check((ram["base"], ram["capacity"], ram["msp"]) == (base, size, 1536)
          and ram["compact_stack_requested"] and ram["compact_stack_active"]
          and ram["application_partitions"] == 0, "unexpected compact stack layout")
    return base + size - 1536


def stack_usage(raw):
    check(len(raw) == 1536, "invalid stack span")
    # Store only which words differ. Never publish the contents of the stack.
    touched = sum((v != 0xa55a3cc3) << i for i, (v,) in enumerate(struct.iter_unpack("<I", raw)))
    return bitmap_usage(f"{touched:096x}")


def bitmap_usage(bits):
    check(len(bits) == 96 and all(c in "0123456789abcdef" for c in bits), "invalid watermark")
    touched = int(bits, 16)
    check(touched != 0 and touched & ((1 << 64) - 1) == 0, "empty watermark or low MSP margin")
    margin = ((touched & -touched).bit_length() - 1) * 4
    return dict(word_bitmap=bits, pattern_prefix=margin, changed_suffix=1536-margin)


def compare(folder, segments, hw, image, fixture, name):
    for i, (_, expected) in enumerate(segments):
        check((folder / f"part{i}.bin").read_bytes() == expected, "target differs from verified ELF")
    data = analyze((folder / "capture.bin").read_bytes(), hw["cpu_hz"])
    if name == "bench_compact":
        data["watermark"] = stack_usage((folder / "msp.bin").read_bytes())
    return dict(data, format="SSL2", test=name, result="PASS", physical_wcet_proven=False,
                frequency_measured=False, source_sha256=sha256((Path(fixture) / "latency.c").read_bytes()).hexdigest(),
                flash_programmed=image["flash"]["programmed_bytes"],
                ram_reserved=image["ram"]["loaded_or_reserved"], msp=image["ram"]["msp"])


def replay(record):
    model = record["model"]
    hz = MODELS[model]
    if record["test"] == "bench_compact":
        mark = record["watermark"]
        check(record["msp"] == 1536 and bitmap_usage(mark["word_bitmap"]) == mark, "invalid MSP result")
    else:
        check(record["msp"] == 4096 and "watermark" not in record, "unexpected compact MSP measurement")
    check(record["test"] in ("bench_latency", "bench_compact") and record["result"] == "PASS"
          and record["matched_elf"] and record["halted_for_sampling"]
          and record["cfsr"] == 0 and record["vtor"] == "0x8000000" and record["hsi_field"]
          and record["systick_load"] == hz // 1000 - 1
          and record["physical_wcet_proven"] is False and record["frequency_measured"] is False,
          "wrong board or timing provenance")
    rows = record["samples"]
    check(len(rows) == COUNT and all(len(r) == 4 and all(type(v) is int and 0 <= v < 2**32
          for v in r) for r in rows), "invalid samples")
    version = {"SSL1": 1, "SSL2": 2}[record.get("format", "SSL1")]
    raw = struct.pack("<6I", 0x53534C30 + version, 0, hz // 1000, record["first"], COUNT, 0x53530000)
    raw += b"".join(struct.pack("<4I", *r) for r in rows)
    result = analyze(raw, hz, version)
    check(all(record[key] == value for key, value in result.items()), "latency record changed")
    return result


def area(elf, image):
    lo = image["ram"]["base"]
    hi = lo + image["ram"]["capacity"] - image["ram"]["msp"]
    addr = swd.address_of(elf, "s_latency", LENGTH, lo, hi)
    check(not image["simulation"] and not image["verified_protected"], "unexpected build type")
    return {"address": addr, "bytes": LENGTH}
