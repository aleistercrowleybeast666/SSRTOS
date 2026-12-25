"""Reconstruct exact per-site journals. Never use a short observation to fill a long run."""
import argparse
from copy import deepcopy
import json
from pathlib import Path

import alpha_support as c
from alpha_support import require
import diagnostic
import four_soak as soak
import night

HISTORY = c.RECORDS / "soak-history.json"
PIN = "0118fe7ee71962e1ba63e439cd04870ffc2c5603b0687452e141cc3233719e11"
PRIOR = {
    "pilot01/F4-A": ("program", "RuntimeError"),
    "pilot01/H7": ("complete", "PASS"),
    "pilot02/F4-A": ("replay", "telemetry gap"),
    "pilot03/F4-B": ("complete", "PASS"),
    "pilot04/F4-A": ("replay", "missing or late checkpoint"),
    "pilot04/F4-B": ("reset", "RuntimeError"),
    "long1-H7/H7": ("program", "RuntimeError"),
    "long1-C/F4-C": ("program", "check interrupted program before retry"),
    "long2-C/F4-C": ("closed", "UNKNOWN"),
}
INTERNAL = ("programs", "start", "samples", "finish", "before")
STAGE = {"F4-A": "long1-AB", "F4-B": "long1-AB", "F4-C": "long3-C", "H7": "long2-H7"}


def read_log(folder):
    return [json.loads(line) for line in (folder / "events.jsonl").read_text("utf8").splitlines()]


def restore(entry):
    """Derive the interval only from a complete chronological log and its immutable envelope."""
    info, events = entry["meta"], entry["events"]
    require(c.identity(events) == entry["journal"] and not set(info).intersection(INTERNAL),
            "invalid journal or duplicated acquisition data")
    site = info["instance"]
    board = soak.BOARDS[site]
    require(info["profile"] == board and all(event["board"] == site for event in events)
            and events[0]["phase"] in {"program", "installed"} and events[-1]["phase"] in {"replay", "complete"},
            "wrong journal endpoint")
    start, end = 1, len(events)-1
    while start < end and events[start]["phase"] == "halt":
        start += 1
    while end > start and events[end-1]["phase"] == "halt":
        end -= 1
    require(1 < start < end < len(events)-1 and all(e["phase"] == "live" for e in events[start:end]),
            "missing continuous section")
    previous = [e["sample"] for e in events[1:start] if e["sample"]["commanded_reset"]]
    require(len(previous) <= 1 and not any(e["sample"]["commanded_reset"] for e in events[end:-1]),
            "multiple resets or reset after start")
    item = dict(info, programs={board: events[0]["sample"]}, start={board: events[start-1]["sample"]},
                samples={board: [e["sample"] for e in events[start:end]]},
                finish={board: events[-2]["sample"]}, before={board: previous[0]} if previous else {})
    require(c.identity(item) == entry["receipt"], "interval and events disagree")
    return dict(interval=item, terminal=events[-1], journal=entry["journal"],
                extra_stops=[e["sample"] for e in events[1:start-1]+events[end:-2] if e["sample"] not in previous])


def pack(folder):
    witnessed = soak.attach(folder)
    item = witnessed["interval"]
    entry = dict(meta={k: v for k, v in item.items() if k not in INTERNAL}, events=read_log(folder),
                 journal=witnessed["journal"], receipt=c.identity(item))
    require(restore(entry) == witnessed, "incomplete events")
    return entry


def capture_history(root):
    records = {}
    for key in PRIOR:
        where = root / key
        records[key] = pack(where) if (where / "interval.json").exists() else dict(events=read_log(where))
    return dict(schema="ssrtos-monitor-history-1", records=records, repair=c.read(root / "repairC3/program.json"))


