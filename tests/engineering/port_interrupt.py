"""Compare an interrupted, open journal to a new baseline. Never join runs or fill gaps."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import g474_telemetry as uart

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent / "alpha"))
from alpha_support import require
import night
import port_inputs


def digest(data):
    return hashlib.sha256(data).hexdigest()


def station(before, after, label):
    board = "h743zi" if label == "H7" else "f407ve"
    data = (before / "events.jsonl").read_bytes()
    require(not (before / "interval.json").exists(), "closed interval requires normal review")
    old = [json.loads(raw) for raw in data.splitlines()]
    with (after / "events.jsonl").open("rb") as stream:
        new = [json.loads(stream.readline()) for _ in range(3)]
    require(2 < len(old) < 146 and all(e["board"] == label for e in old + new) and
            [e["phase"] for e in old] == ["installed", "halt"] + ["live"] * (len(old)-2) and
            [e["phase"] for e in new] == ["installed", "halt", "live"], "not an interrupted watch")
    loaded = old[0]["sample"]
    require(old[0] == new[0] and loaded["artifact"] == "PASS" and loaded["mode"] == "Protected"
            and loaded["verified"] and loaded["checked_in_place"] and loaded["instance"] == label,
            "different installation")
    earlier, baseline = old[1]["sample"], new[1]["sample"]
    first, now = (night.validate_stop(board, s) for s in (earlier, baseline))
    require(not earlier["commanded_reset"] and not baseline["commanded_reset"], "unexpected reset command")
    rows = [v["sample"] for v in old[2:]]
    usable = []
    for i, point in enumerate(rows):
        require(point["index"] == i, "station ordering changed")
        if (0 <= point["elapsed_ms"]-i*300000 < 300000 and point.get("valid", 0) >= 2
                and point.get("unit_matches", 0) >= 2 and not point["regression"]
                and point["valid"] + point["rejected"] == 64 and point["first"][6] < point["last"][6]):
            usable.append(point)
    require(usable and earlier["utc"] < usable[-1]["utc"] < baseline["utc"], "overlapping observations")
    return dict(status="UNKNOWN", reason="no_final_readback", sha256=digest(data), elf=loaded["elf"],
                planned=144, groups=len(rows), usable=len(usable), start_utc=earlier["utc"],
                last_utc=usable[-1]["utc"], start_value=first["rounds"], last_value=usable[-1]["last"][6],
                new_start_utc=baseline["utc"], new_start_value=now["rounds"],
                matching_boot_record=earlier["ledger"] == baseline["ledger"])


def bridge(before, after, binary):
    data = before.read_bytes()
    review = uart.review(before, "night")
    require(review["status"] == "UNKNOWN" and len(review["issues"]) == 2 and not review["failures"]
            and [e[1] for e in review["issues"]] == ["group_count", "too_short"],
            "need separate review of wireless failures")
    with after.open("rb") as stream:
        pair = json.loads(stream.readline())
    nxt = uart.analyze([pair], "night")
    require(nxt["paired_groups"] == 1 and not nxt["failures"] and nxt["first"] < nxt["last"] and
            [e[1] for e in nxt["issues"]] == ["group_count", "too_short"], "new status missing")
    return dict(status="UNKNOWN", reason="incomplete_pairs_coverage", sha256=digest(data), binary=binary,
                planned=review["expected_groups"], groups=review["observed_groups"],
                usable=review["paired_groups"], elapsed_ms=review["elapsed_ms"],
                start_value=review["first"], last_value=review["last"], new_start_value=nxt["first"])


def compare(a):
    port_inputs.inputs()
    stations = {}
    for label in ("F4-A", "F4-B", "F4-C", "H7"):
        before, after = (a.old_h7, a.new_h7) if label == "H7" else (a.old_f4, a.new_f4)
        stations[label] = station(before/label, after/label, label)
    image = json.loads((BASE / "g474-application.json").read_bytes())["binary"]
    stations["G474"] = bridge(a.old_uart, a.new_uart, image)
    return dict(schema=1, monitor=port_inputs.PIN, observer=digest(Path(__file__).read_bytes()),
                scope="Open observation only. New baselines are independent. No continuity inferred.",
                decision="UNKNOWN", credited_seconds=0, stations=stations)


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for prefix in ("old", "new"):
        for kind in ("f4", "h7", "uart"):
            p.add_argument("--" + prefix + "-" + kind, required=True, type=Path)
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    record = compare(args)
    if args.out:
        with args.out.open("x", encoding="utf8", newline="\n") as f:
            f.write(json.dumps(record, indent=2, sort_keys=True) + "\n")
    else:
        require(record == json.loads((BASE / "port-interrupted.json").read_bytes()), "archive changed")
    print("Interrupted groups, no credited time", {k: r["groups"] for k, r in record["stations"].items()})


if __name__ == "__main__":
    main()
