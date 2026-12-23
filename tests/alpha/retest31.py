"""Validate the CAN_PLL transfer. Only unchanged ELFs can reuse earlier hardware runs."""
import argparse
import importlib.util
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

import alpha_support as c
from alpha_support import identity, require
import delta31
import objects
import protection_runs
import retest
import trial31

# The object checker also imports an assurance module named timing.
_spec = importlib.util.spec_from_file_location("alpha_timing", c.HERE / "timing.py")
timing = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(timing)

RECORD = c.RECORDS / "retest31.json"
LEAN = c.RECORDS / "trace31.json"
SCHEMA = "ssrtos-alpha-targets-2"
REJECTED = "b50cef93a93ad07fd4545906195dba8a79e3fd6a6f97584d6f22b650deb10d33"
SITES = frozenset(trial31.SITES.values())
PENDING = {b + "-" + k for b in SITES for k in
           ("adc_trace", "adc_window", "controller", "device", "dma_recovery", "io_trace", "stepped")}
PENDING.add("h743zi-cached_dma")


def baseline():
    before, matches = retest.full_set()
    updated, changed = delta31.load()
    require(changed == PENDING and identity(before) == delta31.PREVIOUS
            and before["runs"].keys() == updated["runs"].keys() == matches.keys(), "different board set")
    inherited = {}
    for key, row in updated["runs"].items():
        prior = before["runs"][key]
        extra = updated["extra"][key]
        old_extra = before["extra"][key]
        if key in changed:
            require(prior["elf"] != row["elf"] and row["mode"] == "Protected", "unnecessary recheck")
            continue
        require(matches[key][0] == "PASS" and
                c.board_delta.verify_compatibility(row, extra["route"], prior, old_extra["route"])
                and {**old_extra, "route": extra["route"]} == extra, "incompatible reuse " + key)
        inherited[key] = matches[key]
    require(len(inherited) == 127 and all(k in inherited for k in before["runs"] if k.startswith("g474rc-")),
            "unexpected transfer")
    return updated, inherited


def label(key):
    return trial31.assigned(key)


def envelope(record):
    return record["program"] if "program" in record else record["flash"]


def compare(current, key, record):
    flash = envelope(record)
    require(flash["elf"] == current["runs"][key]["elf"] and flash["verified"] is True and
            flash["config"] == current["runs"][key]["config"] and flash["mode"] == "Protected"
            and flash["model"] == c.prepare.BOARDS[key.split("-", 1)[0]][0], "foreign or unverified program")
    trial31.validate_record(current, key, record)


def same_program_retry(data):
    """A sample retry does not replace, redate or repeat a successful programming operation."""
    require(identity(data["incidents"]) == REJECTED, "missing or unreviewed rejection")
    for event in data["incidents"]:
        key = event["key"]
        record = data["runs"][key]
        program = envelope(record)
        if "rejected" in event:
            # A complete sample on a different die revision is not a resample.
            # Preserve the raw refusal, and require a fresh run on the original revision.
            old = event["rejected"]
            rejected = old["flash"]
            require(key == "f407ve-controller" and event["phase"] == "sample"
                    and event["site"] == "F4-A" and event["reason"] == "ValueError"
                    and rejected["idcode"] == trial31.REVISION["F4-A"]
                    and event["elf"] == rejected["elf"] and program["idcode"] == trial31.REVISION["F4-B"]
                    and {**rejected, "idcode": program["idcode"], "observed_utc": program["observed_utc"]} == program
                    and c.replay.utc(rejected["observed_utc"]) < c.replay.utc(old["report"]["utc"])
                    <= c.replay.utc(event["utc"]) < c.replay.utc(program["observed_utc"])
                    < c.replay.utc(record["report"]["utc"]), "lost original controller rejection")
            continue
        require(event["phase"] == "sample" and event["elf"] == program["elf"]
                and event["site"] == label(key) and event["reason"].strip()
                and c.replay.utc(program["observed_utc"]) <= c.replay.utc(event["utc"])
                < c.replay.utc(record["observation"]["observed_utc"]),
                "no matching observation after rejection")


def check(data, prepared=None):
    current, inherited = baseline() if prepared is None else prepared
    require(data.keys() == {"schema", "comparison", "runs", "incidents"}
            and data["schema"] == SCHEMA and data["comparison"] == c.digest(delta31.SAVED)
            and data["runs"].keys() == PENDING, "incomplete retest")
    matches = dict(inherited)
    for key, record in data["runs"].items():
        compare(current, key, record)
        matches[key] = ("PASS", label(key) + " CAN_PLL retest")
    same_program_retry(data)
    report = delta31.objects_for(current, PENDING)
    objects.elf.check(current, report, matches, current=True)
    return current, matches


def workloads(data, current):
    rows, _ = timing.current()
    _, incidents = protection_runs.inputs()
    merged = {k: data["runs"].get(k, row) for k, row in rows.items()}
    for key, row in merged.items():
        name = key.removesuffix("-hsi")
        c.board_delta.same_receipt(name, current["runs"][name], current["extra"][name], row)
    require(protection_runs.check(merged, incidents) == 7680, "lost SSBT1 coverage")
    changed = {k: ("alpha-retest31", e, t) for k, (_, e, t) in timing.trace_inputs(merged).items()
               if k in PENDING}
    require(changed.keys() == {k + "-" + case for k in SITES for case in ("adc_trace", "io_trace")},
            "changed trace set")
    return merged, changed


