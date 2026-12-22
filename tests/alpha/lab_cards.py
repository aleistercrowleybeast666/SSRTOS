"""Recreate read-only Standard / Protected media images; no automatic discovery.

A digested block is not a known reference. Treat a match between the two
builds as cross-mode consistency, never as an independent card oracle.
"""
import argparse
from pathlib import Path
import shutil
import time
import alpha_support as c
import bench_sites as sites
import links
import media
import tf_owner
import link_check
from alpha_support import require


def make(dest, profile, mode, wide=False):
    require(profile in sites.UID_BASE and mode in ("Standard", "Protected"), "card profile")
    h7 = profile == "h743zi"
    controller = "SDMMC1" if h7 else "SDIO"
    if mode == "Standard":
        links.make(dest, "tf_read")
        if h7:
            path = dest / "hardware.toml"
            hw = path.read_text("ascii").replace("STM32F407VET6", "STM32H743ZIT6").replace("LQFP100", "LQFP144")
            links.write(path, hw.replace("16000000", "64000000").replace("ram_bytes = 131072",
                        "ram_bytes = 524288").replace("SDIO", controller))
            for file in ("system.toml", "link_role.h"):
                links.write(dest / file, (dest / file).read_text("ascii").replace("SDIO", controller))
    elif h7:
        media.make(dest, "h743_tf")
        shutil.copyfile(c.HERE / "links/owner.c", dest / "control.c")
        card = dest / "card.c"
        src = card.read_text("utf8")
        call = "    if (ss_driver_media_try("
        require(src.count(call) == 1 and "SS_MEDIA_CANCEL" in src, "cancellation fixture changed")
        links.write(card, src.replace(call, """    if (ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_READ, 1u, NULL) != SS_DENIED ||
        ss_driver_media_try("""))
    else:
        tf_owner.make(dest)
    if wide:
        require(mode == "Protected", "wide is for the protected owner only")
        path = dest / "system.toml"
        text = path.read_text("ascii").replace("_ticks = 100", "_ticks = 500")
        text = text.replace("length_ticks = 60", "length_ticks = 460").replace("start_ticks = 80", "start_ticks = 480")
        text = text.replace("budget_ticks = 50", "budget_ticks = 446").replace("budget_ticks = 46", "budget_ticks = 430")
        links.write(path, text)
        card = dest / "card.c"
        text = card.read_text("ascii").replace("n < 512u", "n < 16384u").replace("start < 28u", "start < 385u")
        links.write(card, text)
    hw, cfg = c.config(dest)
    require(hw["mcu"] == c.prepare.BOARDS[profile][0] and hw["flash_bytes"] == 131072
            and hw["devices"] == [dict(name=controller, pins=["PC8", "PC12", "PD2"],
                                     settings={"init": 1, "read_blocks": 1})]
            and cfg["mode"] == mode and
            [p for app in cfg["apps"] for p in app.get("permissions", [])] ==
            [dict(device=controller, rights=["read"], first=0, last=0, exclusive=True)], "card grant")


def context(project, profile, mode, wide=False):
    fixture = c.describe(make, profile, mode, wide)
    return sites.context(project, fixture, profile, "s_link_report", 11, "control" if mode == "Protected" else "link")


def verify(record, mode, expected=None):
    sample = record["sample"]
    require(sample["copies"] == 2 and sample["readback"] and sample["vtor"] == "08000000"
            and sample["cfsr"] == sample["hfsr"] == "00000000" and record["program"]["mode"] == mode,
            "card readback mismatch")
    fields = sample["words"]
    if mode == "Standard":
        return link_check.verify("tf_read", fields, expected)
    require(mode == "Protected", "incorrect mode")
    tf_owner.verify(fields, fields[6] if expected is None else expected)
    return "UNKNOWN" if expected is None else "PASS"


def capture(ctx, dest, mode):
    marker = dest / ctx["instance"]
    marker.mkdir(exist_ok=False, parents=True)
    program = sites.program(ctx)
    print("verified", ctx["instance"], mode, flush=True)
    c.write_new(marker / "program.json", program)
    # Complete snapshots only. Never keep a memory image of sector data.
    time.sleep(25 if mode == "Standard" else 125)
    sample = sites.collect(ctx, program)
    record = dict(program=program, sample=sample)
    c.write_new(marker / "observed.json", record)
    w = sample["words"]
    print(ctx["instance"], mode, "error/rounds/count", w[2:5], "ticks", w[9]-w[8], flush=True)
    print("unpaired", verify(record, mode), flush=True)


if __name__ == "__main__":
    arg = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    arg.add_argument("profile", choices=sites.UID_BASE)
    arg.add_argument("mode", choices=("Standard", "Protected"))
    arg.add_argument("folder", type=Path)
    action = arg.add_mutually_exclusive_group()
    action.add_argument("--build", action="store_true")
    action.add_argument("--execute", action="store_true")
    arg.add_argument("--wide", action="store_true")
    arg.add_argument("--targets", type=Path)
    arg.add_argument("--label")
    arg.add_argument("--output", type=Path)
    args = arg.parse_args()
    folder = args.folder.resolve()
    if args.build:
        make(folder, args.profile, args.mode, args.wide)
        links.ss("build", folder)
    ctx = context(folder, args.profile, args.mode, args.wide)
    print("preflight", args.mode, args.profile, ctx["code"][:12], flush=True)
    if args.execute:
        require(args.targets and args.output and args.label, "need private bindings, label and output")
        item = sites.validate(c.read(args.targets))[args.label]
        capture(sites.bind(ctx, args.label, item), args.output, args.mode)
