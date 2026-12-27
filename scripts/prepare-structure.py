"""Generate two isolated SSStudio examples. No board, programmer or network operations."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "docs" / "samples" / "structure"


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

    # Add a non-privileged package using only the authority the host already has.
    guard = new("CounterGuard", "protected_device")
    package = guard/"drivers/counter"
    package.mkdir()
    for name in ("counter.c", "counter.h", "driver.toml"):
        shutil.copyfile(SAMPLES/"counter"/name, package/name)
    request = ["driver", "add", guard, "drivers/counter/driver.toml", "--app"]
    run(*request, "supervisor", rejection="SS339")
    plan = run(*request, "heartbeat")
    require(not plan["added_permissions"] and plan["added_sources"] == ["drivers/counter/counter.c"], plan)
    run(*request, "heartbeat", "--apply", "--expect", plan["plan"])
    source = guard/"apps/heartbeat/heartbeat.c"
    original = source.read_text("utf8")
    call = "ss_driver_timer_read(SS_DEVICE_TIM2, &counter) != SS_OK"
    require(original.count(call) == 1, "Unexpected heartbeat source")
    adapted = '#include "counter.h"\n' + original.replace(call, "Counter_TryRead(SS_DEVICE_TIM2, &counter) != COUNTER_READ_OK")
    source.write_text(adapted, encoding="utf8", newline="\n")
    entry, = run("editor", guard)["driver_requirements"]
    require(entry["app"] == "heartbeat" and entry["covering_grants"] == [0]
            and entry["permission"]["rights"] == ["read"], entry)
    print("PASS CounterGuard · SS339 on wrong owner, authorized TIM2 read with zero new grants", flush=True)

    for folder in [chain, guard]:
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
