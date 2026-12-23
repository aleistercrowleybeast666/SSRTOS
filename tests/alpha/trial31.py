"""Offline plan by default. Recheck only changed, protected, internal test images on a bound A or H7."""
import argparse
from pathlib import Path
import time

import alpha_support as c
from alpha_support import require
import alpha_delta
import bench_sites as sites
import delta31
import retest

SITES = {"F4-A": "f407ve", "F4-B": "f407ve", "H7": "h743zi"}
REVISION = {"F4-A": "100f6413", "F4-B": "10076413", "H7": "20036450"}


def assigned(key):
    if key == "f407ve-controller":
        return "F4-B"  # Preserve the full silicon revision of the original controller trial.
    return "H7" if key.startswith("h743zi-") else "F4-A"


REPEAT = {"f407ve-adc_window": 3, "h743zi-cached_dma": 2}


def plan(root, site, requested):
    before, after = alpha_delta.load()[0], delta31.load()
    current, changed = after
    profile = SITES[site]
    available = {k for k in changed if k.startswith(profile+"-") and assigned(k) == site}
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
    receipt = record["program"] if "program" in record else record["flash"]
    require(receipt["idcode"] == REVISION[assigned(key)], "wrong silicon revision for site")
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


def reason(error):
    """Keep a bounded diagnostic category. Never copy a transport line into a receipt."""
    if isinstance(error, RuntimeError):
        text = str(error)
        if c.swd.examination_alias(text):
            return "SWD examination alias"
        for message in ("check interrupted program before retry", "live identification unavailable",
                        "identity, probe or programming check failed"):
            if text == message:
                return message
        for signature, result in (("failed to read memory", "SWD read failure"),
                                  ("examination failed", "SWD examination failure"),
                                  ("timed out while waiting for target halted", "halt timeout")):
            if signature in text.lower():
                return result
    return type(error).__name__


def earlier(site, key, ctx, folder):
    """Only reuse a verified programming event whose first observation was interrupted."""
    require({p.name for p in folder.iterdir()} == {"incident.json", "program.json"},
            "partial samples or missing original files")
    event = c.read(folder / "incident.json")
    flash = c.read(folder / "program.json")
    require(event["site"] == site and event["key"] == key and event["phase"] == "sample"
            and event["elf"] == flash["elf"] == ctx["code"] and flash["config"] == ctx["config"]
            and flash["model"] == ctx["model"] and flash["board"] == ctx["confirm"]
            and flash["verified"] is True and flash["artifact"] == "PASS" and flash["mode"] == "Protected"
            and flash["write_protection"] is False and flash["rdp"] == "aa"
            and c.replay.utc(flash["observed_utc"]) <= c.replay.utc(event["utc"]), "different failed trial")
    return flash


def execute(site, targets, output, current, jobs, resample=None):
    mapping = sites.validate(c.read(targets))
    require(mapping[site]["profile"] == SITES[site], "wrong mapping")
    require(not resample or len(jobs) == 1, "one running image only")
    output.mkdir(parents=True, exist_ok=False)
    for key, (args, unbound) in jobs.items():
        ctx = sites.bind(unbound, site, mapping[site])
        folder = output / key
        folder.mkdir(exist_ok=False)
        previous = earlier(site, key, ctx, resample / key) if resample else None
        phase = "program"
        try:
            flash = previous if previous is not None else sites.program(ctx)
            c.write_new(folder / "program.json", flash)
            print("original receipt" if resample else "verified", site, key, flash["elf"][:12], flush=True)
            phase = "sample"
            result = sample(folder, key, args, ctx, flash, current)
            print("PASS", key, result, flush=True)
        except Exception as exc:
            # No raw probe, compiler, or transport data in a public incident.
            why = reason(exc)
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
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--resample", type=Path, help="retry one failed capture on the same image without flashing")
    action.add_argument("--program-and-run", action="store_true",
                        help="replace the internal test image, only after completing all monitors at this site")
    opt = parser.parse_args()
    candidate, jobs = plan(opt.root.resolve(), opt.site, opt.case)
    print("Reviewed plan", opt.site, list(jobs), flush=True)
    if opt.program_and_run or opt.resample:
        require(opt.targets and opt.output, "private targets and new results folder required")
        execute(opt.site, opt.targets, opt.output, candidate, jobs, opt.resample)
