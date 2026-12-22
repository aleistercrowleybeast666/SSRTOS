"""Check the complete catalog of first-party STM32 projects in the relocated Windows SDK."""
import argparse
from collections import Counter
from pathlib import Path
import re
import tomllib
import alpha_support as c
from alpha_support import require
import desktop
import application_suite
import host_evidence as h

DATA = c.RECORDS / "templates.json"
CURRENT = c.RECORDS / "templates33.json"
COMMAND = "tests/host/all_examples.py --stm32 --temporary"


def pack(artifacts):
    source = c.read(artifacts / "source.json")
    cases = c.read(artifacts / "stm32.json")
    return dict(source=source, sdk=c.identity(c.lineage.current()), inputs=c.identity(h.template_inputs(cases)),
                run=dict(command=COMMAND, stdout_sha256=c.digest(artifacts / "run.log")), images=cases)


def check(batch, *, fresh=False):
    pkg = c.read(desktop.CURRENT if fresh else desktop.DATA)
    desktop.check(pkg, fresh=fresh)
    rows, log = batch["images"], batch["run"]
    runner = c.ROOT / h.EXAMPLE_SCRIPT
    require(log["command"] == COMMAND and batch["source"] == dict(
        archive=pkg["preflight"], git=pkg["git"], cli=pkg["assets"]["dist/ss.exe"]["sha256"],
        runner=dict(sha256=c.digest(runner), bytes=runner.stat().st_size)) and batch["sdk"] == pkg["sdk"],
        "different SDK or runner")
    builds, sim = h.check_templates(rows, log, current="alpha")
    catalog = {}
    for file in (c.ROOT / "examples").glob("*/hardware.toml"):
        part = tomllib.loads(file.read_text("utf8"))["mcu"]
        if re.match(r"^STM32(F(103|407)|G474|H743)", part):
            catalog[file.parent.name] = part
    require(catalog == {n: r["target"] for n, r in builds.items()}
            and c.identity(h.template_inputs(rows)) == batch["inputs"], "project inventory changed")
    for name, row in builds.items():
        system = tomllib.loads((c.ROOT / "examples" / name / "system.toml").read_text("utf8"))
        require(row["mode"] == system["mode"] and (name not in sim or row["elf_sha256"] != sim[name]["elf_sha256"]),
                "unexpected execution mode " + name)
    if fresh:
        earlier = {(x["example"], x["output"]): x for x in c.read(DATA)["images"]}
        current = {(x["example"], x["output"]): x for x in rows}
        require(current.keys() == earlier.keys(), "preflight example set differs")
        changes = {k: {f for f, v in old.items() if v != current[k].get(f)}
                   for k, old in earlier.items() if old != current[k]}
        hashes = {"bin_sha256", "elf_sha256"}
        require(changes == {("protected_device", "build"): hashes,
                            ("protected_device", "simulation"): hashes,
                            ("sd_fat", "build"): hashes | {"flash_programmed"},
                            ("sd_read", "build"): hashes | {"flash_programmed"}}
                and all(current[k].keys() == old.keys() for k, old in earlier.items())
                and all(builds[name]["flash_programmed"] - earlier[name, "build"]["flash_programmed"] == size
                        for name, size in (("sd_fat", 32), ("sd_read", 72))), "unreviewed image delta")
        application_suite.verify(c.read(c.RECORDS / "applications.json"), rows)
        print("PASS 77 identical example rows, four reviewed changes, 15 application checks still match")
    previous = {(x["example"], x["output"]): x for x in c.read(h.CURRENT)["STM32"]}
    delta = Counter()
    for r in rows:
        old = previous.pop((r["example"], r["output"]), None)
        if old is None:
            require(r["example"] == "dual_storage", "unreviewed addition")
            delta["added"] += 1
        else:
            delta["same" if r == old else "changed"] += 1
    require(not previous, "lost example")
    print("PASS installed STM32 examples", len(builds), "builds", len(sim), "QEMU",
          len(builds) - len(sim), "SS512", dict(delta))
    return builds, sim


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", type=Path, help="preflight results with stdout")
    opts = parser.parse_args()
    if opts.collect:
        record = pack(opts.collect)
        check(record, fresh=True)
        c.write_new(CURRENT, record)
    else:
        record = c.read(DATA)
        check(record)
        application_suite.verify(c.read(c.RECORDS / "applications.json"), record["images"])
        print("PASS 15 application checks matched to installed examples")
        check(c.read(CURRENT), fresh=True)
