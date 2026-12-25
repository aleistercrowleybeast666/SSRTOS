"""Replay separate Protected intervals. Count-only diagnostics never override night.validate."""
import argparse
from copy import deepcopy
import json
from pathlib import Path

import alpha_support as c
from alpha_support import require
import night
import soak_can

BOARDS = {"F4-A": "f407ve", "F4-B": "f407ve", "F4-C": "f407ve", "H7": "h743zi"}
COUNTS = "rounds pulses faults budgets restarts log_overwrites".split()
PEAKS = "start_late job_peak max_recovery".split()
STACKS = "worker_free supervisor_free".split()
PILOT = c.RECORDS / "soak-pilot.json"
ERRORS = {"RuntimeError", "ValueError", "OSError", "TimeoutExpired", "CalledProcessError", "PermissionError"}


def attach(folder):
    """Preserve every acquired point in acquisition order. Do not fill gaps or select retries."""
    item = c.read(folder / "interval.json")
    label, board = item["instance"], item["profile"]
    log = [json.loads(line) for line in (folder / "events.jsonl").read_text("utf8").splitlines()]
    require(label == folder.name and all(r["board"] == label for r in log)
            and log[0]["phase"] in {"program", "installed"} and log[0]["sample"] == item["programs"][board]
            and log[-1]["phase"] in {"replay", "complete"}, "missing journal or wrong instance")
    i, j = 1, len(log) - 1
    while i < j and log[i]["phase"] == "halt":
        i += 1
    while j > i and log[j-1]["phase"] == "halt":
        j -= 1
    require(1 < i < j < len(log)-1 and all(r["phase"] == "live" for r in log[i:j])
            and log[i-1]["sample"] == item["start"][board] and log[-2]["sample"] == item["finish"][board]
            and [r["sample"] for r in log[i:j]] == item["samples"][board], "journal differs from interval")
    if item["before"]:
        require([r["sample"] for r in log[1:i] if r["sample"]["commanded_reset"]] == [item["before"][board]],
                "different reset history")
    return dict(interval=item, terminal=log[-1], journal=c.identity(log),
                extra_stops=[r["sample"] for r in log[1:i-1]+log[j:-2]
                             if r["sample"] != item["before"].get(board)])


def charge(job):
    return job["counts_low"] + (job["counts_high"] << 32)


def ordered(old, new):
    require(all(old[k] <= new[k] for k in COUNTS + PEAKS)
            and all(old[k] >= new[k] for k in STACKS)
            and old["first_recovery"] == new["first_recovery"] and charge(old) <= charge(new),
            "mixed workload counters regressed")
    require(old["rounds"] != new["rounds"] or old == new, "different reports for one publication")


def bounds(item, label, seconds, period):
    b = BOARDS[label]
    names = ("start", "finish", "programs", "samples", "bindings")
    require(item["schema"] == "ssrtos-monitor-2" and item["instance"] == label and item["profile"] == b
            and all(set(item[k]) == {b} for k in names)
            and item.get("duplex") == (label if label in soak_can.ROLES else None)
            and (item["seconds"], item["period"]) == (seconds, period)
            and seconds*1000 <= item["elapsed_ms"] < (seconds+period)*1000, "site or interval mismatch")
    start, finish = item["start"][b], item["finish"][b]
    require(start["ledger"] == finish["ledger"] and not start["commanded_reset"]
            and not finish["commanded_reset"] and item["programs"][b]["instance"] == label,
            "reset or swapped instance")
    a, z = (night.validate_stop(b, state) for state in (start, finish))
    return start, finish, a, z


