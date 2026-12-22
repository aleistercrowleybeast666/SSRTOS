"""Offline plan by default. Recheck only changed, protected, internal test images on a bound A or H7."""
import argparse
from pathlib import Path
import re
import time

import alpha_support as c
from alpha_support import require
import alpha_delta
import bench_sites as sites
import delta31
import retest

SITES = {"F4-A": "f407ve", "H7": "h743zi"}
REPEAT = {"f407ve-adc_window": 3, "h743zi-cached_dma": 2}


def plan(root, site, requested):
    before, after = alpha_delta.load()[0], delta31.load()
    current, changed = after
    profile = SITES[site]
    available = {k for k in changed if k.startswith(profile+"-")}
    keys = list(sorted(available)) if requested is None else requested
    require(keys and len(set(keys)) == len(keys) and set(keys) <= available, "wrong site or unchanged case")
    result = {}
    for key in keys:
        project = root / key
        args = retest.context(key, before, current["sdk"], project)
        row, extra, _, segments = args
        require(row == current["runs"][key] and extra == current["extra"][key] and row["mode"] == "Protected",
                "unreviewed case")
        hw, sys = c.config(project)
        require(hw["board"] == "SWD-HSI" and "external" not in hw and not hw.get("vendor")
                and "dma" not in sys and hw["flash_bytes"] == 131072, "not an internal fixture")
        ctx = dict(board=profile, project=project, sdk=c.ROOT, model=hw["mcu"], code=row["elf"],
                   config=row["config"], ranges=segments, confirm=hw["mcu"]+"@"+hw["board"])
        result[key] = (args, ctx)
    return current, result


def validate_record(current, key, record):
    return retest.validate(key, current["runs"][key], current["extra"][key], record,
                           current["sdk"], current["tools"])


def sample(folder, key, args, ctx, flash, current):
    samples = []
    for n in range(REPEAT.get(key, 1)):
        time.sleep(2.7 if key.endswith("cached_dma") else 2.2)
        sites.check_live(ctx)
        obs = retest.read_case(key, ctx["project"], args, flash, ctx["probe"])
        c.write_new(folder / f"sample{n}.json", obs)
        samples.append(obs)
    sites.check_live(ctx)
    receipt = retest.assemble(key, ctx["project"], flash, args, samples)
    c.write_new(folder / "receipt.json", receipt)
    return validate_record(current, key, receipt)


def execute(site, targets, output, current, jobs):
    mapping = sites.validate(c.read(targets))
    require(mapping[site]["profile"] == SITES[site], "wrong mapping")
    output.mkdir(parents=True, exist_ok=False)
    for key, (args, unbound) in jobs.items():
        ctx = sites.bind(unbound, site, mapping[site])
        folder = output / key
        folder.mkdir(exist_ok=False)
        phase = "program"
        try:
            flash = sites.program(ctx)
            c.write_new(folder / "program.json", flash)
            print("verified", site, key, flash["elf"][:12], flush=True)
            phase = "sample"
            result = sample(folder, key, args, ctx, flash, current)
            print("PASS", key, result, flush=True)
        except Exception as exc:
            # No raw probe, compiler, or transport data in a public incident.
            why = type(exc).__name__
            if isinstance(exc, (ValueError, RuntimeError)) and re.fullmatch(r"[a-zA-Z ,_-]{4,100}", str(exc)):
                why = str(exc)
            c.write_new(folder / "incident.json", dict(key=key, site=site, phase=phase, elf=ctx["code"],
                                                      utc=c.now(), reason=why))
            raise RuntimeError("stopped at " + key + " " + phase + " " + why) from None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("root", type=Path)
    parser.add_argument("site", choices=SITES)
    parser.add_argument("--case", action="append")
    parser.add_argument("--targets", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--program-and-run", action="store_true",
                        help="replace the internal test image, only after completing all monitors at this site")
    opt = parser.parse_args()
    candidate, jobs = plan(opt.root.resolve(), opt.site, opt.case)
    print("Reviewed plan", opt.site, list(jobs), flush=True)
    if opt.program_and_run:
        require(opt.targets and opt.output, "private targets and new results folder required")
        execute(opt.site, opt.targets, opt.output, candidate, jobs)
