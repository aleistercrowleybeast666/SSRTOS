"""Generate three isolated SSStudio examples. No board, programmer or network operations."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "community" / "structure"


def require(value, reason):
    if not value:
        raise RuntimeError(reason)


def create(cli, sdk, out, shared, verify):
    def run(*args, rejection=None):
        result = subprocess.run([cli, *args, "--json"], cwd=sdk, capture_output=True, timeout=360,
                                env={**os.environ, "SSRTOS_SDK": str(sdk)})
        reply = json.loads(result.stdout)
        if rejection:
            require(result.returncode and not reply["ok"] and reply["code"] == rejection, reply)
            return
        require(result.returncode == 0 and reply["ok"], reply)
        return reply["data"]

    def new(name, template, *options):
        folder = out / name
        args = ["new", folder, template, "--app-folders", "--shared-sdk" if shared else "--embed-sdk", *options]
        plan = run(*args, "--preview")
        run(*args, "--review", plan["review"])
        require((folder/"system.toml").read_text("utf8") == plan["system_toml"], "Starter changed")
        return folder

    # Create a fresh client of a typed port with no other application code changes.
    out.mkdir(exist_ok=False, parents=True)
    chain = new("DataChain", "components", "--mcu", "STM32F407VET6")
    old = {p: p.read_bytes() for p in (chain/"apps").rglob("*") if p.is_file()}
    with (chain/"system.toml").open("a", encoding="utf8", newline="\n") as stream:
        stream.write("\n" + (SAMPLES/"logger.toml").read_text("utf8"))
    plan = run("scaffold", chain)
    require([v["file"] for v in plan["preview"]] == ["apps/logger/main.c"], plan)
    target = chain/"apps/logger/main.c"
    target.parent.mkdir()
    with target.open("xb") as stream:
        stream.write((SAMPLES/"logger.c").read_bytes())
    require(not run("scaffold", chain)["preview"], "Logger not declared")
    require(all(p.read_bytes() == data for p, data in old.items()), "Existing app modified")
    model = run("editor", chain)["model"]["system"]
    require(len(model["apps"]) == 3 and len(model["connections"]) == 2, "Wrong map")
    print("PASS DataChain · two original apps unchanged, queue to logger", flush=True)

    def register(folder, owner, denied):
        # Keep the host grants explicit. A package cannot grant itself access.
        package = folder/"drivers/counter"
        package.mkdir()
        for name in ("counter.c", "counter.h", "driver.toml"):
            shutil.copyfile(SAMPLES/"counter"/name, package/name)
        request = ["driver", "add", folder, "drivers/counter/driver.toml", "--app"]
        before = (folder/"system.toml").read_bytes()
        run(*request, denied, rejection="SS339")
        plan = run(*request, owner)
        require((folder/"system.toml").read_bytes() == before, "Preview edited the host")
        require(not plan["added_permissions"] and plan["added_sources"] == ["drivers/counter/counter.c"], plan)
        run(*request, owner, "--apply", "--expect", plan["plan"])
        state = run("editor", folder)
        entry, = state["driver_requirements"]
        expected = dict(device="TIM2", exclusive=False, first=0, last=0, rights=["read"])
        require(entry == dict(app=owner, covering_grants=[0], interface="timer_read",
                              package="counter", permission=expected), entry)
        grants = [(a["name"], p) for a in state["model"]["system"]["apps"] for p in a["permissions"]]
        require(grants == [(owner, expected)], grants)
        print(f"PASS {folder.name} · SS339 on wrong owner, authorized TIM2 read with zero new grants", flush=True)

    # Separate timer owner and device-free client. Only edit a fresh template.
    pair = new("PortPair", "protected_app", "--mcu", "STM32F407VET6")
    hardware = pair/"hardware.toml"
    raw = hardware.read_text("utf8")
    require(raw.count("devices = []") == 1, "Expected the unmodified starter without devices")
    timer = '[[devices]]\nname = "TIM2"\nirq = 28\nsettings = { init = 1, period_us = 1000 }\n'
    hardware.write_text(raw.replace("devices = []", "").rstrip() + "\n\n" + timer, "utf8", newline="\n")
    client = pair/"apps/client/client.c"
    require(client.read_bytes() == (sdk/"examples/protected_app/client.c").read_bytes(), "Client template changed")
    shutil.copyfile(SAMPLES/"pair.toml", pair/"system.toml")
    shutil.copyfile(SAMPLES/"client.c", client)
    (pair/"apps/meter").mkdir()
    shutil.copyfile(SAMPLES/"meter.c", pair/"apps/meter/meter.c")
    register(pair, "meter", "client")

    # Add a non-privileged package to the original MPU fault example.
    guard = new("CounterGuard", "protected_device")
    register(guard, "heartbeat", "supervisor")
    source = guard/"apps/heartbeat/heartbeat.c"
    original = source.read_text("utf8")
    call = "ss_driver_timer_read(SS_DEVICE_TIM2, &counter) != SS_OK"
    require(original.count(call) == 1, "Unexpected heartbeat source")
    adapted = '#include "counter.h"\n' + original.replace(call, "Counter_TryRead(SS_DEVICE_TIM2, &counter) != COUNTER_READ_OK")
    source.write_text(adapted, encoding="utf8", newline="\n")
    for folder in [chain, pair, guard]:
        run("validate", folder)
        if not verify:
            continue
        for command, options in [("build", []), ("test", ["--simulation"])]:
            run(command, folder)
            check = run("verify", folder, *options)
            require(check["verification"]["status"] == "PASS" and check["image"] == "IMAGE_CONSISTENT"
                    and check["simulation"] == bool(options), check)
            if options:
                expected = "RESULT 0 FAULTS " + ("1" if folder == guard else "0")
                log = (folder/".ss/simulation/simulation.log").read_text("utf8")
                require(log.splitlines()[-1].strip() == expected, "Unexpected simulation result")
            print("PASS", folder.name, command, check["elf_sha256"], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="A new directory. Existing directories are refused.")
    parser.add_argument("--sdk", type=Path, default=ROOT)
    parser.add_argument("--shared", action="store_true", help="Use a shared SDK for local tests")
    parser.add_argument("--verify", action="store_true", help="Build, verify, simulate and verify again")
    args = parser.parse_args()
    sdk = args.sdk.resolve(strict=True)
    name = "ss.exe" if os.name == "nt" else "ss"
    cli = next((sdk/p/name for p in ("dist", "target/debug", "target/release") if (sdk/p/name).is_file()), None)
    require(cli is not None, "Build ss-cli or specify a complete --sdk")
    create(cli, sdk, args.output.resolve(), args.shared, args.verify)


if __name__ == "__main__":
    main()
