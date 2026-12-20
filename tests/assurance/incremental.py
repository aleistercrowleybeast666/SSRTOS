"""Replay application-substitution obligations and a cross-task timing counterexample."""
import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
import tomllib
from pathlib import Path
from common import ROOT, RESULTS, LOCAL, fingerprints, require, run, save, sha
from proofs import decode

PROGRAM = ROOT / "examples/realtime"
MODEL = ROOT / "tests/assurance/Incremental.lean"
CLI = ROOT / "target/debug" / ("ss.exe" if os.name == "nt" else "ss")


def costs():
    data = tomllib.loads((PROGRAM/"system.toml").read_text(encoding="utf-8"))
    kernel, app = data["kernel"], data["apps"][0]
    frame = kernel["frame_ticks"]
    windows = [(w["start_ticks"],w["start_ticks"] + w["length_ticks"]) for w in data["windows"]]
    require(windows == [(0,8),(18,28),(35,39)] and all(w["app"] == app["name"] for w in data["windows"]),
            "window specification")
    require(len(data["apps"]) == 1 and frame == app["replenish_ticks"] == 40 and kernel["tick_hz"] == 500
            and (app["budget_ticks"], app["max_block_ticks"]) == (16,1)
            and kernel["irq_bound_ticks"] == kernel["overhead_ticks"] == 1, "envelope drift")
    keys = ["entry","priority","period_ticks","replenish_ticks","deadline_ticks","budget_ticks","wcet_ticks"]
    require([tuple(thread[k] for k in keys) for thread in app["threads"]] ==
            [("Sample_Run",2,40,40,30,6,3),("Adjust_Run",4,40,40,32,8,6)], "task drift")
    slots = {tick for a,b in windows for tick in range(a,b)}
    lower = []
    for t, witness in zip(app["threads"], (28,8), strict=True):
        totals = [sum((x % frame) in slots for x in range(p,p+t["deadline_ticks"])) for p in range(frame)]
        require(totals[witness] == min(totals), "witness not minimal")
        lower.append(min(totals))
    require(lower == [12,14], "supply changed")
    return lower


def prove(gross):
    run("lake", "build", "SSRealtime", cwd=ROOT/"proof", timeout=300)
    text = MODEL.read_text(encoding="utf-8")
    names = re.findall(r"^theorem (\w+)", text, re.M)
    require(len(names) == 10 and sorted(names) == sorted(re.findall(r"^#print axioms (\w+)", text,re.M)),
            "ambiguous theorem ledger")
    output = run("lake","env","lean","-DwarningAsError=true","--run",MODEL,cwd=ROOT/"proof")
    facts = decode(output, ["SS.Incremental."+n for n in names])
    grid = {}
    for x, y, high, low in re.findall(r"^GRID (\d+) (\d+) (true|false) (true|false)$", output, re.M):
        pair = int(x),int(y)
        require(pair not in grid, "duplicate cost pair")
        grid[pair] = (high == "true", low == "true")
    # Every pair meets the stated thread and app budgets. Reserve 2*(IRQ+OS)
    # over up to two touched frames, plus one blocking tick.
    oracle = {(x,y):(x+5 <= gross[0],x+y+5 <= gross[1]) for x in range(1,7) for y in range(1,9)}
    require(grid == oracle, "Lean and independent phase enumeration disagree")
    return facts,grid


def check_cli(project, code=None, strict=False, replay=False):
    args = [CLI,"realtime",project,"--json","--require-latency"]
    if strict:
        args.append("--strict")
    if replay:
        args.append("--check")
    command = subprocess.run(args, cwd=ROOT, capture_output=True, env=dict(os.environ,SSRTOS_SDK=str(ROOT)),
                             timeout=150)
    message = json.loads(command.stdout)
    if code:
        require(command.returncode and not message["ok"] and message["code"] == code,
                "unexpected realtime rejection")
        return message["code"]
    require(command.returncode == 0 and message["ok"], "unexpected CLI failure")
    report = message["data"]
    require(not report["verified_protected"] and not report["hardware_time_proven"]
            and not report["implementation_proven"] and report["gross_shortfall_witnesses"] == 0,
            "unsupported claim")
    return report


def compare(project, grid):
    for name in ("system.toml","hardware.toml","control.c"):
        shutil.copyfile(PROGRAM/name,project/name)
    system = project/"system.toml"
    original = system.read_text(encoding="utf-8")
    results = []
    for x,y in ((4,6),(4,5)):
        changed = original.replace("wcet_ticks = 3",f"wcet_ticks = {x}").replace(
            "wcet_ticks = 6",f"wcet_ticks = {y}")
        system.write_text(changed,encoding="utf-8",newline="\n")
        stale = check_cli(project,code="SS426",replay=True) if results else None
        report = check_cli(project, strict=y==5)
        rows = report["timing"]["rows"]
        verdict = tuple(r["status"] == "conditional" for r in rows)
        require(verdict == grid[x,y] and report["deadline_certificates"] == sum(verdict)
                and [r["known_demand_ticks"] for r in rows] == [x+1,x+y+1]
                and [r["net_supply_if_stated_bounds_hold"] for r in rows] == [8,10]
                and report["status"] == rows[1]["status"] == ("conditional" if y==5 else "insufficient"),
                "CLI diverged from independent cost grid")
        if y == 6:
            strict = check_cli(project,code="SS427",strict=True,replay=True)
        else:
            require(check_cli(project,strict=True,replay=True) == report, "fresh replay mismatch")
            strict = "conditional"
        results.append({"declared_cost_ticks":[x,y], "system":sha(system.read_bytes()),
                        "demand":[r["known_demand_ticks"] for r in rows], "net_supply":[8,10],
                        "row_status":[r["status"] for r in rows], "strict_replay":strict,
                        "earlier_replay":stale, "model_inputs":report["inputs"],
                        "deadline_certificates":report["deadline_certificates"]})
        print("PASS", x,y,results[-1]["row_status"],"strict",strict,"stale",stale,flush=True)
    return results


def main(check):
    gross = costs()
    facts, grid = prove(gross)
    LOCAL.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=LOCAL,prefix="reuse-") as tmp:
        experiments = compare(Path(tmp),grid)
    prior = json.loads((RESULTS/"timing.json").read_bytes())["boards"]
    require(all(t["conditional_example"]["supply_ticks"]["Adjust_Run"]["demand"] == 10 for t in prior.values()),
            "wrong original example")
    save("incremental.json", {"scope":"conditional contract refinement and discrete demand, no binary credit",
         "inputs":fingerprints([MODEL,__file__,MODEL.parent/"proofs.py",PROGRAM/"system.toml",
                                PROGRAM/"hardware.toml",PROGRAM/"control.c","proof/SSRealtime.lean",
                                "tools/cli/src/realtime.rs","tools/cli/src/analysis.rs",RESULTS/"timing.json"]),
         "lean":run("lean","--version").strip(), "axioms":facts,
         "cost_pairs":len(grid), "both_conditional":sum(a and b for a,b in grid.values()),
         "only_high_conditional":sum(a and not b for a,b in grid.values()),
         "mutations":experiments, "automatic_credit":False, "costs_established":False,
         "hardware_deadline_miss_observed":False}, check)
    print("PASS 10 supplementary Lean theorems, 48 cost pairs, two public CLI changes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    main(parser.parse_args().check)
