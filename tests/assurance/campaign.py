"""Prepare a future lab dossier or check external records. Never starts a test or opens a probe."""
import argparse
import csv
import io
import json
from pathlib import Path
import re
import sys
import tempfile
from common import ROOT, RESULTS, fingerprints, require, save, sha

sys.path.insert(0, str(ROOT/"tests/performance"))
import soak_report

METRICS = ("context_switch_ns", "external_irq_ns", "nonpreemptible_ns", "ipc_ns", "budget_stop_ns",
           "abs_window_error_ns", "fault_to_safe_ns", "minimum_supply_ns")
HEAD = ("index", "board", "elf", "unexpected_resets", "mismatches", *METRICS)
KINDS = ("endurance", "stress", "environment", "radiation")
STANDARD = ("procedure", "calibration", "setup", "power_log", "temperature_log", "review")
LAB = ("laboratory_scope", "approved_limits", "raw_measurements", "incident_register", "lab_report")
MISSING = "PENDING"


def template(kind, board):
    require(kind in KINDS and board in soak_report.BOARDS, "unsupported plan")
    doc = dict(format=1, kind=kind, board=board, mcu=soak_report.BOARDS[board][0], elf=MISSING,
               board_revision=MISSING, procedure_approval=MISSING, independent_review=MISSING,
               firmware_mode="STANDARD" if kind == "endurance" else MISSING,
               evidence={name+".bin":None for name in STANDARD})
    if kind == "endurance":
        doc.update(minimum_seconds=86400, max_gap_seconds=900, records={})
    if kind == "stress":
        doc.update(cycles_required=None, uncertainty_ns=None, limits={m:None for m in METRICS})
        doc["evidence"].update({"intervals.csv":None,"irq_review.json":None})
    if kind in ("environment", "radiation"):
        doc["evidence"].update({name+".bin":None for name in LAB})
    return doc


def integer(n, minimum=0):
    return type(n) is int and minimum <= n <= 2**63-1


def hash_id(digest):
    return isinstance(digest, str) and re.fullmatch("[a-f0-9]{64}", digest) and len(set(digest)) > 1


def evidence(folder, filename, expected):
    require(Path(filename).name == filename and not re.search(r"[:/\\]", filename)
            and hash_id(expected), "invalid file reference")
    path = folder / filename
    require(path.is_file() and path.resolve() == path.absolute() and path.stat().st_size,
            "missing, empty or linked record")
    from hashlib import file_digest
    with path.open("rb") as stream:
        require(file_digest(stream, "sha256").hexdigest() == expected, "record changed " + filename)
    return path


def strict_series(entries, plan):
    span, gap = plan["minimum_seconds"], plan["max_gap_seconds"]
    require(integer(span, 86400) and span <= 30*86400 and integer(gap, 1) and gap <= 900,
            "invalid endurance limits")
    require(plan["firmware_mode"] == "STANDARD" and len(entries) >= 2, "Standard core workload only")
    first = entries[0][1]["program"]
    require(first["elf"] == plan["elf"] and first["verified_protected"] is False, "different image")
    # Accept the supplied chronological list as-is. No sorting, trimming or segment waivers.
    campaign = entries[0][0].split("-")[1].split(".")[0]
    require(campaign in ("soak", "endurance"), "unexpected series")
    rows = soak_report.validate(plan["board"], entries, campaign=campaign)
    elapsed = [0, *[row[2] for row in rows]]
    require(rows[-1][4] >= span and rows[-1][2] - rows[0][2] >= span, "too short")
    require(all(0 < b-a <= gap for a,b in zip(elapsed, elapsed[1:])), "sampling gap")
    return dict(samples=len(rows), elapsed_between_observations=elapsed[-1]-elapsed[1])


