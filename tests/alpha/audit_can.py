"""Audit raw CAN boundary packets. Strict acceptance and count-only diagnostics are separate."""
from copy import deepcopy
import alpha_support as c
from alpha_support import require
import duplex_can
import soak_can
import night

ARCHIVE = c.RECORDS / "can-acquisition.json"
PIN = "dc699c3c7787dd48e6c22b03196110a831d832680bd80007980939d400f714da"
ACQUISITION = "45f973fadd1d1c8e4b0080ac6a9632af92e89c13692b4f087d3dbce0b8b905c0"


def read_incident():
    require(c.digest(ARCHIVE) == PIN, "unreviewed CAN record")
    record = c.read(ARCHIVE)
    point = record["observed"]
    pilot = c.read(c.RECORDS / "soak-pilot.json")
    require(record["schema"] == "ssrtos-can-acquisition-1" and record["site"] == "F4-A"
            and record["acquisition"] == ACQUISITION and point["index"] == 21
            and record["firmware"] == pilot["F4-A"]["interval"]["programs"]["f407ve"]["elf"], "unexpected experiment")
    a = night.parse(point["first"][3:], 48_000_000)
    b = night.parse(point["last"][3:], 48_000_000)
    require(point["valid"] == 9 and not point["regression"] and a["rounds"] < b["rounds"],
            "CPU and CAN must use separate data")
    group = point["can"]
    first, last = group["first"], group["last"]
    require(first[15:17] == [0x080001d1]*2 and first[1] == first[2] == first[14] == first[17] > 0
            and group["valid"] == 11 and group["total"] == 64 and last[15:17] == [0, 82],
            "lost example or wrong anomaly")
    return record


def anomaly(group):
    require(group["total"] == 64 and 0 <= group["valid"] <= group["total"]
            and c.replay.digest(group["digest"]), "invalid CAN collection metadata")
    if group["valid"] < 2:
        return {}
    faults = {}
    for side in ("first", "last"):
        sample = group[side]
        require(len(sample) == 18, "truncated record")
        try:
            soak_can.decode(sample)
        except ValueError as e:
            faults[side] = str(e)
    return faults


def project(items):
    """Retain every primary row. Mark invalid CAN groups as gaps in a separate diagnostic view."""
    view = {}
    failures = {}
    for label in duplex_can.ROLES:
        item = items[label]
        rows, rejected = [], []
        for sample in item["samples"]["f407ve"]:
            problems = anomaly(sample["can"]) if "can" in sample else {}
            if problems:
                markers = {side: [field for field, value in zip(duplex_can.FIELDS, sample["can"][side], strict=True)
                                  if value == 0x080001d1] for side in problems}
                rejected.append(dict(index=sample["index"], utc=sample["utc"], endpoints=problems,
                                     repeated=markers, raw=c.identity(sample["can"])))
                # Leave the CPU samples, timestamp and index intact. The CAN
                # reader records an explicit gap; neither endpoint replaces the other.
                sample = {k: v for k, v in sample.items() if k != "can"}
            rows.append(sample)
        require(len(rows) == len(item["samples"]["f407ve"]), "observation disappeared")
        view[label] = dict(item, samples={"f407ve": rows})
        failures[label] = rejected
    return view, failures


def examine(items):
    view, rejected = project(items)
    if any(rejected.values()):
        try:
            soak_can.pair(items)
        except ValueError as e:
            reason = str(e)
        else:
            raise ValueError("strict CAN replay accepted an invalid boundary")
        counts = soak_can.pair(view)
        for label, bad in rejected.items():
            require({p["index"] for p in bad} <= set(counts[label]["missing"]),
                    "invalid CAN group appears complete")
    else:
        reason = None
        counts = soak_can.pair(items)
    return view, counts, dict(strict_rejection=reason, invalid=rejected,
                              complete=not reason and not any(x["missing"] for x in counts.values()))


