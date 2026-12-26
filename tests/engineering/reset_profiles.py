"""Check CubeMX startup assumptions against ST defaults and the emitted M33/M7 reload store."""
from argparse import ArgumentParser
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import tomllib

from tier_b_lab import DB, evidence, run_ss, save

# Independent expectations. See docs/HANDOFF.md for the ST source references.
CASES = {"STM32H563ZIT6": (64_000_000, 640), "STM32U375CET6": (12_000_000, 256),
         "STM32H723ZGT6": (64_000_000, 128)}


def reload_operand(text):
    # The tested optimized Thumb-2 sequence loads 0xe000e010 and stores the
    # immediate at +4. Reject a different sequence instead of matching a number
    # elsewhere in the disassembly. This is an inspection of these builds only.
    ins = [line.split("\t", 2)[2].split("@")[0].strip()
           for line in text.splitlines() if line.count("\t") >= 2]
    found = []
    for i in range(3, len(ins)):
        store = re.fullmatch(r"str\s+(r\d+), \[(r\d+), #4\]", ins[i])
        if not store:
            continue
        values = {}
        for command in ins[i-3:i]:
            op = re.fullmatch(r"mov([wt])\s+(r\d+), #(\d+)", command)
            if not op:
                break
            code, dest, literal = op.groups()
            if code == "w":
                values[dest] = int(literal)
            elif dest in values:
                values[dest] = (values[dest] & 65535) | (int(literal) << 16)
            else:
                break
        else:
            data, base = store.groups()
            if data != base and values.get(base) == 0xE000E010 and data in values:
                found.append(values[data])
    assert len(found) == 1, "review ss_arch_first instruction sequence"
    return found[0]


def read_reload(path):
    elf = path/".ss/build/firmware.elf"
    output = subprocess.check_output(["arm-none-eabi-objdump", "--disassemble=ss_arch_first", elf],
                                    encoding="utf8")
    return reload_operand(output)


def edits(project, raw, part):
    hw = project/"hardware.toml"
    def update(text, field, value):
        text, count = re.subn(r"(?m)^"+field+r"\s*=.*$", field+" = "+str(value), text)
        assert count == 1
        return text

    def check(text, accepted, diagnostic="SS203"):
        hw.write_text(text, encoding="utf8", newline="\n")
        result = run_ss(["validate", project], expect_ok=accepted)
        if not accepted:
            assert diagnostic in str(result), result
    try:
        if part.startswith("STM32H72"):
            # RM0468 Table 8. Only the fixed 128 KiB is usable without an explicit board assumption.
            check(update(raw, "ram_bytes", 320*1024), False)
            for field, limit in enumerate((320, 256, 192, 128)):
                source = raw.replace("[target]", "[target]\ntcm_axi_shared = "+str(field))
                check(update(source, "ram_bytes", limit*1024), True)
                check(update(source, "ram_bytes", limit*1024+8), False)
            check(raw.replace("[target]", "[target]\ntcm_axi_shared = 4"), False)
        else:
            # Also reject an old, structurally coherent profile without a digest.
            stale = 32_000_000 if part.startswith("STM32H5") else 4_000_000
            legacy = re.sub(r"(?m)^profile_sha256 = .*\n", "", raw)
            check(update(update(legacy, "cpu_hz", stale), "reset_clock_hz", stale), False)
            check(raw.replace("[target]", "[target]\ntcm_axi_shared = 0"), False)
    finally:
        hw.write_text(raw, encoding="utf8", newline="\n")


def exercise(work, before):
    results = []
    for part, (hz, kib) in CASES.items():
        project = work/part
        run_ss(["new", project, "minimal", "--mcu", part, "--db", DB, "--shared-sdk"])
        raw = (project/"hardware.toml").read_text("utf8")
        hw = tomllib.loads(raw)
        sys = tomllib.loads((project/"system.toml").read_text("utf8"))
        assert sys["kernel"]["tick_hz"] == 1000
        build = run_ss(["build", project])
        verified = run_ss(["verify", project])
        row = evidence(project, build, verified)
        cycles = int(re.search(r"const TICK_CYCLES:u32=(\d+);",
                               (project/".ss/build/bindings.rs").read_text("utf8"))[1])
        val = read_reload(project)
        ok = (hw["cpu_hz"] == hz == row["reset_hz"] and hw["ram_bytes"] == kib*1024
              and val+1 == cycles == hz//1000)
        row.update(expected_hz=hz, tick_hz=1000, expected_reload=hz//1000-1, reload=val,
                   expected_startup_ram=kib*1024, startup_ram=hw["ram_bytes"],
                   verdict="PASS" if ok else "FAIL")
        results.append(row)
        print(part, hw["cpu_hz"], hw["ram_bytes"], val, row["verdict"], flush=True)
        assert before or ok, row
        if not before:
            edits(project, raw, part)
    return results


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--before", action="store_true", help="record original inputs and differences")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="ss-clock-") as tmp:
        rows = exercise(Path(tmp), args.before)
    save(args.out, __file__, dict(phase="inherited" if args.before else "fixed", results=rows))
