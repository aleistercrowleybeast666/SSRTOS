"""Opt-in, pin-free device checks on the covered F407VE and H743ZI benches.

The default operation checks the project and CLI dry plan only. A real write
requires --execute, a private site map and an unused capture directory. An
observation may be repeated from its program receipt without writing again.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time

import alpha_support as c
from alpha_support import require
import bench_sites as sites
import night
import port_inputs
import accept
import guard
import runner

LAB = c.ROOT / "tests/engineering"
sys.path.insert(0, str(LAB))
sys.path.insert(0, str(c.ROOT / "scripts"))
import stm32_device_images as images
import reference_device_images as batch

PROFILES = {"F4-A": "f407ve", "H7": "h743zi"}
INDEX = LAB / "reference-device-images.json"


def fixture(board, case, dest):
    path = c.prepare.prepare(board, case, dest)
    key = images.key_of(board, case)
    images.revise(path/"system.toml", key)
    hw, system = c.config(path)
    runner.validate_guard_plan(hw, system)
    require(hw["mcu"] == images.HARDWARE[board] and hw["board"] == "SWD-HSI"
            and hw["flash_bytes"] == 131072 and not hw.get("pins") and not hw.get("bindings")
            and not hw.get("vendor") and not any(d.get("pins") for d in hw["devices"])
            and not hw.get("clock") and not hw.get("icache") and not hw.get("dcache")
            and system["mode"] == "Protected" and system["name"] == "bench_" + case,
            "unexpected device fixture")
    return hw, system, c.files(path)


def contract(board, case):
    record = c.read(INDEX)
    part = images.HARDWARE[board]
    key = images.key_of(board, case)
    elf, binary, config, group = record["images"][part][case]
    item = record["groups"][key]
    require(record["inputs"] == images.pins() and record["physical"] == "NOT RUN"
            and item["part"] == part and item["configuration"] == config
            and group == images.identity(item) and item["checks"] > 0
            and item["adjusted"] == (key in images.RESIZED), "unmatched device image")
    return elf, binary, config, item


def setup(site, case, root, targets):
    board = PROFILES[site]
    port_inputs.check_host()
    port_inputs.inputs()
    with tempfile.TemporaryDirectory() as temp:
        hw, system, expected = fixture(board, case, Path(temp).resolve())
    key = images.key_of(board, case)
    base = root.resolve(strict=True)
    project = (base/"revised" if key in images.RESIZED else base)/key
    out = project/".ss/build"
    require(out.resolve(strict=True) == out and c.files(project) == expected, "project differs from fixture")
    elf, binary, config, item = contract(board, case)
    image, evidence = (c.read(out/name) for name in ("image.json", "evidence.json"))
    raw = (out/"firmware.elf").read_bytes()
    require(not evidence["simulation"] and evidence["inputs"]["project"] == expected
            and c.identity(evidence["inputs"]["sdk"]) == port_inputs.SDK
            and c.digest(out/"firmware.elf") == image["elf_sha256"] == elf
            and c.digest(out/"firmware.bin") == image["bin_sha256"] == binary
            and image["configuration_sha256"] == config
            and image["flash"]["programmed_bytes"] == item["flash"]
            and all(c.digest(out/name) == evidence["files"][name] for name in batch.KEEP
                    if name != "evidence.json"), "stale device artifacts")
    model = hw["mcu"]
    runner.validate_guard_image(image, system, model)
    mapped = night.select_instances(c.read(targets), [site])[site]
    ctx = sites.bind(dict(board=board, model=model, project=project, sdk=c.ROOT, ports=True,
                          test=system["name"], code=elf, config=config, confirm=model+"@SWD-HSI",
                          ranges=c.swd.flash_ranges(raw, model, 131072)), site, mapped)
    sites.narrow(night.command(ctx), ctx)
    return ctx, image


def replay(site, case, row):
    board = PROFILES[site]
    with tempfile.TemporaryDirectory() as temp:
        hw, system, expected = fixture(board, case, Path(temp).resolve())
    c.physical.check(row, hw, system)
    p, o = row["program"], row["observation"]
    elf, binary, config, item = contract(board, case)
    require(p["config"] == config and p["elf"] == elf and p["lean_theorems"] == item["checks"]
            and row["bin"] == binary and row["source"]["sdk"] == port_inputs.SDK
            and row["source"]["project"] == expected and row["image"]["flash"] == item["flash"]
            and not row["image"]["cache"]["data_requested"] and not row["image"]["cache"]["instruction_requested"]
            and o["halted_before_sampling"] and o["halted_for_snapshots"] and o["hsi_field"] is True
            and o["flash_kib_observed"] == p["flash_kib_observed"] and o["interval_s"] == 3
            and int(o["ccr"], 16) & 0x30000 == 0, "unmatched board observation")
    accept.validate_observation(case, board, o, elf)
    guard.replay(p, o, system)
    return o["delta"]


def capture(args, ctx, image):
    site, case = args.site, args.case
    dest = args.out.resolve()
    dest.mkdir(exist_ok=False, parents=True)
    phase = "preflight"
    try:
        cli = Path(os.environ["SSRTOS_CLI"]).resolve(strict=True)
        verified = batch.execute(cli, "verify", ctx["project"])
        require(verified["elf_sha256"] == ctx["code"], "verified different ELF")
        sites.check_live(ctx)
        if args.installed:
            phase = "installed"
            prior = c.read(args.installed)
            require(prior["site"] == site and prior["case"] == case, "other station")
            program = prior["program"]
            require(program["elf"] == ctx["code"] and program["config"] == ctx["config"]
                    and program["model"] == ctx["model"] and program["verified"] is True,
                    "different application")
        else:
            phase = "program"
            program = sites.program(ctx)
        c.write_new(dest/"program.json", dict(site=site, case=case, program=program))
        print(site, case, phase, "verified", ctx["code"][:12], flush=True)
        phase = "acquire"
        time.sleep(3)
        with tempfile.TemporaryDirectory() as temp:
            observed = guard.observe(ctx["probe"], ctx["model"], ctx["project"]/".ss/build",
                                     Path(temp), image, ctx["ranges"], ctx["test"], 3, True)
        phase = "check"
        result = c.observation(program, **observed)
        c.write_new(dest/"observation.json", result)
        row = c.receipt(program, ctx["project"], result)
        c.write_new(dest/"raw.json", row)
        delta = replay(site, case, row)
        c.write_new(dest/"checked.json", dict(site=site, case=case, raw=c.digest(dest/"raw.json"),
                                              programmed=not bool(args.installed), status="PASS", delta=delta))
        print("PASS", site, case, delta, flush=True)
    except Exception as exc:
        reason = type(exc).__name__
        if isinstance(exc, RuntimeError) and str(exc) in (
                "check interrupted program before retry", "identity, probe or programming check failed",
                "live identification unavailable"):
            reason = str(exc)
        c.write_new(dest/"incomplete.json", dict(site=site, case=case, phase=phase, reason=reason, utc=c.now()))
        print("UNKNOWN", site, case, phase, reason, flush=True)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--targets", type=Path, required=True)
    parser.add_argument("--site", choices=PROFILES, required=True)
    parser.add_argument("--case", choices=images.CASES, required=True)
    parser.add_argument("--out", type=Path)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--execute", action="store_true")
    action.add_argument("--installed", type=Path, help="observe a prior program.json, never write")
    args = parser.parse_args()
    require(__debug__ and bool(args.out) == bool(args.execute or args.installed), "explicit operation required")
    ctx, image = setup(args.site, args.case, args.root, args.targets)
    if args.out:
        capture(args, ctx, image)
    else:
        print("PASS dry plan", args.site, args.case, ctx["code"][:12])


if __name__ == "__main__":
    main()