def certify(traces, proof, prove=False):
    cert = timing.cert
    require({**proof, "runs": {}} == {**c.read(timing.LEAN), "runs": {}}
            and proof["sources"] == cert.describe(cert.SOURCES) and len(traces) == 4
            and proof["runs"].keys() == traces.keys() and proof["negative_controls"] == 15
            and proof["machine_proof"] == proof["hardware_bound"] == "UNKNOWN", "projection boundary")
    for key, (stage, elf, trace) in traces.items():
        require(proof["runs"][key] == dict(stage=stage, elf=elf, status="PASS", **cert.certificate(key, trace)[2]),
                "new trace mismatch " + key)
    if prove:
        require(create_proof(traces) == proof, "different Lean output")
    return dict(terms=sum(x["terms"] for x in proof["runs"].values()),
                rows=sum(x["rows"] for x in proof["runs"].values()))


def create_proof(traces):
    with TemporaryDirectory() as folder:
        return timing.cert.prove(traces, Path(folder).resolve())


def collect(folders):
    files, incidents, previous = {}, [], []
    for root in folders:
        require(root.is_dir(), "missing output directory")
        for child in sorted(root.iterdir()):
            key = child.name
            require(child.is_dir() and key in PENDING, "unexpected retest case")
            if (child / "incident.json").is_file():
                failure = c.read(child / "incident.json")
                require(failure["key"] == key and failure["phase"] == "sample", "review failed programming")
                paths = {p.name for p in child.iterdir()}
                program = c.read(child / "program.json")
                if key == "f407ve-controller" and failure["site"] == "F4-A":
                    require(paths == {"incident.json", "program.json", "sample0.json", "receipt.json"},
                            "incomplete controller refusal")
                    record = c.read(child / "receipt.json")
                    require(record == c.read(child / "sample0.json") and envelope(record) == program,
                            "rejected controller receipt changed")
                    failure = dict(failure, rejected=record)
                else:
                    require(paths == {"incident.json", "program.json"}, "review partial samples or unexpected files")
                    previous.append((key, program))
                incidents.append(failure)
                continue
            require(key not in files, "duplicate successful case")
            record = c.read(child / "receipt.json")
            require(envelope(record) == c.read(child / "program.json"), "mixed programming receipt")
            files[key] = record
    for key, before in previous:
        require(key in files and envelope(files[key]) == before, "program changed between samples")
    return dict(schema=SCHEMA, comparison=c.digest(delta31.SAVED), runs=files,
                incidents=sorted(incidents, key=lambda r: (r["utc"], r["key"])))


def negative(prepared, data=None):
    current, _ = prepared
    total = 0

    def reject(fn, *args):
        nonlocal total
        try:
            fn(*args)
        except (ValueError, AssertionError):
            total += 1
            return
        raise ValueError("accepted stale or incomplete evidence")

    old = c.read(c.RECORDS / "retest.json")["runs"]
    for k in sorted(PENDING):
        reject(compare, current, k, old[k])
    empty = dict(schema=SCHEMA, comparison=c.digest(delta31.SAVED), runs={}, incidents=[])
    reject(check, empty, prepared)
    if data is not None:
        for key, row in data["runs"].items():
            for field, wrong in (("verified", False), ("elf", envelope(old[key])["elf"]), ("config", "0"*64)):
                bad = deepcopy(row)
                envelope(bad)[field] = wrong
                reject(compare, current, key, bad)
            if "observation" in row:
                reject(compare, current, key, dict(row, observation=dict(row["observation"], matched_elf=False)))
            if "repeat" in row and isinstance(row["repeat"], list):
                reject(compare, current, key, dict(row, repeat=row["repeat"][:-1]))
            if "pair" in row:
                reject(compare, current, key, dict(row, pair=dict(row["pair"], matched=False)))
        reject(check, dict(data, comparison="0"*64), prepared)
        reject(same_program_retry, dict(data, incidents=[]))
        for failure in data["incidents"]:
            key = failure["key"]
            altered = deepcopy(data)
            if "rejected" in failure:
                envelope(altered["runs"][key])["observed_utc"] = failure["utc"]
            else:
                altered["runs"][key]["observation"]["observed_utc"] = failure["utc"]
            reject(same_program_retry, altered)
            altered = deepcopy(data)
            envelope(altered["runs"][key])["elf"] = "0"*64
            reject(same_program_retry, altered)
    print("PASS", total, "missing or incompatible input rejections")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--preview", action="store_true", help="validate the 127 unchanged cases only")
    mode.add_argument("--collect", nargs="+", type=Path, help="folders from the authorized physical reruns")
    parser.add_argument("--stage", type=Path, help="new private staging directory, requires --collect")
    parser.add_argument("--prove", action="store_true")
    parser.add_argument("--negative", action="store_true")
    opt = parser.parse_args()
    require(bool(opt.collect) == bool(opt.stage) and not (opt.preview and opt.prove), "invalid input mode")
    prepared = baseline()
    if opt.preview:
        print("PASS 127 unchanged artifacts. 15 changed images require individual board evidence.")
        if opt.negative:
            negative(prepared)
        return
    data = collect(opt.collect) if opt.collect else c.read(RECORD)
    current, matches = check(data, prepared)
    if opt.negative:
        negative(prepared, data)
    _, traces = workloads(data, current)
    proof = create_proof(traces) if opt.collect else c.read(LEAN)
    stats = certify(traces, proof, opt.prove and not opt.collect)
    if opt.stage:
        opt.stage.mkdir(parents=True, exist_ok=False)
        c.write_new(opt.stage / RECORD.name, data)
        c.write_new(opt.stage / LEAN.name, proof)
    print("PASS", len(matches), "artifacts, 15 new board cases, 55 Protected scans, 7680 intervals, Lean", stats)


if __name__ == "__main__":
    main()
