"""Offline replay of the reboot, continuity, mixed load and failed stimulus experiments."""
from copy import deepcopy
from pathlib import Path
import argparse
import account
import alpha_support as c
from alpha_support import require
import diagnostic as diag
import mix
import night


def simulation():
    record = c.read(c.RECORDS / "mixed-sim.json")
    log = record["log"]
    files, _, _ = c.describe(mix.make, "f407ve")
    tools = c.read(c.RECORDS / "storage-ram.json")["runs"]["normal"]["tools"]
    extra = {key: c.digest(c.ROOT / key) for key in (
        "tests/simulation/include/ss_probe.h", "tests/simulation/include/ss_context_probe.h")}
    require(record["test"] == "PASS" and record["project"] == files and
            record["inputs"] == c.identity(dict(project=files, sdk={**c.lineage.campaign(), **extra}))
            and record["tools"] == tools and c.replay.digest(record["elf"])
            and log[0].startswith("PASS SSRTOS alpha_mix firmware self-test on netduinoplus2 ")
            and log[-1] == "RESULT 0 FAULTS 4"
            and [s.split(" handler_pc=")[0] for s in log if s.startswith("FAULT ")]
            == [f"FAULT {i} kind=6" for i in range(1, 5)], "bad proxy result")
    c.replay.utc(record["verified"])


def pilot():
    data = c.read(c.RECORDS / "mixed-pilot.json")
    require(c.identity(data) == "bc87110c55a1445230cd88ee62628c271d41cad3cc8949dbb89b915d487e5546",
            "lost failed pilot")
    programs = {e["board"]: e["sample"] for e in data["events"] if e["phase"] == "program"}
    for b in c.BOARDS:
        diag.check_binding(b, data["bindings"][b], programs[b], pll=False, archived=True)
        samples = [e["sample"] for e in data["events"] if e["board"] == b and e["phase"] != "program"]
        require(all(r["copies"] == 2 and r["matched_elf"] and not r["commanded_reset"] for r in samples),
                "different pre-reset pilot")
        if b != "h743zi":
            require(samples[-1]["job"][1:5] == [0, 41, 4, 140], "missing stimulus failure")
        else:
            night.parse(samples[0]["job"], 64000000)
            require(len(samples) == 8 and all(r["job"][1:4] == [0, 0, 642] for r in samples[1:])
                    and data["h7"]["r0"] == 0x538 and data["h7"]["xpsr"] & 511 == 15, "missing wall stop")


def metrics(data):
    night.validate(data)
    rows = {}
    for board in c.BOARDS:
        start = night.validate_stop(board, data["start"][board])
        stop = night.validate_stop(board, data["finish"][board])
        diff = {key: stop[key]-start[key] for key in
                ("rounds", "restarts", "faults", "budgets", "pulses", "log_overwrites")}
        points = data["samples"][board]
        rows[board] = dict(**diff, valid=sum(row["valid"] for row in points),
                           rejected=sum(row["rejected"] for row in points), stop=stop)
        require(diff["rounds"] == diff["pulses"] + diff["restarts"] and
                diff["restarts"] == diff["faults"] + diff["budgets"] and
                diff["log_overwrites"] == 10 * diff["rounds"] and
                min(diff["faults"], diff["budgets"]) > 0, "missing stress case")
    return rows


def controls(data):
    count = 0

    def refuse(fn, *args):
        nonlocal count
        try:
            fn(*args)
        except ValueError:
            count += 1
            return
        raise AssertionError("accepted changed record " + fn.__name__)

    for b in c.BOARDS:
        a, last, samples = [data[k][b] for k in ("start", "finish", "samples")]
        for i in range(len(night.FIELDS)):
            corrupt = deepcopy(last)
            corrupt["job"][i] ^= 1
            refuse(night.validate_stop, b, corrupt)
        for i in (0, 1, 2, 3, 5, 6, 41):
            corrupt = deepcopy(last)
            corrupt["ledger"][i] ^= 1
            refuse(night.check_interval, b, a, samples, corrupt, data["seconds"])
        for row in (dict(error="gap"), dict(samples[0], regression=True), dict(samples[0], valid=1, rejected=63)):
            refuse(night.check_interval, b, a, [row, *samples[1:]], last, data["seconds"])
        refuse(night.check_interval, b, a, list(reversed(samples)), last, data["seconds"])
        refuse(night.validate_stop, b, dict(last, cfsr=1))
        refuse(night.validate_stop, b, dict(last, copies=1))
        refuse(night.validate_stop, b, dict(last, systick_load=10))
    missing = deepcopy(data)
    missing["samples"]["g474rc"].pop()
    refuse(night.validate, missing)
    old = deepcopy(data)
    old["before"]["h743zi"]["job"] = old["finish"]["h743zi"]["job"]
    refuse(night.validate, old)
    refuse(night.validate, dict(data, seconds=43200))
    print("PASS", count, "continuity and corruption controls")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--negative", action="store_true")
    args = parser.parse_args()
    simulation()
    pilot()
    data = c.read(c.RECORDS / "mixed-pll.json")
    for b, result in metrics(data).items():
        final = result.pop("stop")
        print(b, result, "reported stack paint", final["worker_free"], final["supervisor_free"])
    readings = c.read(c.RECORDS / "mixed-m4.json")
    original = readings["f407ve"]["rejected"]["observation"]
    follow = readings["f407ve"]["250"]["observation"]
    require(original["elf"] == follow["elf"] and original["report"][1:4] == [0, 0, 103] and
            follow["report"][3] > 103 and c.replay.utc(original["observed_utc"]) <
            c.replay.utc(follow["observed_utc"]), "missing open publication")
    for b in ("f407ve", "g474rc"):
        for label in ("500", "250"):
            print(b, label, account.review(b, readings[b][label], label == "250"))
    if args.negative:
        controls(data)