def intervals(stream, plan):
    threshold = plan["limits"]
    margin = plan["uncertainty_ns"]
    require(set(threshold) == set(METRICS) and all(integer(v, 1) for v in threshold.values())
            and integer(margin) and integer(plan["cycles_required"], 1), "limits are not fixed")
    rows = csv.reader(stream, strict=True)
    require(tuple(next(rows, [])) == HEAD, "measurement format")
    n, observed = 0, {}
    for n, fields in enumerate(rows, 1):
        require(len(fields) == len(HEAD) and fields[:5] == [str(n), plan["board"], plan["elf"], "0", "0"],
                "missing, unexpected, out-of-order, or failed row")
        for metric, raw in zip(METRICS, fields[5:], strict=True):
            require(re.fullmatch(r"[0-9]{1,18}", raw), "expected integer ns")
            value = int(raw)
            require(value or metric == "abs_window_error_ns", "missing interval")
            lo = metric == "minimum_supply_ns"
            valid = value - margin >= threshold[metric] if lo else value + margin <= threshold[metric]
            require(valid, f"sample {n} outside approved limit for {metric}")
            observed[metric] = (min if lo else max)(observed.get(metric, value), value)
    require(n >= plan["cycles_required"], "missing repetitions")
    return dict(cycles=n, observed_extrema_ns=observed)


def load_json(path):
    def unique(pairs):
        data = {}
        for name, value in pairs:
            require(name not in data, "ambiguous repeated field")
            data[name] = value
        return data
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def irq_template(board):
    return dict(board=board, elf=MISSING, firmware_mode=MISSING, irq_number=None, vector_slot=None,
                source=MISSING, handler=MISSING, review_reference=MISSING,
                acknowledgement_reviewed=False, normal_return_reviewed=False)


def irq_review(record, plan):
    """Check the scope of an independent IRQ review, not its technical validity."""
    board = plan["board"]
    require(set(record) == set(irq_template(board)) and
            all(record[k] == plan[k] for k in ("elf","board","firmware_mode")), "wrong IRQ review")
    for key in ("source","handler","review_reference"):
        require(isinstance(record[key],str) and record[key].strip() not in ("", MISSING),
                "missing IRQ source, symbol or review")
    baseline = load_json(RESULTS/"privileged.json")["fixtures"]
    targets = load_json(RESULTS/"targets.json")["fixtures"]
    binary = load_json(RESULTS/"binary.json")["fixtures"]
    require(set(baseline) == set(binary) == set(soak_report.BOARDS), "incomplete IRQ baseline")
    excluded = {row["elf"] for row in baseline.values()}
    excluded.update(item["elf"] for pair in targets.values() for item in pair if item["simulation"])
    require(plan["elf"] not in excluded, "known fatal IRQ fallback or simulation ELF")
    require(record["acknowledgement_reviewed"] is True and record["normal_return_reviewed"] is True,
            "interrupt clear and return paths require separate review")
    irq = record["irq_number"]
    require(integer(irq) and integer(record["vector_slot"]) and
            record["vector_slot"] == 16+irq < binary[board]["vector_count"], "IRQ vector slot")
    return {"irq_number":irq, "handler":record["handler"], "review_reference":record["review_reference"]}


