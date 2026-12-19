"""Cycle sampler parser, snapshot plan, feature gate and unavailable counter."""
import json
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile

from editor import ROOT, run

sys.path.insert(0, str(ROOT / "tests" / "hardware"))
import samples
sys.path.insert(0, str(ROOT / "tests" / "performance"))
from qemu_bench import symbols


def rejects(action):
    try:
        action()
    except ValueError:
        return
    raise AssertionError("invalid cycle samples accepted")


def binary_format(home, segments):
    raw = bytearray(samples.LENGTH)
    struct.pack_into("<4s5I", raw, 0, b"SSC1", 1, 1, 16_000_000, 14, 32)
    read = lambda: samples.decode(raw, 16_000_000)
    rejects(read)
    for i in range(14):
        struct.pack_into("<33I", raw, 24 + 132 * i, 32, *range(1, 33))
    result = read()
    assert result["all_slots_filled"] and result["metrics"]["budget_stop"]["median"] == 16.5
    for offset, value in [(0, 0), (4, 2), (8, 2), (8, 3), (12, 120), (16, 4), (20, 33), (24, 33), (24, 31)]:
        bad = bytearray(raw)
        struct.pack_into("<I", bad, offset, value)
        rejects(lambda: samples.decode(bad, 16_000_000))
    rejects(lambda: samples.decode(raw[:-1], 16_000_000))
    for i, (_, data) in enumerate(segments):
        (home / f"part{i}.bin").write_bytes(data)
    (home / "capture.bin").write_bytes(raw)
    assert samples.compare(home, segments, 16_000_000) == result
    (home / "part0.bin").write_bytes(b"wrong")
    rejects(lambda: samples.compare(home, segments, 16_000_000))
    print("PASS synthetic samples, bad widths/status/sequence/clock rejected, wrong flash rejected", flush=True)


def emulate_reader(plan):
    # Tcl without Tk creates no graphical window. No OpenOCD process is used.
    import tkinter
    for state, failed in [("running", False), ("running", True), ("halted", False)]:
        interp = tkinter.Tcl()
        interp.setvar("state", state)
        interp.setvar("fail_dump", int(failed))
        interp.eval("""
            set actions {}
            proc target {cmd} { return cpu0 }
            proc cpu0 {cmd} { return $::state }
            proc init {} {}
            proc halt {t} { lappend ::actions halt }
            proc resume {} { lappend ::actions resume }
            proc dump_image {path base bytes} {
                lappend ::actions dump
                if {$::fail_dump} {error "simulated capture error"}
            }
            proc echo {msg} {}
            proc shutdown {args} {
                lappend ::actions shutdown
                if {[llength $args]} {error "stopped"}
            }
        """)
        code = interp.call("catch", "\n".join(plan))
        actions = interp.eval("set actions").split()
        assert bool(code) == (failed or state != "running")
        if state == "running":
            assert actions[0] == "halt" and actions[-2:] == ["resume", "shutdown"]
            assert actions.count("dump") == (1 if failed else sum(step.count("dump_image ") for step in plan))
        else:
            assert actions == ["shutdown"]
    print("PASS offline Tcl plan for running/halted target and interrupted dump", flush=True)


def proxy(home, out, address):
    # Run the ordinary ELF unchanged. A zero, stalled or unavailable emulated
    # DWT must not produce measurements, even when regular SVC tests pass.
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        endpoint = "127.0.0.1:" + str(listener.getsockname()[1])
    elf = out / "firmware.elf"
    passed = symbols(out / "app_0/app.elf")["Bench_Accept"]
    fault = symbols(elf)["ss_arch_fault"]
    svc = symbols(elf)["ss_arch_svc"]
    program = f"""set confirm off
set pagination off
hbreak *{passed:#x}
hbreak *{fault:#x}
continue
if $pc != {passed:#x}
quit 3
end
hbreak *{svc:#x}
continue
if $pc != {svc:#x}
quit 4
end
dump binary memory proxy.bin {address:#x} {address + samples.LENGTH:#x}
quit
"""
    (home / "capture.gdb").write_text(program, encoding="ascii")
    proc = subprocess.Popen(["qemu-system-arm", "-M", "netduinoplus2", "-S", "-gdb", "tcp:" + endpoint,
                             "-no-reboot", "-nographic", "-serial", "none", "-monitor", "none",
                             "-icount", "shift=0,align=off,sleep=off", "-kernel", str(elf)],
                            cwd=home, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    try:
        client = subprocess.run(["arm-none-eabi-gdb", "-nh", "-nx", "-q", "-batch",
                                 "-iex", "set auto-load off", "-ex", "set tcp connect-timeout 4",
                                 "-ex", "target remote " + endpoint, "-x", "capture.gdb", str(elf)],
                                timeout=25, cwd=home, capture_output=True)
        assert not client.returncode, (client.stdout, client.stderr)
        raw = (home / "proxy.bin").read_bytes()
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=5)
    assert struct.unpack_from("<4sII", raw) in [(b"SSC1", 1, 2), (b"SSC1", 1, 3)], raw[:24]
    assert not any(raw[24:])
    rejects(lambda: samples.decode(raw, 16_000_000))
    print("PASS QEMU normal firmware completed, unsupported DWT yields no measurements", flush=True)


def main(home):
    project = ROOT / "examples/benchmark"
    out = project / ".ss/build"
    run("verify", project)
    plan = json.loads(subprocess.check_output([sys.executable, ROOT / "tests/hardware/runner.py",
                                               "cycles", project]))
    assert plan["dry_run"] and plan["halts_temporarily"]
    address, segments = samples.range_plan(out / "firmware.elf")
    assert samples.commands(address, segments) == plan["capture"]
    assert json.loads((out / "image.json").read_bytes())["cycle_trace"]["address"] == address
    assert json.loads((project / ".ss/simulation/image.json").read_bytes())["cycle_trace"] is None
    binary_format(home, segments)
    emulate_reader(plan["capture"])
    proxy(home, out, address)
    control = home / "benchmark"
    run("new", control, "benchmark")
    config = control / "system.toml"
    original = config.read_text()
    for invalid in [original.replace("Standard", "Protected"),
                    original.replace("mpu = true", "mpu = false"),
                    original.replace("[kernel]", "[kernel]\ntickless = true")]:
        config.write_text(invalid)
        run("validate", control, error="SS332")
    config.write_text(original.replace("cycle_trace = true", "cycle_trace = false"))
    no_trace = run("build", control)
    run("verify", control)
    assert "ss_arch_cycle_samples" not in symbols(control / ".ss/build/firmware.elf")
    info = json.loads((out / "image.json").read_bytes())
    delta_flash = info["flash"]["programmed_bytes"] - no_trace["flash_programmed"]
    delta_ram = info["ram"]["loaded_or_reserved"] - no_trace["ram_reserved"]
    assert delta_flash > 0 and delta_ram >= samples.LENGTH
    print(f"PASS trace gates and removal, benchmark delta {delta_flash} B flash, {delta_ram} B RAM")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ss counter check ") as name:
        main(Path(name))
