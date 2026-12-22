"""Replay current finite dispatch records against the unmodified SS.Trace checker.
No probes, firmware changes or estimates for unobserved dispatches.
"""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import tomllib

import protection_runs as pr
from physical import PUBLIC, clock_bench, digest, prepare, require
import trace_certificates as tc

ARCHIVE = PUBLIC / "accounts-current.json"
RESULTS = PUBLIC / "accounts-device.json"
PREVIOUS = "064a9c87a7c7508ba3925fa862e7da8ec6d7705c9ffa3347e03b084c1a3c8d66"
SOURCES = (*tc.SOURCES, "tests/acceptance/accounts.py", "tests/acceptance/protection_runs.py",
           "tests/acceptance/physical.py", "tests/hardware/clock_bench.py")
CASES = (*pr.CLOCKS, "lock_trace", "io_trace", "adc_trace")


def config(key, row):
    board, case = key.split("-", 1)
    with tempfile.TemporaryDirectory(prefix="ss-profile-") as tmp:
        root = Path(tmp).resolve()
        d = (clock_bench.project(board, "quota", case == "quota-pll", root)
             if case in pr.CLOCKS else prepare.prepare(board, case, root))
        system = d / "system.toml"
        require(digest(system) == row["source"]["project"][system.name], "system mismatch")
        return tomllib.loads(system.read_text("utf8"))


def project(key, row):
    """Emit two complete projections per dispatch, in recorded order, for one measured prefix."""
    cfg, trace = config(key, row), row["observation"]["trace"]
    tasks = [(i, t) for i, a in enumerate(cfg["apps"]) for t in a["threads"]]
    frame = cfg["kernel"]["frame_ticks"]
    unit, remainder = divmod(row["rates"]["budget_hz"], cfg["kernel"]["tick_hz"])
    require(unit > 0 and not remainder and unit == trace["header"][3] == row["image"]["timer"]["unit_counts"]
            and frame > 0 and len(trace["rows"]) == 512
            and all(obj["replenish_ticks"] == frame for obj in cfg["apps"] + [t for _, t in tasks]),
            "invalid clock or release schedule")
    streams, totals, budgets = defaultdict(list), Counter(), {}
    previous = -1
    for tick, bits, start, stop, grant, frac, shared, cumulative in trace["rows"]:
        tid, owner, _, event = bits.to_bytes(4, "little")
        require(tick >= previous and tid < len(tasks) and tasks[tid][0] == owner and event < 4,
                "invalid dispatch order or ownership")
        previous = tick
        totals[owner] += (stop - start) % (2**32)
        require(totals[owner] % (2**32) == cumulative, "invalid charge")
        for who, obj, carried, expired in ((f"a{owner}", cfg["apps"][owner], shared, event >> 1),
                                           (f"t{tid}", tasks[tid][1], frac, event & 1)):
            label = f"{who}_{tick // frame}"
            budgets[label] = obj["budget_ticks"]
            streams[label].append([start, stop, grant, carried, expired])
    summary = trace["summary"]
    limit = summary["observed_peak_excess"] if key.split("-", 1)[1] in pr.CLOCKS else 0
    require(0 <= 2 * limit < unit and sum(map(len, streams.values())) == 1024
            and [totals[i] for i in range(len(cfg["apps"]))] == summary.get("app_counts", summary.get("charged")),
            "incomplete projection or wrong reported excess")
    return unit, limit, [(name, budgets[name], streams[name]) for name in sorted(streams)]