def validate(folder):
    folder = folder.resolve(strict=True)
    path = folder/"plan.json"
    require(path.is_file() and not path.is_symlink(), "missing plan")
    data = load_json(path)
    kind, board = data["kind"], data["board"]
    blank = template(kind, board)
    require(set(data) == set(blank) and type(data["format"]) is int and data["format"] == 1
            and data["mcu"] == blank["mcu"]
            and hash_id(data["elf"]) and data["firmware_mode"] in ("STANDARD","PROTECTED_DEV_UNVERIFIED"),
            "unbound campaign")
    for field in ("board_revision", "procedure_approval", "independent_review"):
        require(isinstance(data[field], str) and data[field].strip() not in ("", MISSING),
                "missing review reference")
    require(set(data["evidence"]) == set(blank["evidence"]), "incomplete evidence set")
    files = {name:evidence(folder, name, digest) for name, digest in data["evidence"].items()}
    result = {}
    if kind == "endurance":
        require(isinstance(data["records"], dict) and data["records"] and
                set(data["records"]) == {p.name for p in folder.glob("*.json") if p.name != "plan.json"},
                "incomplete sample list")
        entries = [(name, load_json(evidence(folder, name, digest)))
                   for name, digest in data["records"].items()]
        result = strict_series(entries, data)
    elif kind == "stress":
        irq = irq_review(load_json(files["irq_review.json"]),data)
        with files["intervals.csv"].open(encoding="utf-8", newline="") as stream:
            result = intervals(stream, data)
        result["irq_review"] = irq
    return dict(kind=kind, plan_sha256=sha(path.read_bytes()), results=result,
                scope="material integrity only" if kind in ("radiation", "environment")
                      else "numerical screen of supplied records only",
                independent_disposition_required=True, approved=False, hardware_time_proven=False)


