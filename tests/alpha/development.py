"""Bind the reference project creator, media builds and the post-media QEMU repeats."""
import argparse
from pathlib import Path

import alpha_support as c
from alpha_support import require
import alpha_delta
import dual
import media
import templates

DATA = c.RECORDS / "development.json"
PROXY = "483631590b97aea9e855e5d896c06393f6c71f8e"
PREPARE = c.ROOT / "scripts/prepare-examples.py"
CASES = {b + "-multiboard": "multiboard_demo" for b in c.BOARDS}
CASES.update({"f407ve-display_demo": "display_demo", "h743zi-storage_demo": "storage_demo"})
HEADERS = ("tests/simulation/include/ss_probe.h", "tests/simulation/include/ss_context_probe.h")


def gather(five, old, current):
    previous = c.lineage.historical()
    base = c.read(old / "dual_normal/.ss/simulation/evidence.json")["inputs"]["sdk"]
    delta = {k: v for k, v in base.items() if previous.get(k) != v}
    require({**previous, **delta} == base and len(delta) == 16, "incomplete earlier SDK")
    data = c.read(five / "PROJECTS.json")
    require(data["reference"] == "tests/alpha/results/rebuild.json"
            and data["observations"] == "tests/alpha/results/retest.json"
            and data["hardware_run"] is False and (five / "START.html").is_file(), "comparison input")
    for row in data["projects"].values():
        require(c.digest(five / row["project"] / ".ss/build/evidence.json") == row["evidence_sha256"],
                "different local build")
    runs = {}
    for key in set(dual.CASES) - {"normal"}:
        row = c.read(current / (key + ".json"))
        require(row == dual.record(current / ("dual_" + key), row["verified"]), "different simulation")
        runs[key] = row
    return dict(proxy=PROXY, historical=delta, sdk=c.identity(c.lineage.current()), simulation=runs,
                projects=data["projects"], generator=c.digest(PREPARE), observed=c.now())


def projects(data, ref):
    require(data["projects"].keys() == CASES.keys() and data["generator"] == c.digest(PREPARE), "generator")
    for k, name in CASES.items():
        refrow, extra = ref["runs"][k], ref["extra"][k]
        mcu, _, mhz, _, _ = c.prepare.BOARDS[k.split("-")[0]]
        x = data["projects"][k]
        require(x["mcu"] == mcu and x["project"] == mcu + "/" + name and x["mode"] == refrow["mode"]
                and x["clock_hz"] == mhz*1000000 and x["artifact"] == x["reference"] == "PASS"
                and x["verification"] == dict(artifact="PASS", platform="UNKNOWN",
                                             project="UNKNOWN" if refrow["mode"] == "Protected" else "N/A")
                and x["artifact_sha256"] == dict(elf=refrow["elf"], bin=extra["bin"], hex=extra["hex"])
                and x["configuration_sha256"] == refrow["config"]
                and x["commands_compared"] == extra["route"]["rows"]
                and x["normalized_commands_sha256"] == extra["route"]["canonical"]
                and x["toolchain_sha256"] == refrow["source"]["toolchain"]
                and x["flash_bytes"] == refrow["image"]["flash"] and x["ram_bytes"] == refrow["image"]["ram"]
                and c.replay.digest(x["evidence_sha256"]), "reference mismatch " + k)


def simulations(data, sdk):
    old = {**c.lineage.historical(), **data["historical"]}
    current = {**sdk, **{name: c.digest(c.ROOT / name) for name in HEADERS}}
    prior = c.read(c.RECORDS / "storage-ram.json")
    installed = c.read(templates.DATA)
    example = next(row for row in installed["images"] if row["output"] == "simulation"
                   and row["example"] == "dual_storage")
    require(data["proxy"] == PROXY and len(data["historical"]) == 16 and len(old) == 276
            and installed["sdk"] == data["sdk"] == c.identity(sdk) and prior["board_config"] == "f407ve"
            and prior["proxy"] == "netduinoplus2" and prior["runs"].keys() == set(dual.CASES)
            and data["simulation"].keys() == set(dual.CASES) - {"normal"}, "unexpected proxy")
    for k, row in prior["runs"].items():
        source = c.describe(dual.make, "f407ve", k)[0]
        require(row["project"] == source and row["inputs"] == c.identity(dict(project=source, sdk=old))
                and row["test"] == "PASS" and row["log"][0].startswith("PASS SSRTOS dual_storage firmware self-test")
                and row["log"][-1] == "RESULT 0 FAULTS " + str(int(k == "exception")), "earlier test " + k)
        if k == "normal":
            require(example["elf_sha256"] == row["elf"] and example["artifact"] == "PASS", "template")
        else:
            new = data["simulation"][k]
            require(new["inputs"] == c.identity(dict(project=source, sdk=current))
                    and c.replay.utc(new["verified"]) > c.replay.utc(row["verified"])
                    and all(new[t] == row[t] for t in ("project", "elf", "test", "tools", "log", "services")),
                    "changed QEMU result " + k)


def media_builds(sdk):
    records = c.read(c.RECORDS / "media-builds.json")
    require(records["scenario"] == "build-only and independent table checks"
            and records["builds"].keys() == set(media.CASES + media.PAIRS), "media build scope")
    for k, item in records["builds"].items():
        sources, hw, plan = c.describe(media.make, k)
        sources.pop("README.md", None)
        row = item["row"]
        require(item["case"] == k and item["sdk"] == c.identity(sdk) and item["controls"] == 6
                and item["proofs"] == (143 if k == "pair_build_only" else 142)
                and item["sectors"] == [a.get("permissions", []) for a in plan["apps"]]
                and row["project"] == sources and row["mode"] == plan["mode"] == "Protected"
                and row["source"]["inputs"] == c.identity(dict(project=sources, sdk=sdk))
                and 0 < row["image"]["flash"] <= hw["flash_bytes"] and row["image"]["timer"]["forced_compare_vector"]
                and row["source"]["toolchain"] in c.read(c.board_delta.BUILDS)["tools"]
                and c.replay.digest(row["elf"]), "different physical media build " + k)


def check(data):
    ref, _ = alpha_delta.load()
    projects(data, ref)
    simulations(data, ref["sdk"])
    media_builds(ref["sdk"])


if __name__ == "__main__":
    arg = argparse.ArgumentParser(description=__doc__)
    arg.add_argument("--collect", nargs=3, type=Path, metavar=("PROJECTS", "EARLIER", "CURRENT"))
    opts = arg.parse_args()
    data = gather(*opts.collect) if opts.collect else c.read(DATA)
    check(data)
    if opts.collect:
        c.write_new(DATA, data)
    print("PASS 5 reference projects, 5 QEMU storage cases, 5 physical-media builds only")
