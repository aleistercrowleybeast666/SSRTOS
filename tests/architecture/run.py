"""Run the shared SSRTOS scheduler in isolated bare-metal QEMU guests."""
import argparse
import json
import hashlib
from pathlib import Path
import subprocess
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "target" / "architecture"

PROFILES = {
    "r52": ("armv7r-none-eabi", "cortex-r52", 0x10000000, "arm", "mps3-an536"),
    "r5": ("armv7r-none-eabi", "cortex-r5", 0, "arm", "realview-eb"),
    "rv32": ("riscv32imac-unknown-none-elf", None, 0x80000000, "riscv32", "virt"),
    "rv64": ("riscv64imac-unknown-none-elf", None, 0x80000000, "riscv64", "virt"),
}


def compile_guest(name, inject=False):
    source = HERE / "probe.rs"
    target, cpu, origin, _, _ = PROFILES[name]
    folder = OUT / name
    folder.mkdir(parents=True, exist_ok=True)
    rust = ["rustc", "--edition=2021", "--target", target, "--cfg", name,
            "-Cpanic=abort", "-Copt-level=2", "-Cdebuginfo=1", "-Dwarnings"]
    # Keep v7-R integer codegen for R52: selecting the tuned Rust CPU can
    # introduce NEON even in integer-only copies before enabling the FPU.
    if name == "r5":
        rust += ["-Ctarget-cpu=" + cpu]
    extra = []
    for package in ["core", "kernel"]:
        lib = folder / f"libss_{package}.rlib"
        subprocess.run([*rust, "--crate-type=rlib", "--crate-name", "ss_"+package,
                        ROOT/package/"src/lib.rs", "-o", lib, *extra], check=True)
        extra += ["--extern", f"ss_{package}={lib}"]
    if inject:
        rust += ["--cfg", "inject_context"]
    elf = folder / ("bad-context.elf" if inject else "scheduler.elf")
    args = [*rust, source, "-L", folder, *extra, "-o", elf, "-Clink-arg=--threads=1",
            f"-Clink-arg=--defsym=CODE_BASE={origin}", f"-Clink-arg=-T{HERE/'model.ld'}"]
    if cpu:
        obj = folder / "entry.o"
        subprocess.run(["arm-none-eabi-gcc", "-mcpu="+cpu, "-marm", "-mfloat-abi=soft",
                        "-DMODEL_"+name.upper(), "-c", HERE/"arm_r.S", "-o", obj], check=True)
        args += [f"-Clink-arg={obj}"]
    subprocess.run(args, check=True)
    return elf


def machine(name, elf):
    _, cpu, _, system, board = PROFILES[name]
    cmd = ["qemu-system-"+system, "-M", board, "-display", "none", "-monitor", "none",
           "-nic", "none", "-no-reboot", "-serial", "none" if cpu else "stdio",
           "-icount", "shift=5,align=off,sleep=off"]
    if cpu:
        # Use only locally built probes. They use SYS_WRITE0 and SYS_EXIT.
        cmd += ["-semihosting-config", "enable=on,target=native"]
        if name == "r5":
            cmd += ["-cpu", cpu, "-audio", "none"]
        cmd += ["-smp", "1", "-device", f"loader,file={elf.name},cpu-num=0"]
    else:
        cmd += ["-cpu", name+",f=false,d=false,v=false,zfa=false,zfh=false,zfhmin=false,zfbfmin=false", "-smp", "1", "-bios", "none", "-kernel", elf.name]
    return cmd


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def contract():
    """Check all proof dependencies, then evaluate the single-frame trace."""
    path = ROOT / "proof/SSPartition.lean"
    src = path.read_text(encoding="utf-8")
    if re.search(r"\b(?:sorry|admit|axiom|unsafe|native_decide|run_tac)\b", src):
        raise ValueError("unresolved or unsupported proof")
    pin = (ROOT / "proof/lean-toolchain").read_text(encoding="utf-8").strip().split(":v")[1]
    version = subprocess.check_output(["lean", "--version"], text=True).strip()
    assert version.startswith("Lean (version " + pin + ","), version
    OUT.mkdir(exist_ok=True, parents=True)
    evaluation = OUT / "ProbeContract.lean"
    evaluation.write_text(src+"\n#eval SS.probeTrace 8 SS.probeInitial\n", encoding="utf-8", newline="\n")
    log = subprocess.check_output(["lean", "-t0", "-DwarningAsError=true", "-j2", evaluation],
                                  encoding="utf-8", timeout=50)
    names = re.findall(r"^theorem (\w+)", src, re.M)
    oracle = None
    audited = set()
    for row in log.strip().splitlines():
        if row.startswith("["):
            assert oracle is None
            oracle = bytes(json.loads(row))
            continue
        match = re.fullmatch(r"'SS\.(\w+)' (?:depends on axioms: \[([^\]]+)\]|does not depend on any axioms)", row)
        assert match and match[1] not in audited, row
        if match[2]:
            assert set(match[2].split(", ")) <= {"propext", "Classical.choice", "Quot.sound"}
        audited.add(match[1])
    assert names and set(names) == audited and len(oracle) == 8
    assert "probePeriodic" in audited and "probeQuotas" in audited
    print("PASS", len(audited), "Lean declarations, trace", oracle.hex(), flush=True)
    return dict(lean=version, source=digest(path), theorems=len(audited), frame_hex=oracle.hex())


