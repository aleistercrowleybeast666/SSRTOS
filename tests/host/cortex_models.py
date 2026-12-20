"""Run CPU-only reference ports in the selected QEMU model and inspect images."""
import argparse
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

from editor import ROOT, run
from thumb import VERIFIER

# model, CPU, GCC architecture attribute, machine, vector count, floating-point
CASES = [
    ("QEMU_AN505", "cortex-m33", 17, "mps2-an505", 124, True),
    ("QEMU_AN547", "cortex-m55", 21, "mps3-an547", 128, True),
    ("ARM_M23_REF", "cortex-m23", 16, "mps2-an505", 124, False),
    ("ARM_M1_REF", "cortex-m1", 12, "microbit", 32, False),
    ("ARM_M35P_REF", "cortex-m35p", 17, "mps2-an505", 124, True),
    ("ARM_M52_REF", "cortex-m52", 21, "mps3-an547", 128, True),
    ("ARM_M85_REF", "cortex-m85", 21, "mps3-an547", 128, True),
    ("QEMU_NRF51", "cortex-m0", 12, "microbit", 32, False),
    ("ARM_M0PLUS_REF", "cortex-m0plus", 12, "microbit", 32, False),
]


def check(base, expected):
    part, cpu, attr, machine, irq, fp = expected
    path = base / part
    run("port", "new", path, "--level", "arch", "--mcu", part)
    profile = run("port", "check", path)
    chip = profile["profile"]
    assert profile["configuration_valid"] and profile["hardware_status"] == "UNKNOWN"
    assert chip["cpu"] == cpu and chip["irq_count"] == irq and chip["simulation"] == machine
    assert bool(chip["fpu"]) == fp and not chip["mpu"] and not chip["protected"]
    assert profile["database"] == {} and "platform/stm32" not in profile["candidates"]
    run("flash", path, error="SS722")
    sample = "m33" if fp else "m0"
    folder = ROOT / "examples" / sample
    for name in ("system.toml", "context.c" if fp else "watch.c"):
        shutil.copyfile(folder / name, path / name)
    ordinary = run("build", path)
    assert ordinary["image"] == "IMAGE_CONSISTENT"
    run("verify", path)
    result = run("test", path)
    trace = result["simulation"]
    assert "RESULT 0 FAULTS 0" in trace and all(f"THREAD {k} " in trace for k in (0,1))
    assert machine in trace and run("verify", path, "--simulation")["image"] == "IMAGE_CONSISTENT"
    out = path / ".ss/simulation"
    binary = (out / "firmware.bin").read_bytes()
    assert bool(struct.unpack_from("<I", binary, 28)[0]) == fp
    labels = json.loads(subprocess.check_output([VERIFIER, path, "simulation"]))
    assert labels["cpu"] == cpu and labels["interrupts"] == irq
    elf = out / "firmware.elf"
    flags = subprocess.check_output(["arm-none-eabi-readelf", "-A", elf])
    assert (b"Tag_ABI_VFP_args: VFP registers" in flags) == fp and b"Tag_MVE_arch" not in flags
    code = subprocess.check_output(["arm-none-eabi-objdump", "-d", elf]).lower()
    assert (b"psplim" in code and b"msplim" in code) == (attr >= 16)
    assert (b"vstmd" in code) == fp
    original = elf.read_bytes()
    # The attribute section is non-loadable. The independent verifier
    # should refuse an inconsistent CPU profile even with an unchanged BIN.
    seq = bytes((6,attr,7,ord("M"),9))
    idx = original.index(seq, original.index(b"aeabi\0") + 6)
    for offset in [1, 3, 5]:
        changed = bytearray(original)
        changed[idx+offset] ^= 1
        elf.write_bytes(changed)
        reject = subprocess.run([VERIFIER, path, "simulation"], capture_output=True)
        assert reject.returncode == 4 and b"CPU profile" in reject.stderr, reject.stderr
    elf.write_bytes(original)
    print(f"PASS {part} {cpu} {machine} context x256, three attribute rejections", flush=True)
    return dict(profile=part, cpu=cpu, machine=machine, scope=chip["simulation_scope"],
                entry=sample, context_rounds=256, fp_registers=fp, psplim=attr>=16,
                target_flash=ordinary["flash_programmed"], target_ram=ordinary["ram_reserved"],
                simulation_elf=labels["elf_sha256"], simulation_trace=trace.splitlines()[1:],
                hardware_verified=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "target/acceptance/cortex-m.json")
    parser.add_argument("parts", nargs="*")
    options = parser.parse_args()
    if not __debug__ or not set(options.parts).issubset(c[0] for c in CASES):
        raise SystemExit("Python assertions and supported parts required")
    catalog = {p["mcu"] for p in run("catalog")["profiles"] if p["cpu_reference"]}
    assert catalog == {c[0] for c in CASES}
    with tempfile.TemporaryDirectory(prefix="SSRTOS models ") as tmp:
        results = [check(Path(tmp), row) for row in CASES if not options.parts or row[0] in options.parts]
    options.output.parent.mkdir(exist_ok=True, parents=True)
    options.output.write_text(json.dumps(results, indent=2)+"\n", encoding="utf-8", newline="\n")