def certificate(key, row, folder):
    unit, excess, streams = project(key, row)
    trace = row["observation"]["trace"]
    names, lines, costs = [], [tc.HEADER], Counter()
    peak = 0
    for label, ticks, data in streams:
        name = "measured_" + key.replace("-", "_") + "_" + label
        total = sum((v[1] - v[0]) % (2**32) for v in data)
        costs[label[0]] += total
        peak = max(peak, total - ticks * unit)
        names.append(name)
        lines += [f"theorem {name} : certified {unit} {excess} {ticks} {total} {tc.data_text(data)} :=",
                  "  certify _ _ _ _ _ (by decide) (by decide +kernel)", "#print axioms " + name]
    require(peak == excess and costs["a"] == costs["t"], "account totals")
    body = "\n".join(lines) + "\n"
    if folder:
        path = folder / (key.replace("-", "_") + ".lean")
        path.write_text(body, encoding="utf8", newline="\n")
        require(tc.axioms(tc.lean(folder, str(path))) == names, "missing theorem " + key)
    return dict(status="PASS", rows=len(trace["rows"]), trace=trace["sha256"], elf=row["program"]["elf"],
                unit=unit, peak_counts=peak, counter_hz=row["rates"]["budget_hz"], charged_counts=costs["a"],
                thread_periods=sum(tag.startswith("t") for tag, _, _ in streams), terms=len(names),
                projection=tc.identity(streams), proof_source=sha256(body.encode()).hexdigest())


def execute(folder, recorded=None, *, reuse=False):
    rows, incidents = pr.inputs()
    require(pr.check(rows, incidents) == 7680, "unexpected trace coverage")
    if folder:
        version = tc.lean(folder, "--version").strip()
        tc.library(folder)
        controls = tc.controls(folder)
    else:
        version, controls = recorded["lean"], 15
    require("version 4.19.0," in version and controls == 15, "checker identity")
    result = dict(schema="ssrtos-accounts-v1", lean=version, sources=tc.describe(SOURCES), axioms=list(tc.AXIOMS),
                  hardware_bound="UNKNOWN", machine_proof="UNKNOWN", negative_controls=controls, runs={})
    # Reuse a theorem only if its exact statement, generated proof, observations,
    # clock, ELF, checker library, accepted axioms and Lean version still match.
    original = json.loads(ARCHIVE.read_bytes())
    require(tc.identity(original) == PREVIOUS and all(result[k] == original[k]
            for k in ("lean", "axioms", "negative_controls", "hardware_bound", "machine_proof")),
            "different proof baseline")
    for name, sha in original["sources"].items():
        if name not in ("tests/acceptance/accounts.py", "tests/acceptance/protection_runs.py"):
            require(result["sources"][name] == sha, "different proof dependency " + name)
    same = []
    for key in (b + "-" + t for b in pr.BOARDS for t in CASES):
        meta = certificate(key, rows[key], None)
        identical = meta == original["runs"][key]
        if identical:
            same.append(key)
        if folder and not (reuse and identical):
            require(certificate(key, rows[key], folder) == meta, "changed theorem generation")
            print("PASS", key, meta["terms"], "projections", flush=True)
        result["runs"][key] = meta
    result.update(baseline=PREVIOUS, unchanged=sorted(same))
    require(original["runs"].keys() - set(same) == {b + "-adc_trace" for b in pr.BOARDS}
            | {"f407ve-io_trace"}, "unexpected proof delta")
    if recorded is not None:
        require(result == recorded, "archive inputs or proof record changed")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="compare proof inputs only, no Lean execution")
    mode.add_argument("--prove", action="store_true", help="run Lean and compare with the archive")
    mode.add_argument("--save", type=Path, help="run Lean and write to a new file")
    parser.add_argument("--reuse", action="store_true", help="run Lean only for changed observations")
    args = parser.parse_args()
    if args.reuse and args.check:
        parser.error("--check is offline and cannot run Lean")
    if not __debug__ or (args.save and args.save.exists()):
        parser.error("enable assertions and use new outputs")
    record = None if args.save else json.loads(RESULTS.read_bytes())
    if args.check:
        result = execute(None, record)
    else:
        with tempfile.TemporaryDirectory(prefix="ss-accounts-") as tmp:
            result = execute(Path(tmp).resolve(), record, reuse=args.reuse)
    if args.save:
        with args.save.open("x", encoding="utf8", newline="\n") as file:
            json.dump(result, file, sort_keys=True, indent=2)
            file.write("\n")
    metrics = {key: sum(item[key] for item in result["runs"].values()) for key in ("rows", "terms", "thread_periods")}
    print("PASS input reconstruction" if args.check else "PASS Lean finite observations", metrics,
          "unchanged", len(result["unchanged"]), "executed", 0 if args.check else
          len(result["runs"]) - (len(result["unchanged"]) if args.reuse else 0))


if __name__ == "__main__":
    main()