def simulate(name, elf):
    if PROFILES[name][1]:
        # The monitor deliberately leaves FP and SIMD disabled.
        code = subprocess.check_output(["arm-none-eabi-objdump", "-d", elf], encoding="utf-8")
        assert not re.search(r"^\s*[a-f0-9]+:\s+[a-f0-9]{8}\s+v[a-z0-9.]+\s", code, re.M), \
            "SIMD or FP instruction in scalar test"
    cmd = machine(name, elf)
    r = subprocess.run(cmd, cwd=elf.parent, capture_output=True, timeout=20)
    text = (r.stdout + r.stderr).decode("utf-8", errors="replace").replace("\r", "")
    return r.returncode, text


def check(name, evidence):
    elf = compile_guest(name)
    rc, log = simulate(name, elf)
    (elf.parent / "trace.log").write_text(log, encoding="utf-8", newline="\n")
    assert rc == 0 and "SSRTOS PASS " in log and "FAIL" not in log, (name, log[-400:])
    expected = {"r52": ("d13", 30, 125000), "r5": ("c15", 36, 2000),
                "rv32": ("rv32", 7, 20000), "rv64": ("rv64", 7, 20000)}
    cpu_id, irq, counts = expected[name]
    assert f"SSRTOS id={cpu_id} irq={irq} counts={counts}" in log
    found = re.findall(r"^SSRTOS TRACE ([0-9a-f]+)$", log, re.M)
    assert len(found) == 1
    trace = bytes.fromhex(found[0])
    frame = bytes.fromhex(evidence["frame_hex"])
    assert trace == frame * 128, "hardware-model trace disagrees with Lean"
    slots = [tick & 3 for tick in trace]
    charges = [slots.count(i) for i in range(4)]
    switches = sum(a != b for a, b in zip(slots, slots[1:]+slots[:1]))
    deadlines = sum(((tick >> 4) & 7).bit_count() for tick in trace)
    assert charges == [256, 128, 512, 128] and switches == 512 and deadlines == 384
    result = re.search(r"^SSRTOS PASS ticks=(\d+) now=(\d+) switches=(\d+) charges=([\d,]+) deadline_events=(\d+) worker_updates=([\d,]+)$", log, re.M)
    assert result and list(map(int, result.group(1, 2, 3))) == [len(trace), 512, switches]
    assert [int(s) for s in result[4].split(",")] == charges and int(result[5]) == deadlines
    work = [int(s) for s in result[6].split(",")]
    assert len(work) == 4 and all(x > 0 for x in work)
    bad = compile_guest(name, inject=True)
    failed, negative = simulate(name, bad)
    assert failed and "SSRTOS FAIL" in negative and "context marker" in negative and "PASS" not in negative, negative[-300:]
    target, cpu, _, system, board = PROFILES[name]
    version = subprocess.check_output(["qemu-system-"+system, "--version"], text=True).splitlines()[0]
    print(f"PASS {name} {board} {len(trace)} ticks, {switches} switches, full trace and context rejection", flush=True)
    return dict(cpu=cpu or name, target=target, model=board, qemu=version,
                elf_sha256=digest(elf), trace_sha256=hashlib.sha256(trace).hexdigest(),
                irq=irq, counts_per_tick=counts, tick_hz=500, ticks=len(trace), final_tick=512,
                switches=switches, charges=charges, expected_deadline_events=deadlines,
                frame_repetitions=128, context_error_rejected=True, hardware_verified=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUT / "probe.json")
    parser.add_argument("profiles", nargs="*")
    args = parser.parse_args()
    if not __debug__ or not set(args.profiles).issubset(PROFILES):
        raise SystemExit("Python assertions and supported profiles required")
    evidence = contract()
    rows = [check(key, evidence) for key in (args.profiles or PROFILES)]
    data = {"scope": "QEMU_INTEGER_TRACE_ONLY", "contract": evidence, "targets": rows}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, indent=2)+"\n", encoding="utf-8", newline="\n")