def earlier(key, data):
    item = data["interval"]
    b = item["profile"]
    require((item["seconds"], item["period"]) == (50, 10) and item["elapsed_ms"] >= 50000,
            "wrong historical measurement")
    # This launch used the earlier SDK and predated per-group UID observations.
    # Verify the original launch condition; never apply its verdict to a later build.
    diagnostic.check_binding(b, item["bindings"][b], item["programs"][b], archived=True)
    a = item["start"][b]
    z = item["finish"][b]
    prior = item["before"][b]
    night.validate_stop(b, prior)
    points = item["samples"][b]
    require(len(points) == 5 and [p["index"] for p in points] == list(range(5))
            and prior["commanded_reset"] and prior["ledger"][1]+1 == a["ledger"][1]
            and night.boot(b, a["ledger"])["previous"] == prior["job"]
            and a["ledger"][3] & diagnostic.plan(b)["software"], "incorrect reset or sampling history")
    try:
        night.check_interval(b, a, points, z, 50)
    except ValueError as e:
        require(str(e) == "telemetry gap" and key == "pilot02/F4-A"
                and [(p["index"], p["error"]) for p in points if "error" in p] == [(3, "ValueError")],
                "unknown early rejection")
    else:
        require(key in ("pilot01/H7", "pilot03/F4-B"), "lost early rejection")


def checked_history(data):
    records = data["records"]
    require(data["schema"] == "ssrtos-monitor-history-1" and records.keys() == PRIOR.keys(),
            "missing diagnostic attempt")
    for key, (phase, result) in PRIOR.items():
        site = key.split("/")[1]
        entry = records[key]
        events = entry["events"]
        require(all(v["board"] == site for v in events) and events[-1]["phase"] == phase
                and events[-1].get("error", events[-1].get("result")) == result, "changed history " + key)
        if phase in {"complete", "replay"}:
            snap = restore(entry)
            if key == "pilot04/F4-A":
                item = snap["interval"]
                late = [p["index"] for p in item["samples"]["f407ve"]
                        if p["elapsed_ms"] >= 1000 * (p["index"] + 1) * item["period"]]
                require(late == [1], "no longer the late sample")
                try:
                    night.validate(item)
                except ValueError as exc:
                    require(str(exc) == result, "different reason for rejection")
                else:
                    raise ValueError("late checkpoint accepted")
            else:
                earlier(key, snap)
        elif phase == "closed":
            require([v["phase"] for v in events] == ["installed", "halt", "live", "closed"]
                    and events[2]["sample"]["valid"] == 0 and events[2]["sample"]["rejected"] == 64,
                    "invalid abandoned observation")
            night.validate_stop("f407ve", events[1]["sample"])
        elif phase == "reset":
            require([v["phase"] for v in events] == ["program", "halt", "reset"], "wrong reset attempt")
        else:
            require(len(events) == 1, "programming failure with coverage")
    old = records["long2-C/F4-C"]["events"][0]["sample"]
    repair = data["repair"]
    require(repair["reverified_after_interruption"] is True and repair["matched_prefix"] == [17890, 0, 0, 0]
            and old["checked_in_place"] is True and repair["verified"] is True
            and {k: v for k, v in repair.items() if k not in ("matched_prefix", "reverified_after_interruption")}
            == {k: v for k, v in old.items() if k != "checked_in_place"}, "unconfirmed C repair")
    return old


def load_history():
    require(c.digest(HISTORY) == PIN, "unreviewed diagnostic history")
    data = c.read(HISTORY)
    checked_history(data)
    return data


def progress(site, program, start, points, period):
    """A prefix is diagnostic only, even when all 144 online groups have arrived."""
    require(program["instance"] == site and program["verified"] is True and program["mode"] == "Protected"
            and not start["commanded_reset"] and c.replay.utc(program["observed_utc"]) <= c.replay.utc(start["utc"]),
            "wrong observation start")
    first = night.validate_stop(soak.BOARDS[site], start)
    job, _, gaps, valid = soak.observations(points, start, first, period)
    return dict(status="UNKNOWN", groups=len(points), usable=len(valid), gaps=[g["index"] for g in gaps],
                rounds=job["rounds"]-first["rounds"], missed=job["missed"],
                restarts=job["restarts"]-first["restarts"], observed=points[-1]["utc"] if points else start["utc"])


