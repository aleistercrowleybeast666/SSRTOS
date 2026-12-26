"""4 KiB SRAM minimal starter. ARM link + ELF for all references, CPU-only QEMU samples."""
import argparse
import json
import re
import socket
import struct
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from tier_b_lab import DB, ROOT, Path, evidence, inventory, run_ss, save, sha

PROXIES = {"STM32F030F4Px": "microbit", "STM32F100C4Tx": "stm32vldiscovery",
           "STM32L100C6Ux": "stm32vldiscovery"}


def cpu_check(build, model):
    # QEMU microbit fetches vectors at zero and lacks the STM32 alias. Relink
    # the exact same object files, changing only the origin of FLASH. On the
    # STM32VLDISCOVERY model execute the unmodified Cortex-M3 ELF.
    binary = "firmware.elf"
    if model == "microbit":
        ld = (build/"link.ld").read_text("utf8")
        assert ld.count("ORIGIN = 0x8000000,") == 1
        (build/"proxy.ld").write_text(ld.replace("ORIGIN = 0x8000000,", "ORIGIN = 0,"), encoding="utf8")
        commands = json.loads((build/"commands.json").read_bytes())
        [link] = [row for row in commands if "-nostdlib" in row]
        assert link[0] == "arm-none-eabi-gcc"
        binary = "proxy.elf"
        subprocess.run([s.replace("firmware.map", "proxy.map").replace("firmware.elf", binary)
                          .replace("-Tlink.ld", "-Tproxy.ld") for s in link], cwd=build, check=True)
    with socket.socket() as local:
        local.bind(("127.0.0.1", 0))
        endpoint = "127.0.0.1:" + str(local.getsockname()[1])
    args = ["qemu-system-arm", "-M", model, "-display", "none", "-monitor", "none", "-nic", "none",
            "-serial", "none", "-no-reboot", "-S", "-gdb", "tcp:"+endpoint, "-icount",
            "shift=5,align=off,sleep=off", "-kernel", binary]
    # The reference thread increments heartbeat, sleeps for 500 ticks and repeats.
    # Hit the fifth call, so four actual reschedules must have completed.
    commands = ["set pagination off", "set confirm off", "set tcp auto-retry on", "set tcp connect-timeout 5",
                "target remote "+endpoint, "break *ss_kernel_time_sleep", "ignore 1 4", "continue",
                'printf "observed=%u\\n", *(unsigned int*)&heartbeat',
                "dump binary memory pattern.bin 0x20000a00 0x20001000", "detach"]
    with subprocess.Popen(args, cwd=build, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) as qemu:
        try:
            debug = subprocess.run(["arm-none-eabi-gdb", "-nx", "-q", "-batch", binary,
                                    *[arg for cmd in commands for arg in ("-ex", cmd)]],
                                   cwd=build, capture_output=True, timeout=32)
        finally:
            qemu.terminate()
            err = qemu.communicate(timeout=6)[1]
    assert debug.returncode == 0 and re.search(rb"\bobserved=5\b", debug.stdout), (debug, err)
    memory = (build/"pattern.bin").read_bytes()
    words = struct.unpack("<384I", memory)
    clean = next(i for i, w in enumerate(words) if w != 0xa55a3cc3)*4
    assert 256 <= clean < 1536, clean
    return dict(model=model, proxy_elf=sha(build/binary), relocated=model=="microbit",
                sleep_calls=5, untouched_prefix=clean, changed_suffix=1536-clean)


def check(folder, part):
    path = folder/part
    run_ss(["new", path, "minimal", "--mcu", part, "--db", DB, "--shared-sdk"])
    row = evidence(path, run_ss(["build", path]), run_ss(["verify", path]))
    build = path/".ss/build"
    mem = json.loads((build/"image.json").read_bytes())["ram"]
    assert mem["compact_stack_active"] and mem["msp"] == 1536 and row["ram"] <= 4096
    if part in PROXIES:
        row["cpu_only"] = cpu_check(build, PROXIES[part])
        assert row["cpu_only"]["relocated"] == (row["cpu_only"]["proxy_elf"] != row["elf"])
        file = path/"system.toml"
        system = file.read_text("utf8")
        assert "compact_stack = true" in system
        file.write_text(system.replace("compact_stack = true", "compact_stack = false"), encoding="utf8")
        failure = run_ss(["build", path], False)
        assert "SS503" in str(failure) and "overflow" in str(failure), failure
        row["normal_stack_overflow"] = "SS503"
    print("PASS", part, row.get("cpu_only", {}).get("untouched_prefix", "-"), flush=True)
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", action="store_true")
    parser.add_argument("--out", type=Path)
    options = parser.parse_args()
    items = sorted(k for k, r in inventory.products(DB).items() if r["Ram"] == "4")
    assert len(items) == 31 and set(PROXIES) <= set(items)
    if options.samples:
        items = list(PROXIES)
    with tempfile.TemporaryDirectory(dir=ROOT/"target") as folder, ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda ref: check(Path(folder), ref), items))
    save(options.out, __file__, dict(results=results, proxies="QEMU CPU only, measured pattern, no stack bound"))
