"""F4-B only. Isolate the display handshake in the relay project."""
import argparse
from pathlib import Path
import shutil
import time

import alpha_support as c
from alpha_support import require
import after_night
import bench_sites as sites
import links
import relay


def make(dest):
    relay.make(dest, "F4-B")
    shutil.copyfile(relay.SOURCE / "display_probe.c", dest / "bridge.c")


def context(root):
    return sites.context(root, c.describe(make), "f407ve", "s_display", 51, "bridge")


def build(root):
    make(root)
    links.ss("validate", root)
    links.ss("build", root)
    ctx = context(root)
    print("validated", ctx["code"], flush=True)


def inspect(root):
    ctx = context(root)
    row, extra, _, sdk = c.board_delta.inspect(root)
    require(sdk == c.lineage.current() and row["elf"] == ctx["code"], "probe build drift")
    return ctx, dict(row=row, binary=extra["bin"], hex=extra["hex"], lean=extra["theorems"],
                     ranges=[[hex(a), len(b)] for a, b in ctx["ranges"]])


def run(project, targets, dest, approved):
    ctx, build_info = inspect(project)
    require(approved == ctx["code"], "different diagnostic image")
    ctx = sites.bind(ctx, "F4-B", sites.validate(c.read(targets))["F4-B"])
    sites.check_live(ctx)
    dest.mkdir(exist_ok=False)
    c.write_new(dest / "build.json", build_info)
    flash = sites.program(ctx)
    c.write_new(dest / "program.json", flash)
    print("verified F4-B", flash["elf"][:16], flush=True)
    time.sleep(1.7)
    sample = sites.collect(ctx, flash)
    c.write_new(dest / "sample.json", sample)
    print(decode(sample["words"]))


def decode(words):
    require(len(words) == 51 and words[:3] == [0x44535031, 6, 0x44535045], "unfinished display diagnostics")
    rows = []
    for i, length in enumerate([13, 13, 9, 5, 3, 2]):
        count, at, elapsed, polls, gen, *codes = words[3+8*i:11+8*i]
        require(count == length and at // 40 == i and elapsed < 24 and polls <= 96, "display sequence or timing")
        rows.append([count, at, elapsed, polls, gen, *(v if v < 2**31 else v-2**32 for v in codes)])
    return rows


def check(record):
    image = record["build"]
    r = image["row"]
    expected, hw, cfg = c.describe(make)
    require(r["project"] == expected and r["mode"] == cfg["mode"] == "Protected"
            and r["source"]["inputs"] == c.identity(dict(project=expected, sdk=c.lineage.current()))
            and r["elf"] == "cf6afe11b750dfe8166f542113862a5e1d68602007c85f4a3fe2362e87953fab"
            and image["lean"] > 0 and all(c.replay.digest(image[k]) for k in ("binary", "hex")),
            "invalid display probe")
    plan = dict(model=hw["mcu"], board=hw["mcu"]+"@"+hw["board"], elf=r["elf"], mode=r["mode"],
                config=r["config"], lean_theorems=image["lean"], segments=image["ranges"])
    words = after_night.receipt("F4-B", record, plan)
    return decode(words)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--build", type=Path)
    action.add_argument("--program-and-run", type=Path)
    action.add_argument("--collect", type=Path)
    parser.add_argument("--reviewed-elf")
    parser.add_argument("--targets", type=Path)
    parser.add_argument("--output", type=Path)
    opt = parser.parse_args()
    if opt.program_and_run:
        require(opt.targets and opt.reviewed_elf and opt.output, "explicit bindings required")
        run(opt.program_and_run.resolve(), opt.targets, opt.output, opt.reviewed_elf)
    elif opt.build:
        build(opt.build.resolve())
    else:
        if opt.collect:
            require(opt.output, "use a new output")
            record = {key:c.read(opt.collect/(key+".json")) for key in ("build", "program", "sample")}
            print(check(record))
            c.write_new(opt.output, record)
        else:
            print(check(c.read(c.RECORDS / "relay-display.json")))
