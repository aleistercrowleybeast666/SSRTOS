"""Check the three MPU bench layouts without connecting to a probe.

Default checks CLI policy and project plans. --smoke builds two boards.
--matrix repeats all builds, simulations and replays. --inspect reads
previous results in target/boards, without claiming a fresh replay.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import tomllib

from bench import ROOT, guard, prepare, rejects
from editor import run

TARGETS = {
    "f407ve": ("STM32F407VET6", "cortex-m4", "fpv4-sp-d16", 0x20000000, 128),
    "g474rc": ("STM32G474RCT6", "cortex-m4", "fpv4-sp-d16", 0x20000000, 96),
    "h743zi": ("STM32H743ZIT6", "cortex-m7", "fpv5-d16", 0x24000000, 512),
}
PIN = tomllib.loads((ROOT / "tools/profiles/protected-v1.toml").read_text(encoding="utf-8"))
MARK = "PROTECTED"


def plans(root):
    for board, (model, cpu, fpu, base, ram) in TARGETS.items():
        for case in prepare.GUARD:
            path = prepare.prepare(board, case, root)
            desc = run("port", "check", path)
            profile = desc["profile"]
            assert desc["configuration_valid"] and profile["protected"] and profile["mpu"]
            assert (profile["mcu"], profile["cpu"], profile["fpu"]) == (model, cpu, fpu)
            assert (profile["ram"], profile["ram_bytes"]) == (base, ram * 1024)
            assert desc["hardware_status"] == "UNKNOWN"
            run("verify", path, error="SS452")
            for action in ("flash", "observe"):
                plan = run(action, path, "--adapter", "cmsis-dap")
                assert plan["dry_run"] and plan["board"] == model + "@SWD-HSI"
            run("flash", path, "--execute", error="SS712")
            run("flash", path, "--adapter", "stlink", error="SS730")
            if case in prepare.TRACE or case == "quota" or (case == "device" and board != "f407ve"):
                run("test", path, error="SS512")
        if board == "g474rc":
            # Same core and RAM, different flash density. No live fixture for RE.
            hw = path / "hardware.toml"
            hw.write_text(hw.read_text().replace("STM32G474RCT6", "STM32G474RET6"))
            assert run("port", "check", path)["profile"]["protected"]
            run("flash", path, "--adapter", "cmsis-dap", error="SS730")
    print(f"PASS {len(TARGETS) * len(prepare.GUARD)} Protected plans, missing evidence and board identity guards and two CPU proxy limits", flush=True)


def audit(path, board, case, sim):
    model, cpu, fpu, base, ram = TARGETS[board]
    out = path / ".ss" / ("simulation" if sim else "build")
    report = json.loads((out / "report.json").read_bytes())
    img, proof, profile = report["image"], report["lean"], report["toolchain"]
    assert report["mcu"] == model and report["project"] == "bench_" + case
    assert report["status"] == MARK and MARK.encode() in (out / "firmware.bin").read_bytes()
    assert report["verification"]["status"] == "PASS" and report["mode"] == "Protected"
    assert img["simulation"] == report["simulation"] == sim
    assert img["cpu"] == profile["cpu"] == cpu and profile["policy"] == "protected-v1"
    gcc = ["-mthumb", f"-mcpu={cpu}", f"-mfpu={fpu}", "-mfloat-abi=hard"]
    assert profile["gcc_abi"] == gcc
    assert profile["runtime_libraries"]["libgcc"]["sha256"] == PIN["libgcc"][cpu]
    assert PIN["libgcc"]["cortex-m4"] != PIN["libgcc"]["cortex-m7"]
    cmd = json.loads((out / "commands.json").read_bytes())
    assert {"arm-none-eabi-gcc", "rustc", "lean"}.issubset({row[0] for row in cmd})
    for tool, *args in cmd:
        if tool == "arm-none-eabi-gcc":
            assert [s for s in args if s.startswith("-m")] == gcc
            assert "-O0" in args and "-fno-lto" in args
        if tool == "rustc":
            want = ["-Ctarget-cpu=cortex-m7"] if cpu == "cortex-m7" else []
            assert [s for s in args if s.startswith("-Ctarget-cpu")] == want
            assert "-Copt-level=0" in args and "-Clto=off" in args
    if sim:
        # Five timing events are supervisor records, not CPU exceptions.
        exceptions = {"memory": 4, "device": 1, "recovery": 3, "timing": 0, "access": 1, "lifecycle": 1, "records": 1, "lock_recovery": 1}[case]
        assert report["simulation_log"].strip().endswith(f"RESULT 0 FAULTS {exceptions}")
        rejects(lambda: guard.validate_layout(img, report["project"], model))
        if board == "h743zi":
            assert img["flash"]["base"] == 0 and not img["cache"]["compiled"]
            base = 0x20000000
    else:
        guard.validate_layout(img, report["project"], model)
        for key, value in (("cpu", "cortex-m3"), ("simulation", True), ("mode", "Standard")):
            rejects(lambda: guard.validate_layout(img | {key: value}, report["project"], model))
        for kind in ("flash", "ram"):
            for key in ("base", "capacity"):
                bad = deepcopy(img)
                bad[kind][key] += 4096
                rejects(lambda: guard.validate_layout(bad, report["project"], model))
        if case == "memory":
            for index in (0, 3):
                bad = deepcopy(img)
                part = bad["applications"][index]["partition"]
                part["ram"] += 32
                part["stacks"][0] += 32
                rejects(lambda: guard.validate_layout(bad, report["project"], model))
    assert img["ram"]["base"] == base and img["ram"]["capacity"] == ram * 1024
    assert img["flash"]["capacity"] == 131072
    assert proof["binary_semantics_status"] == "UNKNOWN" and proof["user_stack_usage_status"] == "UNKNOWN"
    assert proof["theorems"] > 100
    queue = proof["ready_queue"]
    assert queue["thread_slots"] == queue["priority_visits_at_most"] == queue["thread_tests_at_most"] == len(proof["mpu_stacks"])
    assert queue["theorem"] in proof["transitive_axioms"] and not queue["cycles_measured"]
    apps = img["applications"]
    assert len(proof["mpu_stacks"]) == sum(len(a["partition"]["stacks"]) for a in apps)
    for row in proof["mpu_stacks"]:
        p = apps[row["app"]]["partition"]
        assert p["stacks"][row["thread"]] == row["low"]
        assert base <= p["ram"] <= row["low"] < row["high"] <= p["ram"] + p["ram_bytes"] <= base + ram * 1024
        assert row["guard_bytes"] == 32 and row["max_context_bytes"] == 208
        assert row["max_user_bytes"] == row["high"] - row["low"] - 240
    print("PASS", board, case, out.name, proof["theorems"], "theorems,",
          img["flash"]["programmed_bytes"], "Flash,", img["ram"]["loaded_or_reserved"], "RAM", flush=True)


def main():
    options = argparse.ArgumentParser(description=__doc__)
    mode = options.add_mutually_exclusive_group()
    mode.add_argument("--inspect", action="store_true")
    mode.add_argument("--smoke", action="store_true")
    mode.add_argument("--matrix", action="store_true")
    args = options.parse_args()
    if not args.inspect:
        with tempfile.TemporaryDirectory(prefix="ss-guards-") as tmp:
            plans(Path(tmp))
    if not any(vars(args).values()):
        return
    for board in TARGETS:
        for case in prepare.GUARD:
            if args.smoke and (case != "device" or board == "f407ve"):
                continue
            parent = ROOT / "target/boards"
            path = parent / f"{board}-{case}"
            if not args.inspect:
                path = prepare.prepare(board, case, parent)
            for sim in (False, True):
                if sim and (case in prepare.TRACE or case in ("stepped", "adc_window", "quota", "dma_recovery")
                            or (case == "device" and board != "f407ve")):
                    continue
                if not args.inspect:
                    run("test" if sim else "build", path)
                    flags = ["--simulation"] if sim else []
                    check = run("verify", path, *flags)
                    assert check["status"] == MARK and check["verification"]["status"] == "PASS"
                audit(path, board, case, sim)


if __name__ == "__main__":
    main()