def inspect_site(folder, site):
    events = read_log(folder)
    require(events and all(e["board"] == site for e in events)
            and events[0]["phase"] in {"program", "installed"}, "journal from another site")
    if events[-1]["phase"] in {"complete", "replay"}:
        # A terminal event on its own never suffices. Recheck the complete interval.
        entry = pack(folder)
        report = soak.analyze(restore(entry), site, 43200, 300)
        return dict(status=report["status"], phase="closed", groups=report["group_count"],
                    usable=report["usable"], gaps=[g["index"] for g in report["gaps"]],
                    rounds=report["delta"]["rounds"], missed=report["missed"],
                    restarts=report["delta"]["restarts"], observed=report["end"], reason=report["reason"])
    first = next((i for i, e in enumerate(events) if e["phase"] == "live"), len(events))
    require(1 < first < len(events) and all(e["phase"] == "halt" for e in events[1:first]),
            "no observation period")
    last = next((i for i in range(first, len(events)) if events[i]["phase"] != "live"), len(events))
    require(last - first <= 144 and not any(e["phase"] == "live" for e in events[last:]), "interleaved logs")
    r = progress(site, events[0]["sample"], events[first-1]["sample"],
                 [e["sample"] for e in events[first:last]], 300)
    r["phase"] = "prefix" if last == len(events) else "no verified end"
    return r


def inspect(root):
    entries = {}
    for site, stage in STAGE.items():
        try:
            entries[site] = inspect_site(root / stage / site, site)
        except (OSError, ValueError, IndexError, KeyError, TypeError, OverflowError, AttributeError) as err:
            # Never include a path, raw observation or target identifier.
            entries[site] = dict(status="UNKNOWN", phase="unreadable", reason=type(err).__name__)
    return entries


def prefix_checks():
    negative = 0
    for site, row in c.read(soak.PILOT).items():
        item = row["interval"]
        board = item["profile"]
        start = item["start"][board]
        image = item["programs"][board]
        points = item["samples"][board]
        for n in range(len(points)+1):
            view = progress(site, image, start, points[:n], item["period"])
            require(view["status"] == "UNKNOWN" and view["usable"] == n, "prefix closed")
        for trial, groups in (({**image, "instance": "H7"}, points), (image, points[1:]),
                              (image, points + points[-1:]), ({**image, "verified": False}, points)):
            try:
                progress(site, trial, start, groups, item["period"])
            except ValueError:
                negative += 1
            else:
                raise ValueError("accepted a damaged observation prefix")
    return negative


def controls(data):
    negative = 0
    name = "pilot01/H7"
    baseline = data["records"][name]
    for action in ("remove", "duplicate", "swap", "truncate", "reset", "change-time", "terminal", "shadow"):
        row = deepcopy(baseline)
        events = row["events"]
        if action == "remove":
            del events[5]
        elif action == "duplicate":
            events.insert(5, events[5])
        elif action == "swap":
            events[4], events[5] = events[5], events[4]
        elif action == "truncate":
            events.pop()
        elif action == "reset":
            events[-2]["sample"]["commanded_reset"] = True
        elif action == "change-time":
            row["meta"]["elapsed_ms"] += 1
        elif action == "terminal":
            events[-1]["board"] = "F4-B"
        else:
            row["meta"]["finish"] = {}
        # The journal hash alone must not be the only line of defense.
        row["journal"] = c.identity(events)
        try:
            restore(row)
        except ValueError:
            negative += 1
        else:
            raise ValueError("accepted " + action)
    return negative


if __name__ == "__main__":
    cmd = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = cmd.add_mutually_exclusive_group()
    mode.add_argument("--inspect", type=Path, help="read each campaign journal independently, without opening probes")
    mode.add_argument("--compare", type=Path, help="private folder with the original campaign logs")
    opt = cmd.parse_args()
    if opt.inspect:
        print(json.dumps(inspect(opt.inspect), sort_keys=True, ensure_ascii=False))
        raise SystemExit(0)
    data = load_history()
    if opt.compare:
        require(capture_history(opt.compare) == data, "different archived observations")
        pilot = {k: restore(pack(opt.compare / "pilot05" / k)) for k in ("F4-A", "F4-B")}
        require(pilot == c.read(soak.PILOT), "different pilot reconstruction")
    print("PASS", len(PRIOR), "preserved historical attempts,", controls(data),
          "journal controls,", prefix_checks(), "prefix rejections. No elapsed time transferred.")
