"""Incremental single-MCU Protected starter builds, excluding separately linked layouts.

Use a private cache below target/. Each verified archive is closed immediately.
At most one build runs per invocation. Report generation reopens every archive,
checks the exact configuration and prevents partial results from becoming PASS.
No probes or network inputs.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory
import time
import traceback
from zipfile import ZipFile, ZIP_DEFLATED

import protected_ports as ports
from tier_b_lab import ROOT, CLI, sha

LAB = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT/"tests/alpha"))
sys.path.insert(0, str(ROOT/"scripts"))
import port_inputs
import stm32_modes as catalog

CONTENTS = ("hardware.toml", "system.toml", ".ss/build/firmware.elf", ".ss/build/firmware.bin",
            ".ss/build/firmware.hex", ".ss/build/image.json", ".ss/build/report.json",
            ".ss/build/toolchain.json", ".ss/build/commands.json", ".ss/build/Evidence.lean",
            ".ss/build/lean.log", ".ss/build/partitions.json", ".ss/build/impact.json")


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def plan():
    old = catalog.load_record("protected-layouts", "protected_ports")
    replay = json.loads((LAB/"port-recheck.json").read_bytes())
    quota = catalog.physical_plans(catalog.load_record("g474-guard", "g474_guard"))
    catalog.reinspection(replay, old, quota)
    assert sha(ports.VERIFIER) == replay["verifier"]
    eligible = {items[0]["part"]: items[0] for items in ports.groups("orders")}
    grouped = {r["built"]: r for r in old["results"]}
    assert len(eligible) == 1704 and len(grouped) == 102
    assert all(re.fullmatch("STM32[A-Za-z0-9]+", k) for k in eligible)
    parent = catalog.representatives(old, eligible)
    assert set(eligible) == set(parent)
    todo = [row for k, row in eligible.items() if k not in grouped]
    # Prioritize all remaining G474 references and cover each platform early.
    priority = {}
    for row in todo:
        key = row["family"], row["cpu"], row["native"]
        priority[row["part"]] = priority.get(key, 0)
        priority[key] = priority[row["part"]] + 1
    todo.sort(key=lambda r: (not r["part"].startswith("STM32G474"), priority[r["part"]], r["part"]))
    return {row["part"]: row for row in todo}


def inputs():
    port_inputs.inputs()
    return dict(schema=1, sdk=port_inputs.SDK, cli=sha(CLI), verifier=sha(ports.VERIFIER),
                test=sha(Path(__file__)), runner=sha(LAB/"protected_ports.py"),
                caller=sha(LAB/"tier_b_lab.py"), mutations=sha(ROOT/"tests/host/image_check.py"),
                layouts=sha(LAB/"protected-layouts.json"), recheck=sha(LAB/"port-recheck.json"))


def inspect(path, ref, pin):
    with ZipFile(path) as z:
        assert z.namelist() == [*CONTENTS, "result.json"]
        assert z.testzip() is None and all(z.getinfo(k).file_size < 16*1024*1024 for k in z.namelist())
        obj = json.loads(z.read("result.json"))
        assert obj["inputs"] == pin
        r = obj["result"]
        assert r["built"] == ref["part"] and r["members"] == [ref["part"]] and r["status"] == "PASS"
        assert r["layout"] == json.loads(json.dumps(ports.group_key(ref)))
        assert r["native"] == ref["native"] and r["template"] == ref["classification"]["protected_template"]
        assert r["vectors_rejected"] and r["model_checks"] > 0
        needs_binding = not ref["native"] or ref["cpu"] == "cortex-m0plus"
        assert r["binding_rejected"] is (True if needs_binding else None)
        assert r["mpu_words_rejected"] == {"cortex-m0plus": 6, "cortex-m33": 8}.get(ref["cpu"], 0)
        im = json.loads(z.read(".ss/build/image.json"))
        report = json.loads(z.read(".ss/build/report.json"))
        assert im == report["image"] and report["mcu"] == r["built"] and report["simulation"] is False
        assert report["lean"]["theorems"] == r["model_checks"]
        assert report["mode"] == "Protected" and im["outcome"] == "IMAGE_CONSISTENT"
        for path_in_zip, key in zip(CONTENTS[:4], ("hardware", "system", "elf", "binary"), strict=True):
            assert hashlib.sha256(z.read(path_in_zip)).hexdigest() == r[key]
        for fmt in ("elf", "bin", "hex"):
            assert hashlib.sha256(z.read(".ss/build/firmware."+fmt)).hexdigest() == im[fmt+"_sha256"]
        assert r["flash"] == im["flash"]["programmed_bytes"] and r["ram"] == im["ram"]["all_banks_bytes"]
        return r


def build(root, row, pin):
    name = row["part"]
    assert re.fullmatch("STM32[A-Za-z0-9]+", name)
    dest = root/(name+".zip")
    assert not dest.exists() and root.resolve() == root
    with TemporaryDirectory(prefix="work-", dir=root) as td:
        scratch = Path(td).resolve(strict=True)
        assert scratch.parent == root
        result = ports.check([row], scratch)
        project = scratch/name
        archive = scratch/"capture.zip"
        with ZipFile(archive, "x", compression=ZIP_DEFLATED, compresslevel=2) as z:
            for n in CONTENTS:
                z.write(project/n, n)
            z.writestr("result.json", json.dumps(dict(inputs=pin, result=result, ended=stamp())))
        inspect(archive, row, pin)
        assert not dest.exists() and dest.parent == root
        archive.rename(dest)
    return result

def cache_path(name):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]+", name):
        raise ValueError("choose a folder name under target")
    parent = (ROOT/"target").resolve(strict=True)
    if parent != ROOT.resolve()/"target":
        raise ValueError("use a local target directory")
    directory = parent/name
    directory.mkdir(exist_ok=True)
    if directory.resolve() != directory or not directory.is_dir():
        raise ValueError("unexpected cache directory")
    return directory


def summary(root, todo, pin, out):
    names = {f.stem for f in root.glob("*.zip")}
    assert names <= set(todo) and not out.exists()
    results = []
    for key in sorted(names):
        row = inspect(root/(key+".zip"), todo[key], pin)
        results.append([row[k] for k in FIELDS])
    missing = sorted(todo.keys()-names)
    failures = [dict(part=name.stem.split("-")[0], phase="build_or_inspect", archive=sha(name))
                for name in sorted(root.glob("STM32*-failure-*.txt"))]
    result = dict(schema=1, inputs=pin, scope="New per-order Protected starters, excluding the 102 layouts",
                  fields=FIELDS, requested=len(todo), missing=missing, retained_failures=failures,
                  status="UNKNOWN" if missing or failures else "PASS", physical="NOT RUN")
    with out.open("x", encoding="utf8", newline="\n") as stream:
        stream.write(json.dumps(result, indent=2)[:-1].rstrip()+',\n  "results": [\n')
        stream.write(",\n".join("    "+json.dumps(item, separators=(",", ":")) for item in results))
        stream.write("\n  ]\n}\n")
    print(result["status"], len(results), "new images", len(missing), "missing", len(failures), "retained")
    return 1 if missing or failures else 0


FIELDS = ("built", "hardware", "system", "elf", "binary", "model_checks", "flash", "ram",
          "vectors_rejected", "binding_rejected", "mpu_words_rejected")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", required=True, help="private job directory name under target")
    parser.add_argument("--limit", type=int, help="exit after this many new attempts")
    parser.add_argument("--out", type=Path, help="summary only, re-read archives without building")
    parser.add_argument("--retry", action="store_true", help="retry prior failures without removing them")
    parser.add_argument("--plan", action="store_true", help="validate the candidate list without building")
    args = parser.parse_args()
    assert args.limit is None or args.limit > 0
    pin = inputs()
    todo = plan()
    assert len(todo) == 1602
    root = cache_path(args.cache)
    attempts, failures = 0, 0
    present = {p.stem for p in root.glob("*.zip")}
    assert present <= todo.keys()
    print("Plan", len(todo), "cached", len(present), "remaining", len(todo)-len(present), flush=True)
    if args.plan:
        return 0
    if args.out:
        return summary(root, todo, pin, args.out)
    for name, ref in todo.items():
        if name in present or (not args.retry and any(root.glob(name+"-failure-*.txt"))):
            continue
        if (root/"pause").exists() or (args.limit and attempts >= args.limit):
            break
        if shutil.disk_usage(root).free < 5*1024**3:
            print("Pausing for disk space.", flush=True)
            return 2
        if attempts % 20 == 0:
            assert inputs() == pin, "source or tool drift"
        attempts += 1
        start = time.perf_counter()
        try:
            result = build(root, ref, pin)
        except Exception as exc:
            failures += 1
            with (root/(name+"-failure-"+str(time.time_ns())+".txt")).open("x", encoding="utf8") as stream:
                traceback.print_exc(file=stream)
            print("ERROR", stamp(), name, type(exc).__name__, flush=True)
            if failures >= 3:
                break
            continue
        print("PASS", stamp(), len(present)+attempts-failures, name, result["flash"], result["ram"],
              round(time.perf_counter()-start, 2), flush=True)
    assert inputs() == pin
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
