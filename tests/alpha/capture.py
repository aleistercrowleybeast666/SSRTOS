"""One read-only halt, verified LOAD segments and a bounded application symbol."""
from pathlib import Path
import re
import struct
import tempfile
import alpha_support as c
from alpha_support import require, swd


def halted(project, fixture, serial, program, app, symbol, length, *, extras=(), wait_ms=0):
    _, hw, system = fixture
    model, elf = hw["mcu"], program["elf"]
    out, image, ranges = c.confirmed(project, fixture, elf)
    require(program["verified"] and program["model"] == model
            and program["config"] == image["configuration_sha256"]
            and 0 <= wait_ms <= 60000, "wrong verified image")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        addr = swd.application_symbol(out, folder, image, app, symbol, length)
        fields = (0xe000ed08, 0xe000e014, 0xe000ed28, 0xe000ed14)
        regs = " ".join(f"[ss_read {a:#x} 32]" for a in fields)
        commands = [*swd.identity(model), f'dump_image capture.bin {addr:#x} {length}',
                    f'echo [format "SS_OBS %08x %08x %08x %08x" {regs}]']
        for i, (other, field, size) in enumerate(extras):
            loc = swd.application_symbol(out, folder, image, other, field, size)
            commands.append(f"dump_image other{i}.bin {loc:#x} {size}")
        commands.extend(c.dump_segments(ranges, "after"))
        commands.append(f'dump_image again.bin {addr:#x} {length}')
        core = swd.confirm_core(serial, model)
        require(all(core[k] == program[k] for k in ("cpuid", "idcode")), "unexpected target")
        lines = ["init", *swd.identity(model, core_only=True), f"sleep {wait_ms}", "halt 3000",
                 "set failed [catch {" + "\n".join(commands) + "} details]", "resume",
                 "if {$failed} {echo $details; shutdown error}", "shutdown"]
        log = c.connection(serial, model, folder, lines)
        ids = re.findall(r"(?m)^SS_LIVE (\w+) (\w+) (\d+)\s*$", log)
        require(ids == [(core["cpuid"], core["idcode"], str(program["flash_kib_observed"]))],
                "missing target identity")
        c.verify_segments(folder, ranges, "after")
        raw = (folder / "capture.bin").read_bytes()
        require(len(raw) == length and raw == (folder / "again.bin").read_bytes(), "halted copy mismatch")
        line, = re.findall(r"(?m)^SS_OBS ([0-9a-fA-F ]+)\s*$", log)
        vtor, load, cfsr, ccr = (int(w, 16) for w in line.split())
        meta = c.observation(program, system["name"], matched_elf=True, vtor=hex(vtor),
                             systick_load=load, cfsr=cfsr, ccr=hex(ccr), address=hex(addr),
                             matching_halted_copies=2)
        more = [(folder / f"other{i}.bin").read_bytes() for i in range(len(extras))]
        return meta, raw, more


def words(value):
    return list(struct.unpack(f"<{len(value)//4}I", value))