def observations(points, start, a, spacing):
    """Validate each submitted group without making any duration or final-state claim."""
    hz = a["count_hz"]
    previous = a
    utc, elapsed = c.replay.utc(start["utc"]), -1
    gaps, valid = [], []
    for index, group in enumerate(points):
        now, stamp = c.replay.utc(group["utc"]), group["elapsed_ms"]
        require(group["index"] == index and utc < now and elapsed < stamp
                and index*spacing*1000 <= stamp < (index+1)*spacing*1000, "point timing")
        utc, elapsed = now, stamp
        if "error" in group:
            require(set(group) == {"error", "index", "utc", "elapsed_ms"} and group["error"] in ERRORS,
                    "unreviewed transport error")
            gaps.append(dict(index=index, reason=group["error"], utc=group["utc"]))
            continue
        n, rejected = group["valid"], group["rejected"]
        require(type(n) is type(rejected) is int and 0 <= n <= 64 and n + rejected == 64
                and (rejected > 0) == ("example_rejected" in group) and c.replay.digest(group["digest"])
                and type(group["unit_matches"]) is int and 2 <= group["unit_matches"] <= 64, "incomplete capture")
        if n < 2:
            gaps.append(dict(index=index, reason="too few packets", utc=group["utc"]))
        if n:
            require(group["regression"] is False, "incomplete or non-monotone group")
            for key in ("first", "last"):
                packet = group[key]
                require(packet[:3] == start["ledger"][:3], "different boot")
                job = night.parse(packet[3:], hz)
                ordered(previous, job)
                previous = job
            if n >= 2:
                require(group["first"][6] < group["last"][6], "one publication only")
                valid.append(group)
    return previous, utc, gaps, valid


