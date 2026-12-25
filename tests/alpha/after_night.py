"""Offline collection of the two independent follow-up experiments. No programming."""
from argparse import ArgumentParser
from copy import deepcopy
from pathlib import Path

import alpha_support as c
from alpha_support import require
import field30
import four_results as four
import link_check
import mailboxes
import withdraw

KINDS = {"withdraw": (withdraw, "withdraw-read"), "can": (mailboxes, "mailboxes-live")}
PROGRAM = set(("artifact board config cpuid elf flash_kib_observed idcode lean_theorems mode model "
               "observed_utc rdp segments status verified write_protection").split())
SAMPLE = set("cfsr copies hfsr readback utc vtor words".split())


def plan(kind):
    script, _ = KINDS[kind]
    builds = script.load()["builds"]
    binding = {}
    for key, row in builds.items():
        _, hw, cfg = c.describe(script.make, key)
        label = next(k for k, v in withdraw.SITES.items() if v == key) if kind == "withdraw" else key
        binding[label] = dict(model=hw["mcu"], board=hw["mcu"]+"@"+hw["board"], mode=cfg["mode"],
                              config=row["config"], elf=row["elf"], lean_theorems=row.get("lean"))
    return binding


def receipt(label, row, expected):
    p = row["program"]
    require(p.keys() == PROGRAM and row["sample"].keys() == SAMPLE and
            all(p[k] == v for k, v in expected.items()) and p["status"] == expected["mode"].upper()
            and p["rdp"] == "aa" and p["write_protection"] is False, "wrong trial image or protection")
    dev = c.swd.DEVICES[expected["model"]]
    require(int(p["cpuid"], 16) >> 4 & 4095 == dev.part and int(p["idcode"], 16) & 4095 == dev.device
            and p["flash_kib_observed"] == dev.kib, "wrong board family")
    end = 0x08000000
    require(p["segments"] and p["segments"][0][0] == hex(end), "vector not in bench area")
    for address, size in p["segments"]:
        start = int(address, 16)
        require(address == hex(start) and type(size) is int and end <= start < start + size <= 0x08020000,
                "out-of-scope or overlapping program")
        end = start+size
    return four.sample(row, label, expected["mode"])


def prior_commands(expected):
    """Keep both insufficient traces. Earlier markers might extend into a normal retry."""
    old_path = c.RECORDS / "withdraw.json"
    builds = c.read(old_path)
    history = c.read(c.RECORDS / "withdraw-incomplete.json")
    require(c.identity(builds) == "dd6fdacfb34faa24ff540ac27598c14c0ad357c16d2b0ad622260e207f3bdfc0"
            and c.identity(history) == "0d2ab411dbdf06ba5f96b945565dc804fbddbc10895688b481607914798e1a3e"
            and history["images"] == c.digest(old_path), "changed withdrawal history")
    image = builds["builds"]["h743zi"]
    original = dict(expected, elf=image["elf"], config=image["config"], lean_theorems=image["lean"])
    for row in history["attempts"]:
        words = receipt("H7", row, original)
        withdraw.verify_report(words, field30.reference()["H7"])
        require("fault" not in row["commands"]["phases"], "withdrawal gap disappeared")
        link_check.reject(withdraw.command_check, row["commands"])
    return history["attempts"][-1]["sample"]["utc"]


def card(label, row, words):
    require(row.keys() == {"program", "commands", "sample"}, "unexpected card fields")
    withdraw.verify_report(words, field30.reference()[label])
    commands = row["commands"]
    require(commands.keys() == {"digest", "raw_count", "phases", "bound"} and commands["bound"] is True,
            "missing live binding")
    withdraw.command_check(commands)
    phases = {}
    for key, marker in commands["phases"].items():
        a, b = marker["first"], marker["last"]
        require(marker.keys() == {"first", "last", "count"} and type(marker["count"]) is int
                and words[13] < a[3] < words[14], "unrelated or incomplete phase")
        # Require real progress, and active error-free reception on the first observation.
        # F407 can report RXOVERR later while the software deliberately withholds polling.
        cmd, ctrl, active = (0x451, 0x93, 1 << 13) if label == "F4-A" else (0x151, 0x92, 1 << 12)
        require(a[5] == b[5] == cmd and a[8] == b[8] == ctrl and a[9] > b[9]
                and a[10] & active and a[10] & 0x33f == 0, "no active read or no transfer progress")
        phases[key] = dict(count=marker["count"], tick=a[3], remaining=[a[9], b[9]],
                           status=[hex(a[10]), hex(b[10])])
    return dict(reads=words[6], generation=words[9], faults=words[10], logs=words[12], missed=words[17],
                largest_gap=words[16], control_rounds=words[2], observed=phases)


