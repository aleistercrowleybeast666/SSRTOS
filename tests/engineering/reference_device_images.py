"""Build the reference driver projects for each matched native part offline.

One writer per cache. On Windows wait for enough memory for a single build.
Use --out to replay archives. Put a 'pause' file in the cache to stop after the current build.
The temporary projects never contact hardware.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import tomllib
import traceback
from zipfile import ZIP_DEFLATED, ZipFile

from reference_drivers import ROOT, guard, prepare
import reference_images as images
import stm32_reference as ref
from stm32_reference import require
import stm32_modes as modes
import stm32_contracts as fixtures
import stm32_device_images as receipts

sys.path.insert(0, str(ROOT/"tests/alpha"))
import port_inputs

KEEP = ("firmware.elf", "firmware.bin", "firmware.hex", "image.json", "report.json", "evidence.json",
        "toolchain.json", "commands.json", "Evidence.lean", "lean.log", "impact.json", "resolved.json")
SOURCE = ("hardware.toml", "system.toml")


def execute(cli, command, project):
    args = [cli, command, project, "--json"]
    process = subprocess.run(args, capture_output=True, cwd=ROOT, timeout=440,
                             env=dict(os.environ, SSRTOS_SDK=str(ROOT), SSRTOS_PROJECT_MODE="shared"))
    require(process.returncode == 0, f"ss {command}: "+str(process.stdout[-1200:]))
    raw = json.loads(process.stdout)
    d = raw["data"]
    require(raw["ok"] is True and d["mode"] == "Protected" and d["simulation"] is False
            and d["image"] == "IMAGE_CONSISTENT" and d["lean_theorems"] > 0
            and d["verification"]["status"] == "PASS", "driver "+command)
    return d


def resolved(files, chip, case, row, data, source):
    hw, system = (tomllib.loads(files[name].decode()) for name in SOURCE)
    key = receipts.key_of(fixtures.BOARDS[chip[:7]], case)
    cfg = receipts.expected_config(data, key, row)
    tag = fixtures.tag(cfg)
    require(hw["mcu"] == chip and hw["package"] == row["package"] and not hw.get("vendor")
            and system["mode"] == "Protected" and system["name"] == "bench_"+case
            and json.loads(files["resolved.json"]) == cfg and fixtures.tag(cfg) == tag, "wrong driver config")
    evidence = json.loads(files["evidence.json"])
    require(evidence["schema"] == 2 and evidence["simulation"] is False and
            ref.identity(evidence["inputs"]["sdk"]) == ref.pinned()["sdk"], "SDK change")
    project = dict(source[key]["project"])
    project["hardware.toml"] = sha256(files["hardware.toml"]).hexdigest()
    original = receipts.original_source(files["system.toml"].decode(), key)
    require(sha256(original.encode()).hexdigest() == project["system.toml"], "wrong fixture template")
    project["system.toml"] = sha256(files["system.toml"]).hexdigest()
    require(evidence["inputs"]["project"] == project, "unexpected project change")
    require(all(evidence["files"][name] == sha256(files[name]).hexdigest() for name in KEEP
                if name != "evidence.json"), "changed evidence member")
    return cfg, tag


def inspect(archive, chip, case, row, data, source, pin):
    with ZipFile(archive) as z:
        names = set(KEEP + SOURCE + ("verified.json",))
        require(set(z.namelist()) == names and len(z.namelist()) == len(names) and
                all(0 < z.getinfo(n).file_size <= 16*1024*1024 for n in names), "unexpected archive")
        files = {n: z.read(n) for n in names}
    cfg, tag = resolved(files, chip, case, row, data, source)
    meta, report, check = [json.loads(files[k+".json"]) for k in ("image", "report", "verified")]
    elf, binary = files["firmware.elf"], files["firmware.bin"]
    lean = report["lean"]
    require(report["status"] == "PROTECTED" and report["simulation"] is False and report["mcu"] == chip
            and report["verification"]["status"] == "PASS" and report["mode"] == "Protected"
            and report["devices"] == cfg["hardware"]["devices"]
            and lean["status"] == "MODEL_AND_NUMERIC_CHECKS_PASSED"
            and all(lean[k] == "UNKNOWN" for k in ("binary_semantics_status", "hardware_time_status",
                                                   "implementation_refinement_status")), "report drift")
    checks = {r["id"]: r["status"] for r in report["verification"]["checks"]}
    require(checks["hardware"] == checks["budget_overrun_bound"] == "UNKNOWN"
            and all(checks[k] == "PASS" for k in ("configuration", "image", "partitions",
                                                 "protected_policy", "lean", "impact")), "incorrect checks")
    info = images.fingerprint(elf, binary, meta, row)
    require(info["configuration"] == tag and meta["hex_sha256"] == sha256(files["firmware.hex"]).hexdigest()
            and check == dict(chip=chip, test=case, inputs=ref.identity(pin), elf=meta["elf_sha256"],
                              binary=meta["bin_sha256"], checks=lean["theorems"])
            and meta["time_enforcement"]["unit_counts"]*500 == row["clock_hz"],
            "driver identity mismatch")
    apps = meta["applications"]
    require([(a["name"], a["partition"]["flash_bytes"]) for a in apps] ==
            [(a["name"], a["flash_bytes"]) for a in cfg["system"]["apps"]], "wrong application slots")
    room = min(a["partition"]["flash_bytes"]-a["flash_image_bytes"] for a in apps)
    key = receipts.key_of(fixtures.BOARDS[chip[:7]], case)
    summary = dict(info, part=chip, flash=meta["flash"]["programmed_bytes"],
                   adjusted=key in receipts.RESIZED, headroom=meta["flash"]["headroom_before_partitions"],
                   unused_in_smallest_app_slot=room,
                   ram=meta["ram"]["all_banks_bytes"], checks=lean["theorems"])
    return summary, binary, check


def materialize(cli, project, chip, case, row, key, original, source, pin, path):
    hw = project/"hardware.toml"
    if not (project/".ss/build/.complete").is_file():
        expected = source[key]["project"]
        require(all(ref.sha(project/name) == value for name, value in expected.items()), "fixture drift")
        text = hw.read_text("utf8")
        plan = tomllib.loads(text)
        guard.validate_plan(plan, tomllib.loads((project/"system.toml").read_text("utf8")))
        if not original:
            for field, value in (("mcu", chip), ("package", row["package"])):
                old = f'{field} = "{plan[field]}"'
                require(text.count(old) == 1, "ambiguous project")
                text = text.replace(old, f'{field} = "{value}"', 1)
            hw.write_text(text, encoding="utf8", newline="\n")
            require(tomllib.loads(text) == dict(plan, mcu=chip, package=row["package"]), "fixture edit")
        receipts.revise(project/"system.toml", key)
        execute(cli, "build", project)
    check = execute(cli, "verify", project)
    record = dict(chip=chip, test=case, inputs=ref.identity(pin), elf=check["elf_sha256"],
                  binary=check["bin_sha256"], checks=check["lean_theorems"])
    with ZipFile(path, "x", ZIP_DEFLATED, compresslevel=2) as z:
        for name in KEEP:
            z.write(project/".ss/build"/name, name)
        for name in SOURCE:
            z.write(project/name, name)
        z.writestr("verified.json", json.dumps(record))


def collect(cache, tasks, index, data, source, pin, failures):
    anchors, binary, items, missing = {}, {}, {}, []
    for chip, board, case in tasks:
        archive = cache/(chip+"-"+case+".zip")
        if not archive.is_file():
            missing.append(chip+"/"+case)
            continue
        info, body, checked = inspect(archive, chip, case, index[chip], data, source, pin)
        key = receipts.key_of(board, case)
        if chip == receipts.HARDWARE[board]:
            anchors[key] = info
            binary[key] = body
        base = anchors[key]
        require(dict(info, configuration=base["configuration"], part=base["part"]) == base,
                "image reports differ "+chip+" "+case)
        images.same_payload(body, binary[key], info["offset"])
        items.setdefault(chip, {})[case] = [checked["elf"], checked["binary"],
                                           info["configuration"], ref.identity(base)]
    record = dict(schema=1, inputs=pin, groups=anchors, images=items, missing=sorted(missing),
                  status="UNKNOWN" if missing or failures else "PASS", physical="NOT RUN", failures=failures)
    receipts.verify(record, data, index)
    return record


def priority(task):
    part, board, _ = task
    if part == receipts.HARDWARE[board]:
        return 0
    if part in {r[0] for r in ref.FAMILIES.values()}:
        return 1
    return 2 if part[5:9] in ("G474", "F407", "H743") else 3


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, required=True)
    parser.add_argument("--cache", required=True, help="directory name directly below target")
    parser.add_argument("--out", type=Path, help="only reread the archives")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--retry", action="store_true")
    args = parser.parse_args()
    root = ROOT/"target"
    require(args.cache and args.cache.replace("-", "").isascii() and args.cache.replace("-", "").isalnum(),
            "use a simple cache directory name")
    cache = root/args.cache
    cache.mkdir(exist_ok=True, parents=True)
    require(cache.resolve().parent == root.resolve(), "unexpected cache")
    fixtures_root = cache
    cache = fixtures_root/"compiled"
    cache.mkdir(exist_ok=True)
    require(cache.resolve() == cache, "unexpected image directory")
    pin = receipts.pins()
    cli = args.cli.resolve(strict=True)
    require(ref.sha(cli) == pin["cli"] and ref.sha(cli.with_name("ss-verify"+cli.suffix)) == ref.pinned()["verifier"],
            "different CLI or verifier")
    port_inputs.inputs()
    cli_out = json.loads(subprocess.check_output([cli, "stm32", "modes", "--json"]))
    table = json.loads((ROOT/"docs/stm32-support.json").read_bytes())
    index = modes.catalogue(cli_out["data"], table, json.loads((ROOT/modes.HISTORY).read_bytes())["runs"])
    data = json.loads(fixtures.RECEIPT.read_bytes())
    fixtures.verify(data, ref.plan(index, table), index)
    source = json.loads(fixtures.BASE.read_bytes())["runs"]
    tasks = sorted(receipts.scope(data), key=priority)
    names = {p+"-"+c: p+"/"+c for p, _, c in tasks}
    done = {p.stem for p in cache.glob("*.zip")}
    require(done <= names.keys(), "unknown archives")
    old = sorted(cache.glob("STM32*-failure-*.txt"))
    failures = [dict(test=names[f.name.split("-failure-")[0]], record=ref.sha(f)) for f in old]
    if args.out:
        record = collect(cache, tasks, index, data, source, pin, failures)
        with args.out.open("x", encoding="utf8", newline="\n") as out:
            out.write(json.dumps(record, sort_keys=True, indent=2)+"\n")
        print(record["status"], len(done), "images rechecked,", len(failures), "retained failures")
        return int(record["status"] != "PASS")
    require(not old or args.retry, "inspect failures before --retry")
    print("planned", len(tasks), "cached", len(done), flush=True)
    attempted = 0
    for chip, board, case in tasks:
        name, key = chip+"-"+case, receipts.key_of(board, case)
        if name in done:
            continue
        if args.limit is not None and attempted >= args.limit:
            break
        if os.name == "nt":
            from order_queue import free_mib
            while not (fixtures_root/"pause").exists():
                physical, commit = free_mib()
                if physical >= 1920 and commit >= 2800:
                    break
                print("waiting for memory", physical, commit, flush=True)
                time.sleep(20)
        if (fixtures_root/"pause").exists() or shutil.disk_usage(cache).free < 5*1024**3:
            return 2
        if attempted % 12 == 0:
            port_inputs.inputs()
            require(receipts.pins() == pin, "driver inputs changed")
        start = time.perf_counter()
        try:
            with TemporaryDirectory(dir=cache, prefix="work-") as td:
                temp = Path(td)
                original = chip == receipts.HARDWARE[board]
                # Keep the original anchor projects locally for optional supervised checks.
                folder = fixtures_root if original else temp
                if original and key in receipts.RESIZED:
                    folder = fixtures_root/"revised"
                    folder.mkdir(exist_ok=True)
                project = folder/key
                if not project.exists():
                    project = prepare.prepare(board, case, folder)
                require(project.resolve() == folder.resolve()/key, "unexpected fixture")
                path = temp/"capture.zip"
                materialize(cli, project, chip, case, index[chip], key, original, source, pin, path)
                summary, _, _ = inspect(path, chip, case, index[chip], data, source, pin)
                require(not (cache/(name+".zip")).exists(), "archive already exists")
                path.rename(cache/(name+".zip"))
            done.add(name)
            attempted += 1
            print("PASS", len(done), name, summary["checks"], summary["flash"], summary["ram"],
                  round(time.perf_counter()-start, 1), flush=True)
        except Exception as exc:
            with (cache/(name+"-failure-"+str(time.time_ns())+".txt")).open("x", encoding="utf8") as f:
                traceback.print_exc(file=f)
            print("FAILED", name, type(exc).__name__, flush=True)
            return 1
    require(receipts.pins() == pin, "driver input drift")
    print("archive count", len(done), "of", len(tasks))
    return 0


if __name__ == "__main__":
    sys.exit(main())