def checks(check):
    count = 0
    def deny(fn, *args):
        nonlocal count
        try:
            fn(*args)
        except ValueError:
            count += 1
            return
        raise AssertionError("incomplete test material accepted")

    board = "h743zi"
    samples = soak_report.records(board, "endurance")
    image = samples[0][1]["program"]["elf"]
    valid = soak_report.validate(board, samples, campaign="endurance")
    require(valid[-1][4] == 14415, "review the changed historical baseline")
    test = template("endurance", board) | {"elf":image}
    deny(strict_series, samples, test)
    deny(strict_series, samples[::-1], test)
    deny(strict_series, samples, test | {"minimum_seconds":0})
    deny(strict_series, samples, test | {"max_gap_seconds":3600})
    # These are parser fixtures, not measurements on any known firmware.
    image = sha(b"synthetic, no hardware")
    probe = template("stress", board) | dict(elf=image, cycles_required=1, uncertainty_ns=1,
                        limits={key:10 for key in METRICS}, firmware_mode="STANDARD")
    irq = irq_template(board) | dict(elf=image, firmware_mode="STANDARD", irq_number=0, vector_slot=16,
            source="fixture", handler="fixture", review_reference="fixture",
            acknowledgement_reviewed=True, normal_return_reviewed=True)
    irq_review(irq,probe)
    previous = count
    for mutation in (dict(board="f407ve"),dict(elf=sha(b"other")),dict(firmware_mode="PROTECTED_DEV_UNVERIFIED"),
                     dict(irq_number=False),dict(irq_number=-1),dict(vector_slot=15),dict(vector_slot=16.0),
                     dict(irq_number=150,vector_slot=166),dict(acknowledgement_reviewed=False),
                     dict(normal_return_reviewed=1),dict(review_reference=MISSING),dict(source=" "),dict(handler="")):
        deny(irq_review,irq | mutation,probe)
    targets = load_json(RESULTS/"targets.json")["fixtures"]
    for target in sorted(soak_report.BOARDS):
        for item in targets[target]:
            match = dict(board=target,elf=item["elf"],firmware_mode="PROTECTED_DEV_UNVERIFIED")
            deny(irq_review,irq | match,probe | match)
    irq_controls = count - previous
    def csv_test(values):
        return io.StringIO(",".join(HEAD)+"\n"+",".join(map(str,values))+"\n")
    values = [1, board, image, 0, 0, *([9]*7), 11]
    require(intervals(csv_test(values), probe)["cycles"] == 1, "exact margins")
    for i in range(len(HEAD)):
        modified = list(values)
        modified[i] = (2 if i < 5 else 10)
        deny(intervals, csv_test(modified), probe)
    deny(intervals, csv_test(values[:-1]), probe)
    deny(intervals, csv_test(values), probe | {"cycles_required":2})
    deny(intervals, csv_test(values), probe | {"uncertainty_ns":None})
    with tempfile.TemporaryDirectory(prefix="ss-dossier-") as tmp:
        folder = Path(tmp)
        plan = folder/"plan.json"
        for kind in KINDS:
            blank = template(kind, board)
            require(not hash_id(blank["elf"]) and all(v is None for v in blank["evidence"].values()),
                    "unsafe template")
            plan.write_text(json.dumps(blank), encoding="utf-8")
            deny(validate, folder)
        plan.write_text('{"kind":"stress", "kind":"endurance"}', encoding="utf-8")
        deny(load_json, plan)
        test = probe | dict(board_revision="fixture", procedure_approval="fixture",
                           independent_review="fixture", firmware_mode="STANDARD")
        for name in test["evidence"]:
            payload = csv_test(values).getvalue().encode() if name == "intervals.csv" else name.encode()
            if name == "irq_review.json":
                payload = json.dumps(irq).encode()
            (folder/name).write_bytes(payload)
            test["evidence"][name] = sha(payload)
        plan.write_text(json.dumps(test), encoding="utf-8")
        screen = validate(folder)
        plan.write_text(json.dumps(test | {"format":True}),encoding="utf-8")
        deny(validate,folder)
        plan.write_text(json.dumps(test),encoding="utf-8")
        require(not screen["approved"] and screen["independent_disposition_required"]
                and not screen["hardware_time_proven"], "automatic credit")
        # Re-hash a mismatched review as well as testing a plain byte change.
        path = folder/"irq_review.json"
        original = path.read_bytes()
        changed = json.dumps(irq | {"normal_return_reviewed":False}).encode()
        path.write_bytes(changed)
        deny(validate,folder)
        test["evidence"]["irq_review.json"] = sha(changed)
        plan.write_text(json.dumps(test),encoding="utf-8")
        deny(validate,folder)
        test["evidence"]["irq_review.json"] = sha(original)
        path.write_bytes(original)
        plan.write_text(json.dumps(test),encoding="utf-8")
        require(validate(folder) == screen, "failed to restore test dossier")
        (folder/"intervals.csv").write_bytes(b"changed")
        deny(validate, folder)
    sources = [__file__, "tests/performance/soak_report.py", "tests/hardware/soak.py",
               RESULTS/"binary.json", RESULTS/"privileged.json", RESULTS/"targets.json",
               *[ROOT / "tests/hardware/results" / file for file,_ in samples]]
    save("campaign.json", {"inputs":fingerprints(sources), "templates":list(KINDS),
         "negative_controls":count, "irq_field_controls":irq_controls, "synthetic_boundary_control":True,
         "historical_h743zi_seconds_from_flash":valid[-1][4], "satisfies_24h":False,
         "executed_campaigns":[], "qualified":False}, check)
    print(f"PASS four templates, {count} denial controls, prior 14415 s rejected for 24 h; no lab test executed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--prepare", type=Path)
    mode.add_argument("--evaluate", type=Path)
    mode.add_argument("--check", action="store_true")
    parser.add_argument("--kind", choices=KINDS)
    parser.add_argument("--board", choices=soak_report.BOARDS)
    args = parser.parse_args()
    if args.prepare:
        if not args.kind or not args.board:
            parser.error("supply both --kind and --board")
        directory = args.prepare
        directory.mkdir(parents=True, exist_ok=False)
        (directory/"plan.json").write_text(json.dumps(template(args.kind,args.board),indent=2)+"\n",
                                           encoding="utf-8",newline="\n")
        if args.kind == "stress":
            (directory/"irq_review.json").write_text(json.dumps(irq_template(args.board),indent=2)+"\n",
                                                    encoding="utf-8",newline="\n")
            (directory/"intervals.csv").write_text(",".join(HEAD)+"\n",encoding="ascii",newline="\n")
        print("Template only. No test was started.")
    elif args.kind or args.board:
        parser.error("--kind and --board are only used with --prepare")
    elif args.evaluate:
        print(json.dumps(validate(args.evaluate), indent=2))
    else:
        checks(args.check)
