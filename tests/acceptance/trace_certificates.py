"""Check Lean certificates over the current SSBT1 observations. No firmware or board action."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from baseline import DEFAULT, ROOT, check, identity, reference
from replay import plan, read, require

HERE = Path(__file__).resolve().parent
SCHEMA = "ssrtos-ssbt1-projection-v1"
RESULTS = DEFAULT.parent / "trace_certificates.json"
CASES = ("quota", "lock_trace", "io_trace", "adc_trace")
KEYS = tuple(b + "-" + c for b in ("f407ve", "g474rc", "h743zi") for c in CASES)
PROOFS = ("proof/SSMeter.lean", "tests/acceptance/SSTrace.lean")
SOURCES = (*PROOFS, "tests/acceptance/trace_certificates.py", "tests/hardware/quota.py",
           "tests/hardware/interval_trace.py", "tests/acceptance/baseline.py", "tests/acceptance/replay.py")
AXIOMS = ("propext", "Quot.sound")
HEADER = """import SSTrace
open SS.Trace
set_option maxRecDepth 16384
set_option maxHeartbeats 5000000
"""


def project(key, trace):
    hw, cfg = plan(*key.split("-", 1))
    apps = cfg["apps"]
    threads = [(a, task) for a, app in enumerate(apps) for task in app["threads"]]
    frame = cfg["kernel"]["frame_ticks"]
    unit, remainder = divmod(hw["cpu_hz"], cfg["kernel"]["tick_hz"])
    rows = trace["rows"]
    require(unit > 0 and not remainder and frame > 0 and trace["header"][3] == unit
            and len(rows) == 512 and all(obj["replenish_ticks"] == frame
                                        for obj in apps + [task for _, task in threads]),
            "expected synchronous SSBT1 profiles")
    streams = defaultdict(list)
    budgets = {}
    sums = Counter()
    last = -1
    for tick, bits, start, stop, grant, frac, shared, total in rows:
        require(tick >= last, "nonmonotonic release")
        last = tick
        tid, owner, _, event = bits.to_bytes(4, "little")
        require(threads[tid][0] == owner and event < 4, "invalid projection")
        index = tick // frame
        cost = (stop - start) % (2**32)
        sums[owner] += cost
        require(sums[owner] % (2**32) == total, "invalid cumulative charge")
        for name, number, item, carry, flag in (
                ("a", owner, apps[owner], shared, event >> 1), ("t", tid, threads[tid][1], frac, event & 1)):
            tag = f"{name}{number}_{index}"
            budgets[tag] = item["budget_ticks"]
            streams[tag].append([start, stop, grant, carry, flag])
    require(sum(map(len, streams.values())) == 2 * len(rows), "incomplete projection")
    summary = trace["summary"]
    require([sums[i] for i in range(len(apps))] == summary.get("app_counts", summary.get("charged")),
            "different app meter totals")
    bound = summary["observed_peak_excess"] if key.endswith("-quota") else 0
    require(0 <= 2 * bound < unit, "observation does not meet the half-tick test")
    return unit, bound, [(name, budgets[name], streams[name]) for name in sorted(streams)]


def data_text(rows):
    return "[" + ",".join("⟨" + ",".join(str(v) for v in row) + "⟩" for row in rows) + "]"


def certificate(key, trace):
    unit, delta, streams = project(key, trace)
    names, lines = [], [HEADER]
    costs = Counter()
    peak = 0
    for tag, ticks, rows in streams:
        label = "e_" + key.replace("-", "_") + "_" + tag
        spent = sum((r[1] - r[0]) % 4294967296 for r in rows)
        peak = max(peak, spent - ticks * unit)
        costs[tag[0]] += spent
        names.append(label)
        lines.extend([f"theorem {label} : certified {unit} {delta} {ticks} {spent} {data_text(rows)} :=",
                      "  certify _ _ _ _ _ (by decide) (by decide +kernel)", "#print axioms " + label])
    require(peak == delta and costs["a"] == costs["t"], "projection peak or conservation mismatch")
    body = "\n".join(lines) + "\n"
    meta = dict(unit=unit, excess=delta, terms=len(names), thread_periods=sum(k.startswith("t") for k, _, _ in streams),
                rows=len(trace["rows"]), charged_counts=costs["a"], projection=identity(streams),
                proof_source=sha256(body.encode()).hexdigest(), trace=trace["sha256"])
    return names, body, meta


def lean(folder, *args, timeout=240):
    env = dict(os.environ, LEAN_PATH=str(folder), LEAN_NUM_THREADS="2")
    result = subprocess.run(["lean", "-j2", "-DwarningAsError=true", *args], capture_output=True,
                            cwd=folder, env=env, timeout=timeout)
    text = (result.stdout + result.stderr).decode("utf-8", "replace").replace("\r\n", "\n")
    if result.returncode or "sorryAx" in text or "ofReduceBool" in text:
        raise ValueError("Lean check failed\n" + text[-1500:])
    return text


def axioms(output):
    records = re.findall(r"'([^']+)' depends on axioms:\s*\[(.*?)\]", output)
    for name, values in records:
        require(tuple(v.strip() for v in values.split(",")) == AXIOMS, "different axioms " + name)
    return [name for name, _ in records]


def library(folder):
    for filename in PROOFS:
        src = ROOT / filename
        text = lean(folder, "--root=" + str(src.parent), "-o", str(folder / (src.stem + ".olean")), str(src))
        if src.name == "SSTrace.lean":
            require(axioms(text) == ["SS.Trace.checkSpec", "SS.Trace.certify"], "incomplete trace proof")


def check_case(folder, name, witness):
    names, body, metadata = certificate(name, witness)
    file = folder / (name.replace("-", "_") + ".lean")
    file.write_text(body, encoding="utf-8", newline="\n")
    out = lean(folder, str(file))
    seen = axioms(out)
    require(len(seen) == len(names) and set(seen) == set(names), "missing theorem " + name)
    return metadata


def controls(folder):
    # Unit 100, one period with 100 counts and at most 3 counts excess.
    # First slice crosses the counter wrap and the second exhausts the account.
    good = [[4294967292, 8, 100, 12, 0], [20, 111, 88, 3, 1]]
    mutations = []
    for row, col, value in ((0, 0, 8), (0, 2, 0), (0, 2, 101), (0, 3, 13), (0, 4, 1),
                            (1, 2, 89), (1, 3, 0), (1, 4, 0), (1, 0, 2**32 + 20),
                            (1, 1, 2**32 + 111), (0, 0, 2147483656)):
        bad = [r.copy() for r in good]
        bad[row][col] = value
        mutations.append((3, 103, bad))
    mutations.extend([(2, 103, good), (3, 102, good), (3, 103, good[::-1]),
                      (3, 104, good + [[140, 141, 1, 4, 1]])])
    lines = [HEADER, f"example : certified 100 3 1 103 {data_text(good)} :=",
             "  certify _ _ _ _ _ (by decide) (by decide +kernel)"]
    for delta, total, data in mutations:
        lines.append(f"example : check 100 {delta} 100 {total} 0 {data_text(data)} = false := by decide +kernel")
    source = folder / "Controls.lean"
    source.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    require(not lean(folder, str(source)).strip(), "unexpected output in controls")
    return len(mutations)


def inputs():
    data = read(DEFAULT)
    history = reference()
    matches = check(data, history)
    result = {}
    for name in KEYS:
        kind, stage = matches[name]
        require(kind == "same_inputs", "need an exact matching trace " + name)
        row = history[stage, name]
        result[name] = (stage, row["program"]["elf"], row["observation"]["trace"])
    return result


def describe(source):
    return {name: sha256((ROOT / name).read_bytes()).hexdigest() for name in source}


def review(data, traces):
    require(data["schema"] == SCHEMA and data["sources"] == describe(SOURCES)
            and data["axioms"] == list(AXIOMS) and data["hardware_bound"] == "UNKNOWN"
            and data["machine_proof"] == "UNKNOWN" and data["negative_controls"] == 15
            and set(data["runs"]) == set(KEYS) and "4.19.0" in data["lean"], "trace review mismatch")
    for name in KEYS:
        stage, elf, trace = traces[name]
        metadata = certificate(name, trace)[2]
        require(data["runs"][name] == dict(stage=stage, elf=elf, status="PASS", **metadata),
                "different trace proof inputs " + name)
    return dict(traces=len(traces), rows=sum(item["rows"] for item in data["runs"].values()),
                proofs=sum(item["terms"] for item in data["runs"].values()),
                threads=sum(item["thread_periods"] for item in data["runs"].values()))


def prove(traces, folder):
    version = lean(folder, "--version").strip()
    require("version 4.19.0," in version, "use the pinned version in proof/lean-toolchain")
    library(folder)
    record = dict(schema=SCHEMA, lean=version, sources=describe(SOURCES), axioms=list(AXIOMS),
                  hardware_bound="UNKNOWN", machine_proof="UNKNOWN", negative_controls=controls(folder), runs={})
    for key, (stage, elf, trace) in traces.items():
        detail = check_case(folder, key, trace)
        print("PASS", key, detail["terms"], "periods,", detail["rows"], "rows", flush=True)
        record["runs"][key] = dict(stage=stage, elf=elf, status="PASS", **detail)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="reconstruct and compare inputs, no Lean execution")
    parser.add_argument("--save", type=Path, help="run Lean and save results to a new file")
    parser.add_argument("--work", type=Path, help="retain Lean sources and objects in a new directory")
    opts = parser.parse_args()
    if not __debug__ or (opts.check and (opts.save or opts.work)) or (opts.save and opts.save.exists()):
        parser.error("enable assertions and choose fresh outputs only when proving")
    traces = inputs()
    if opts.check:
        result = read(RESULTS)
    elif opts.work:
        folder = opts.work.resolve()
        folder.mkdir(parents=True)
        result = prove(traces, folder)
    else:
        with tempfile.TemporaryDirectory(prefix="ss-traces-") as tmp:
            result = prove(traces, Path(tmp))
    details = review(result, traces)
    if opts.save:
        with opts.save.open("x", encoding="utf8", newline="\n") as out:
            json.dump(result, out, indent=2, sort_keys=True)
            out.write("\n")
    elif not opts.check:
        require(result == read(RESULTS), "different tool, trace or inputs")
    print("PASS input reconstruction" if opts.check else "PASS Lean projection certificates", details)


if __name__ == "__main__":
    main()