def packets(points, start, finish, a, z, duration, spacing):
    require(len(points) == (duration + spacing - 1) // spacing, "missing points")
    previous, utc, gaps, valid = observations(points, start, a, spacing)
    ordered(previous, z)
    end = c.replay.utc(finish["utc"])
    require(utc < end and (end-c.replay.utc(start["utc"])).total_seconds() >= duration-1
            and len(valid) >= 2, "invalid endpoint")
    return gaps, valid


def original(item):
    try:
        night.validate(item)
    except ValueError as exc:
        # Only documented failures may get a *diagnostic* report. No exceptions to PASS.
        require(str(exc) in {"identity observation gap", "insufficient progress", "telemetry gap"},
                "invalid or failed original interval: " + str(exc))
        return "UNKNOWN", str(exc)
    return "PASS", None


def analyze(data, label, seconds, period):
    item, term = data["interval"], data["terminal"]
    status, why = original(item)
    require(c.replay.digest(data["journal"]) and term["board"] == label and
            ((term["phase"] == "complete" and term.get("result") == status == "PASS" and not why)
             or (term["phase"] == "replay" and status == "UNKNOWN" and term.get("error") == why)),
            "verdict differs from acquisition")
    start, finish, a, z = bounds(item, label, seconds, period)
    require(c.replay.utc(term["utc"]) >= c.replay.utc(finish["utc"]), "early verdict")
    points = item["samples"][item["profile"]]
    gaps, valid = packets(points, start, finish, a, z, seconds, period)
    n = z["rounds"]-a["rounds"]
    threshold = ((seconds-1)*500+39)//40
    require(status != "PASS" or (n >= threshold and not gaps), "unearned continuity")
    first, last = valid[0], valid[-1]
    span = last["elapsed_ms"]-first["elapsed_ms"]
    advance = 80*(last["last"][6]-first["last"][6])
    diffs = [v["elapsed_ms"]-u["elapsed_ms"] for u, v in zip(valid, valid[1:])]
    require(n > 0 and span > 0 and advance > 0, "no measurable progress")
    return dict(status=status, reason=why, profile=item["profile"], record=c.identity(data),
                elf=item["programs"][item["profile"]]["elf"], begin=start["utc"], end=finish["utc"],
                host_ms=item["elapsed_ms"], threshold_rounds=threshold, reached=n >= threshold,
                nominal_frame_ms=80, round_deficit=max(0, threshold-n),
                first_round=a["rounds"], final_round=z["rounds"],
                delta={k: z[k]-a[k] for k in COUNTS}, boot=start["ledger"][1],
                flags=hex(start["ledger"][3]), commanded_before=bool(item["before"]),
                lifetime_ticks={k:z[k] for k in PEAKS+["first_recovery", "last_recovery"]},
                missed=z["missed"], stack_free_bytes={k:z[k] for k in STACKS},
                counter_hz=z["count_hz"], svc_peak_counts=z["syscall_peak"],
                supervisor_counts=charge(z)-charge(a), group_count=len(points), usable=len(valid),
                good=sum(g.get("valid", 0) for g in points), rejected=sum(g.get("rejected", 0) for g in points),
                max_usable_spacing_ms=max(diffs), gaps=gaps,
                observed_span_ms=span, nominal_work_ms=advance,
                relative_ppm=round((advance-span)*1_000_000/span))


def replay(rows, pilot=False):
    wanted, times = (set(soak_can.ROLES), (135, 30)) if pilot else (set(BOARDS), (43_200, 300))
    require(rows.keys() == wanted, "incomplete or duplicate boards")
    cpu = {label: analyze(data, label, *times) for label, data in rows.items()}
    can = soak_can.pair({k: v["interval"] for k, v in rows.items()})
    return dict(cpu=cpu, can=can)


def controls(pilot):
    """Corrupt a copy, never append synthetic points to observed data."""
    label, board = "F4-A", "f407ve"
    count = 0

    def mutate(path, value):
        copy = deepcopy(pilot)
        node = copy[label]
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = value
        return copy

    def reject(path, value, bus=False):
        nonlocal count
        copy = mutate(path, value)
        try:
            if bus:
                soak_can.pair({n: v["interval"] for n, v in copy.items()})
            else:
                analyze(copy[label], label, 135, 30)
        except ValueError:
            count += 1
            return
        raise AssertionError("accepted " + str(path))

    main = ["interval"]
    last, start = (main + [k, board] for k in ("finish", "start"))
    live = main + ["samples", board, 2]
    for path, value in [
            (["terminal", "result"], "UNKNOWN"), (["journal"], "missing"),
            (main+["instance"], "F4-B"), (main+["elapsed_ms"], 134999),
            (main+["period"], 25), (main+["seconds"], 134), (main+["duplex"], "F4-B"),
            (main+["programs", board, "verified"], False), (main+["bindings", board, "elf"], "f"*64),
            (start+["commanded_reset"], True), (last+["matched_elf"], False),
            (last+["ledger", 1], 7), (last+["cfsr"], 1), (last+["systick_load"], 0),
            (live+["index"], 1), (live+["elapsed_ms"], 59000), (live+["valid"], 1),
            (live+["unit_matches"], 0), (live+["regression"], True), (live+["digest"], "absent"),
            (live+["last", 1], 7), (live+["last", 6], 1), (live+["first", 37], 0)]:
        reject(path, value)
    for name in ("failure", "budgets", "restarts", "faults", "missed", "worker_free",
                 "start_late", "kind", "fault_generation", "checksum"):
        reject(last+["job", night.FIELDS.index(name)], 0xffffffff)
    for path, value in [
            (last+["can_btr"], 0), (start+["duplex", 17], 0), (live+["can", "total"], 62),
            (live+["can", "digest"], "absent"), (live+["can", "last", 0], 0),
            (live+["can", "last", 3], 0), (live+["can", "last", 6], 0),
            (live+["can", "last", 7], 1), (live+["can", "last", 9], 3),
            (live+["can", "last", 12], 42), (live+["can", "last", 15], 2)]:
        reject(path, value, True)
    point = pilot[label]["interval"]["samples"][board][2]
    error = {k: point[k] for k in ("utc", "elapsed_ms", "index")}
    error["error"] = "RuntimeError"
    reject(live, error)
    gap = mutate(live, error)[label]
    gap["terminal"] = dict(phase="replay", board=label, error="identity observation gap",
                           utc=gap["terminal"]["utc"])
    observed = analyze(gap, label, 135, 30)
    require(observed["status"] == "UNKNOWN" and observed["usable"] == 4
            and [row["index"] for row in observed["gaps"]] == [2], "filled telemetry gap")
    print("PASS", count, "rejected changes and one explicitly incomplete interval")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--negative", action="store_true")
    parser.add_argument("--site", choices=BOARDS)
    parser.add_argument("--directory", type=Path, help="completed monitor directory for the named site")
    args = parser.parse_args()
    require(bool(args.site) == bool(args.directory), "specify site and directory together")
    runs = c.read(PILOT)
    require(c.identity(runs) == "05db853fed199f9c3c35dc9859c78afcd5a69879949e5252d10fdb271f46213e",
            "pilot records changed")
    results = replay(runs, pilot=True)
    require(all(r["status"] == "PASS" for r in results["cpu"].values())
            and all(r["interior"]["no_observed_loss"] for r in results["can"].values()), "pilot failure")
    print("PASS two independent 135 s intervals and overlapping CAN counters")
    if args.negative:
        controls(runs)
    if args.site:
        single = analyze(attach(args.directory), args.site, 43_200, 300)
        print(json.dumps(single, indent=2))
        if single["status"] != "PASS":
            raise SystemExit(2)