def validate(kind, data, expected):
    script, _ = KINDS[kind]
    require(data.keys() == {"schema", "sdk", "images", "records"} and data["sdk"] == c.lineage.CAN_PLL
            and data["schema"] == "ssrtos-" + kind + "-physical-1" and data["images"] == c.digest(script.DATA)
            and data["records"].keys() == expected.keys(), "wrong experiment set")
    records = data["records"]
    samples = {site: receipt(site, row, expected[site]) for site, row in records.items()}
    if kind == "withdraw":
        prior_end = prior_commands(expected["H7"])
        require(all(c.replay.utc(row["program"]["observed_utc"]) > c.replay.utc(prior_end)
                    for row in records.values()), "wrong observation epoch")
        return {k: card(k, records[k], words) for k, words in samples.items()}
    require(all(r.keys() == {"program", "sample"} for r in records.values()), "unexpected CAN fields")
    b, a = (records["F4-"+x] for x in ("B", "A"))
    order = [r[part][key] for part, key in (("program", "observed_utc"), ("sample", "utc")) for r in (b, a)]
    require(list(map(c.replay.utc, order)) == sorted(map(c.replay.utc, order)), "wrong CAN trial order")
    return mailboxes.pair(samples)


def collect(kind, directory, expected):
    script, _ = KINDS[kind]
    records = {}
    for label in expected:
        if kind == "withdraw":
            records[label] = {k: c.read(directory/label/(k+".json")) for k in ("program", "sample", "commands")}
        else:
            records[label] = dict(program=c.read(directory/(label+"-program.json")),
                                  sample=c.read(directory/(label+"-report.json")))
    return dict(schema="ssrtos-" + kind + "-physical-1", sdk=c.lineage.CAN_PLL, images=c.digest(script.DATA),
                records=records)


def controls(kind, data, expected):
    def reject(item):
        return link_check.reject(validate, kind, item, expected)

    count = 0
    for k in expected:
        bad = deepcopy(data)
        del bad["records"][k]
        count += reject(bad)
        for name, patch in (("program", dict(config="0"*64)), ("program", dict(elf="0"*64)),
                            ("program", dict(verified=False)), ("program", dict(segments=[["0x8000000",131073]])),
                            ("sample", dict(readback=False)), ("sample", dict(copies=1)),
                            ("sample", dict(cfsr="00010000"))):
            bad = deepcopy(data)
            bad["records"][k][name].update(patch)
            count += reject(bad)
        if kind == "withdraw":
            for name in withdraw.STEPS.values():
                for column, value in ((6, 0x080001d1), (10, 0), (10, 0x3040 | 32), (9, 1)):
                    bad = deepcopy(data)
                    bad["records"][k]["commands"]["phases"][name]["first"][column] = value
                    count += reject(bad)
        indices = (1, 5, 9, 12, 17, 18) if kind == "withdraw" else (
            1, 11, 12, len(mailboxes.HEAD), mailboxes.WORDS-1)
        for index in indices:
            bad = deepcopy(data)
            bad["records"][k]["sample"]["words"][index] ^= 1
            count += reject(bad)
    return count


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("kind", choices=KINDS)
    parser.add_argument("--collect", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    require(bool(args.collect) == bool(args.output), "provide both a run directory and a new staging file")
    target = plan(args.kind)
    archive = c.RECORDS / (KINDS[args.kind][1]+".json")
    item = collect(args.kind, args.collect, target) if args.collect else c.read(archive)
    print(validate(args.kind, item, target))
    print("PASS", args.kind, controls(args.kind, item, target), "negative controls")
    if args.output:
        c.write_new(args.output, item)
