"""Verify a relocated Standard HSI starter. Dry plan unless explicitly programming A or H7."""
import argparse
import os
from pathlib import Path
import time

import alpha_support as c
from alpha_support import require
import bench_sites as sites
import delta31
import desktop
import installed
import night
import retest
from trial31 import SITES


def plan(archive, work, label):
    kit = c.read(desktop.CURRENT)
    desktop.check(kit, fresh=True)
    sdk = work / "SDK"
    info = desktop.release.check_installed(sdk)
    require(info == desktop.release.verify(archive) and c.digest(archive) == kit["preflight"]
            and info["git"] == kit["git"] and all(info["files"][n] == v for n, v in kit["assets"].items()),
            "different installed preflight")
    board = SITES[label]
    key = board + "-core-hsi"
    project = work / board
    hw, cfg = c.config(project)
    reference, changes = delta31.load()
    row, extra = reference["runs"][key], reference["extra"][key]
    out = project / ".ss/build"
    image, evidence = (c.read(out / f"{name}.json") for name in ("image", "evidence"))
    require(board in installed.PROFILES and key not in changes and row["mode"] == cfg["mode"] == "Standard"
            and hw["mcu"] == c.prepare.BOARDS[board][0] and hw["board"] == "SWD-HSI"
            and hw["flash_bytes"] == 131072 and not hw.get("pins") and not hw.get("devices")
            and extra["name"] == cfg["name"] == "bench_core" and row["project"] == c.files(project)
            and image["elf_sha256"] == row["elf"] == c.digest(out / "firmware.elf")
            and image["configuration_sha256"] == row["config"]
            and image["clock_tree"] == extra["rates"]
            and row["source"]["inputs"] == c.identity(evidence["inputs"])
            and evidence["toolchain"] == row["source"]["toolchain"]
            and evidence["kernel"] == row["source"]["kernel"]
            and all(c.digest(out / ("firmware."+ext)) == extra[ext] for ext in ("hex", "bin")),
            "not the exact reviewed core fixture")
    segments = c.swd.flash_ranges((out / "firmware.elf").read_bytes(), hw["mcu"], hw["flash_bytes"])
    ctx = dict(project=project, board=board, model=hw["mcu"], confirm=hw["mcu"]+"@"+hw["board"],
               sdk=sdk, code=row["elf"], config=row["config"], ranges=segments)
    return (row, extra, image, segments), ctx


def trial(archive, work, label, directory=None, targets=None):
    args, base = plan(archive, work, label)
    board, folder = base["board"], base["project"]
    if targets:
        item = sites.validate(c.read(targets))[label]
    else:
        item = dict(profile=board, probe="plan-only", uid=[0, 0, 1])
    ctx = sites.bind(base, label, item)
    previous = os.environ.get("SSRTOS_CLI")
    os.environ["SSRTOS_CLI"] = str(base["sdk"] / "dist/ss.exe")
    try:
        # This branch never runs OpenOCD. The CLI emits a command for comparison only.
        sites.narrow(night.command(ctx), ctx)
        print("Reviewed portable CLI plan", label, base["code"][:16], flush=True)
        if not directory:
            return
        require(targets is not None, "private binding required")
        output = directory / board
        output.mkdir(parents=True, exist_ok=False)
        flash = sites.program(ctx)
        c.write_new(output / "flash.json", flash)
        time.sleep(2.2)
        sites.check_live(ctx)
        result = retest.read_case(board+"-core-hsi", folder, args, flash, ctx["probe"])
        c.write_new(output / "observation.json", result)
        sites.check_live(ctx)
        row = c.physical.collect(folder, output, sdk=base["sdk"])
        c.physical.clock(board, "core", "hsi", row)
        print("PASS", label, result["delta"])
    finally:
        if previous is None:
            del os.environ["SSRTOS_CLI"]
        else:
            os.environ["SSRTOS_CLI"] = previous


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("archive", type=Path)
    parser.add_argument("work", type=Path)
    parser.add_argument("site", choices=SITES)
    parser.add_argument("--targets", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--program-and-run", action="store_true")
    opt = parser.parse_args()
    require((opt.targets and opt.output and opt.program_and_run) or
            not (opt.targets or opt.output or opt.program_and_run), "explicit programming arguments required")
    trial(opt.archive.resolve(), opt.work.resolve(), opt.site, opt.output, opt.targets)