def paired_controls(items):
    """Use all pairs of positions in the 5-group pilot. Keep CPU evidence untouched."""
    short = 0
    for i in range(5):
        for j in range(5):
            trial = deepcopy(items)
            damage = {"F4-A": (i, "first"), "F4-B": (j, "last")}
            for site, (index, side) in damage.items():
                trial[site]["samples"]["f407ve"][index]["can"][side][15:17] = [0x080001d1]*2
            snapshot = c.identity(trial)
            view, rejected = project(trial)
            for site, (index, side) in damage.items():
                problem, = rejected[site]
                raw = trial[site]["samples"]["f407ve"]
                clean = view[site]["samples"]["f407ve"]
                require(problem["index"] == index and problem["repeated"] == {side: ["silence", "peak"]}
                        and problem["raw"] == c.identity(raw[index]["can"])
                        and clean[index] == {k: v for k, v in raw[index].items() if k != "can"}
                        and clean[:index] == raw[:index] and clean[index+1:] == raw[index+1:],
                        "lost, moved or repaired a paired observation")
            try:
                _, stats, audit = examine(trial)
            except ValueError as exc:
                require(str(exc) == "short overlap", "unexpected paired failure")
                short += 1
            else:
                require(not audit["complete"] and audit["invalid"] == rejected and audit["strict_rejection"]
                        and all(stats[site]["missing"] == [pos] for site, (pos, _) in damage.items()),
                        "accepted a partial CAN pair")
            require(c.identity(trial) == snapshot, "paired raw data changed")
    require(short == 11, "different pilot overlap")
    print("PASS 25 paired substitutions, 14 separate gap reports and 11 insufficient overlaps")


def controls():
    original = read_incident()
    group = original["observed"]["can"]
    bad, good = group["first"], group["last"]
    require(anomaly(group) == {"first": "CAN receive counters"}, "invalid snapshot admitted")
    require(duplex_can.group([bad, good]) == dict(digest=c.identity([bad, good]), total=2, valid=1,
            first=good, last=good), "new capture accepted the wrong counters")
    count = 0
    for i in range(len(good)):
        altered = good[:]
        altered[i] = 0x080001d1
        if i == 9:
            # A gap delta is checked between samples when there has been a
            # backwards sequence. This single number alone is not evidence.
            continue
        require(duplex_can.group([altered])["valid"] == 0, "unrecognized corruption " + str(i))
        count += 1
    require(duplex_can.group([[1], [], good+[0]])["valid"] == 0, "wrong width accepted")
    for received in (0, 1, 2, 3):
        n = 1
        row = [0x44555058, n, n, 1, 0, 0, received, 0, 0, 0, 0, int(bool(received)), received,
               int(bool(received)), int(bool(received)), 0, 0, n]
        require(duplex_can.group([row])["valid"] == 1, "valid mailbox occupancy rejected")
    pilot = c.read(c.RECORDS / "soak-pilot.json")
    items = {k:v["interval"] for k, v in pilot.items()}
    _, baseline, clean = examine(items)
    require(clean["complete"] and baseline == soak_can.pair(items), "pilot should still be intact")
    site = "F4-A"
    for i in (0, 2, 4):
        for side in ("first", "last"):
            trial = deepcopy(items)
            rows = trial[site]["samples"]["f407ve"]
            rows[i]["can"][side][15] = bad[15]
            snapshot = c.identity(trial)
            _, stats, flags = examine(trial)
            require(not flags["complete"] and flags["strict_rejection"] and stats[site]["missing"] == [i]
                    and flags["invalid"][site][0]["index"] == i and c.identity(trial) == snapshot,
                    "mutation or gap was ignored")
            count += 1
    trial = deepcopy(items)
    point = trial["F4-B"]["samples"]["f407ve"][2]["can"]
    # The two commits and the attempted count can all agree on the same wrong word.
    changed = [x for x in range(len(good)) if x not in (0, 4, 16)]
    for index in changed:
        point["first"][index] = 0x080001d1
    _, _, flags = examine(trial)
    event, = flags["invalid"]["F4-B"]
    require(event["repeated"] == {"first": [duplex_can.FIELDS[i] for i in changed]}
            and event["endpoints"] == {"first": "CAN transmission counters"}
            and not flags["complete"] and duplex_can.group([point["first"]])["valid"] == 0,
            "multiple stale words mistaken for one consistent frame")
    count += 1
    paired_controls(items)
    print("PASS historical substitution, valid occupancies, malformed widths and", count, "injected errors")


if __name__ == "__main__":
    controls()
