"""Rebuild archived board inputs against an exact Alpha SDK. Never flashes a target."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import argparse
import shutil
import json
import sys
import alpha_support as c
from alpha_support import require, identity, lineage
import baseline
import board_delta as bd
import controller_case
import revision


def reference():
    ref = revision.validate_rebuild(c.read(revision.REBUILT), revision.archived(), lineage.historical())
    for board, r in c.read(controller_case.AFTER)["runs"].items():
        key = board + "-controller"
        ref["runs"][key], ref["extra"][key] = r["row"], r["extra"]
    return ref


def rebuild(key, ref, saved, dest, sdk):
    old = ref["runs"][key]
    d = dest / key
    if not d.exists():
        if key.endswith("-controller"):
            controller_case.prepare(key.split("-")[0], d)
        else:
            src = saved / key
            baseline.file_map(src, old["project"], "archived inputs")
            for name in old["project"]:
                out = d / name
                out.parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(src / name, out)
    baseline.file_map(d, old["project"], "replay inputs")
    stamp = d / ".ss/alpha-build.json"
    if not stamp.exists():
        baseline.command(d, "build")
        check = baseline.command(d, "verify")
        c.write_new(stamp, dict(elf=check["elf_sha256"], checked=c.now()))
    row, extra, tools, built = bd.inspect(d)
    require(row["elf"] == c.read(stamp)["elf"] and row["project"] == old["project"] and built == sdk
            and tools == ref["tools"][row["source"]["toolchain"]], "SDK, toolchain or input drift " + key)
    eq = [k for k in ("elf", "mode", "config", "image") if row[k] != old[k]]
    eq.extend(k for k in ("bin", "hex", "rates", "theorems", "name") if extra[k] != ref["extra"][key][k])
    print("BUILT", key, ",".join(eq) if eq else "same", row["elf"][:12], flush=True)


def build_set(saved, dest, workers):
    require(saved.is_dir() and saved != dest and 1 <= workers <= 4, "separate archived inputs required")
    ref = reference()
    sdk = lineage.current()
    failures = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        order = sorted(ref["runs"], key=lambda k: (k.split("-", 1)[1], k))
        jobs = {pool.submit(rebuild, key, ref, saved, dest, sdk): key for key in order}
        for job in as_completed(jobs):
            try:
                job.result()
            except Exception as exc:
                failures.append(jobs[job])
                print("ERROR", jobs[job], str(exc)[-520:], flush=True)
    require(not failures, "failed " + " ".join(failures))
    print("PASS", len(jobs), "target artifacts checked. Hardware reuse requires separate comparison.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("projects", type=Path, help="archived project folders from the device revision")
    parser.add_argument("dest", type=Path, help="new build tree")
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    build_set(args.projects.resolve(), args.dest.resolve(), args.jobs)
