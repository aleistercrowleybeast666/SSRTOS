"""F407 diagnostic trace ABI. No connections or writes to a target here."""
import hashlib
from pathlib import Path
import statistics
import struct
import subprocess

METRICS = ("thread_id", "notify_send", "semaphore_take", "mutex_lock", "queue_send",
           "state_write", "fanout_write", "switch", "mpu", "wake", "restart",
           "budget_stop", "systick_phase", "tick_body")
CAPACITY = 32
LENGTH = 24 + 4 * len(METRICS) * (CAPACITY + 1)


def decode(raw, frequency):
    if len(raw) != LENGTH:
        raise ValueError("wrong sampler width")
    magic, version, status, hz, rows, cols = struct.unpack_from("<4s5I", raw)
    if (magic, version, hz, rows, cols) != (b"SSC1", 1, frequency, len(METRICS), CAPACITY):
        raise ValueError("missing or incompatible counter header")
    if status != 1:
        raise ValueError({2: "DWT unavailable", 3: "CYCCNT not advancing"}.get(status, "invalid DWT state"))
    data = {}
    for index, name in enumerate(METRICS):
        count, *values = struct.unpack_from("<33I", raw, 24 + index * 132)
        if count > CAPACITY or any(values[count:]):
            raise ValueError("invalid or incomplete counter publication")
        values = values[:count]
        row = {"cycles": values, "count": count}
        if count:
            row.update(min=min(values), median=statistics.median(values), max=max(values))
        data[name] = row
    if not any(row["count"] for row in data.values()):
        raise ValueError("empty cycle capture")
    return {"source": "DWT-CYCCNT", "clock_hz_configured": hz, "clock_hz_measured": None,
            "sha256": hashlib.sha256(raw).hexdigest(), "metrics": data, "wcet": None,
            "all_slots_filled": all(r["count"] == CAPACITY for r in data.values()),
            "external_irq_latency": None, "physical_stop_bound": None}


def range_plan(elf: Path):
    """Inspect only a private copy of the already verified ELF."""
    nm = subprocess.check_output(["arm-none-eabi-nm", "-S", elf], text=True, timeout=10)
    matches = [line.split() for line in nm.splitlines() if line.endswith(" ss_arch_cycle_samples")]
    if len(matches) != 1 or len(matches[0]) != 4:
        raise ValueError("missing unique sampler allocation")
    addr, size = (int(t, 16) for t in matches[0][:2])
    if size != LENGTH or addr % 4 or not 0x20000000 <= addr <= 0x20020000 - size:
        raise ValueError("sampler outside reference RAM")
    raw = elf.read_bytes()
    if raw[:6] != b"\x7fELF\x01\x01":
        raise ValueError("expected ELF32 little endian")
    table, = struct.unpack_from("<I", raw, 28)
    width, count = struct.unpack_from("<HH", raw, 42)
    if width != 32 or not 1 <= count <= 128:
        raise ValueError("invalid program header count or size")
    flash = []
    for n in range(count):
        kind, offset, _, base, length = struct.unpack_from("<5I", raw, table + n * width)
        if kind == 1 and length:
            if not (0x08000000 <= base < base + length <= 0x08100000 and offset + length <= len(raw)):
                raise ValueError("unexpected flash segment")
            flash.append((base, raw[offset:offset + length]))
    if not flash:
        raise ValueError("empty target image")
    return addr, flash


def commands(address, flash):
    # Probe only an already running board. No reset, erase, flash or option writes.
    # Restore execution after the read even if a dump fails.
    dumps = [f"dump_image capture.bin {address:#x} {LENGTH}"]
    dumps += [f"dump_image part{i}.bin {base:#x} {len(data)}" for i, (base, data) in enumerate(flash)]
    return [
        "init",
        "set cpu [target current]",
        'if {[$cpu curstate] ne "running"} {shutdown error}',
        "halt 3000",
        "set failed [catch {" + "\n".join(dumps) + "} details]",
        "resume",
        'if {$failed} {echo $details; shutdown error}',
        "shutdown",
    ]


def compare(folder, segments, frequency):
    for index, (_, data) in enumerate(segments):
        if (folder / f"part{index}.bin").read_bytes() != data:
            raise ValueError("target image differs from the verified ELF")
    return decode((folder / "capture.bin").read_bytes(), frequency)
