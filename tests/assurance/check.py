"""Offline assurance ledger replay. Standard Python, no build, device I/O or network."""
import argparse
from collections import Counter, defaultdict
import csv
import io
import json
from pathlib import Path
import re
import subprocess
import tarfile
from urllib.parse import unquote

from common import ROOT, RESULTS, fingerprints, require, save, sha
import layers
import privileged
import specimens

SOURCE = "5029f77316910748582f123424f0b057c916ec16"
PRIOR = "ed1c65b93e7d9321f9bc5cbcfdf720dd9ffb53df"
START = "145a41eb4ec54e1090573b0b8e26c2857fb076ec"
DEV = "PROTECTED_DEV_UNVERIFIED"
SDK = ("core", "kernel", "multicore", "app", "comm", "driver", "dynamic", "service",
       "platform", "arch", "sdk/c", "sdk/rust", "tools/cli", "tools/verify", "tools/config",
       "tools/profiles", "tools/port", "proof")
SIM = "tests/simulation/include"
FIXED = ("Cargo.toml", "Cargo.lock", "proof/lean-toolchain", "proof/lake-manifest.json")
SKIP = {".git", ".ss", ".lake", ".idea", "node_modules", "target", "dist", ".vscode", "__pycache__"}
EXT = {".rs", ".c", ".h", ".S", ".s", ".ld", ".in", ".inc", ".toml", ".lean", ".lock", ".cxx", ".cpp", ".hpp"}
AREAS = {"P":9, "B":5, "I":5, "T":8, "F":5, "Q":7, "R":6, "O":4}
VERIFIED = set("P05 P06 P07 B02 B04 I01 I02 F01 F02 R01".split())
MISSING = set("P09 I05 T02 T03 F05 Q03 O02 O03".split())
NA = {"R06", "O04"}
BOARDS = ("f407ve", "g474rc", "h743zi")
PF = ROOT / "tests/performance/results"
HIL = ROOT / "tests/hardware/results"
GAP = ROOT / "docs/ASSURANCE_GAP.md"
CASE = ROOT / "docs/ASSURANCE_CASE.md"
INDEX = RESULTS / "index.json"


def read(path):
    def unique(pairs):
        values = {}
        for k, v in pairs:
            require(k not in values, f"repeated field {k} in {path.name}")
            values[k] = v
        return values
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def result(name):
    return read(RESULTS / (name+".json"))


def local(path):
    require(path.absolute() == path.resolve() and path.is_relative_to(ROOT), "redirected input")
    return path.relative_to(ROOT).as_posix()


def collect(folder, suffixes):
    require(folder.is_dir(), f"missing directory {folder}")
    for path in folder.iterdir():
        if path.name in SKIP:
            continue
        local(path)
        if path.is_dir():
            yield from collect(path, suffixes)
        elif path.is_file() and path.suffix in suffixes:
            yield path


def sdk_tree(history):
    paths = [p for name in (*SDK,SIM) for p in collect(ROOT/name, EXT)]
    files = fingerprints([*paths, *FIXED])
    if history:
        blob = subprocess.check_output(["git", "archive", "--format=tar", SOURCE, "--",
                                        *SDK, SIM, "Cargo.toml", "Cargo.lock"], cwd=ROOT)
        with tarfile.open(fileobj=io.BytesIO(blob)) as tar:
            before = {m.name:sha(tar.extractfile(m).read()) for m in tar if m.isfile()
                      and (Path(m.name).suffix in EXT or m.name in FIXED)}
        require(before == files, "source revision differs from SDK inventory")
        for rev in (PRIOR,START):
            subprocess.run(["git","merge-base","--is-ancestor",rev,SOURCE], cwd=ROOT, check=True)
    def digest(mapping):
        return sha(json.dumps(mapping, sort_keys=True, separators=(",",":")).encode())
    hw = {k:v for k,v in files.items() if not k.startswith(SIM + "/")}
    return [dict(files=len(x), sha256=digest(x)) for x in (hw,files)]


def rehash(mapping):
    require(isinstance(mapping,dict) and mapping, "empty source inventory")
    for name, digest in mapping.items():
        require(local(ROOT / name) == name and re.fullmatch("[0-9a-f]{64}",digest), "invalid local entry")
    actual = fingerprints(mapping)
    changed = [p for p in mapping if actual[p] != mapping[p]]
    require(not changed, "stale input " + str(changed[:3]))


def references(row):
    paths = []
    for link in re.findall(r"\]\(([^ )]+)\)", row):
        name = unquote(link.split("#")[0])
        if not name or name.startswith("https://"):
            continue
        file = (GAP.parent / name).resolve()
        require(file.is_relative_to(ROOT) and file.exists(), "broken trace " + link)
        paths.append(local(file))
    return sorted(set(paths))


def trace(gap, case):
    matrix = {}
    hazards = defaultdict(list)
    reverse = defaultdict(list)
    order = {f"{prefix}{n:02d}" for prefix,last in AREAS.items() for n in range(1,last+1)}
    for line in case.splitlines():
        if re.match(r"^\| H\d\d \|",line):
            _, hazard, _, keys, _, _ = [s.strip() for s in line.split("|")]
            require(hazard not in hazards and keys and set(keys.split()) <= order, "hazard references")
            hazards[hazard] = keys.split()
    require(set(hazards) == {f"H{i:02d}" for i in range(1,7)}, "incomplete hazard groups")
    for line in gap.splitlines():
        if not re.match(r"^\| [A-Z]\d\d \|",line):
            continue
        _, code, status, evidence, limitation, _ = [s.strip() for s in line.split("|")]
        expected = ("已验证" if code in VERIFIED else "未验证" if code in MISSING else
                    "不适用" if code in NA else "部分验证")
        require(code in order and code not in matrix and status == expected, "status drift " + code)
        affected = [h for h, codes in hazards.items() if code in codes]
        refs = references(line)
        require(refs and evidence and limitation and affected, "incomplete trace " + code)
        matrix[code] = dict(status=status, risks=affected, references=refs)
        for path in refs:
            reverse[path].append(code)
    require(order == set(matrix), "missing requirement")
    return {"requirements":matrix, "by_evidence":dict(reverse), "risks":dict(hazards),
            "status_counts":dict(Counter(r["status"] for r in matrix.values()))}


def validate_profiles(targets, admission, binary, deltas, sdk):
    require(targets["protected_release"] is False and targets["automatic_credit"] is False
            and admission["automatic_credit"] is False and deltas["automatic_credit"] is False
            and binary["exhaustive_reachability"] is False and binary["machine_code_proof"] is False
            and binary["maximum_nonpreemptible"] is None, "unsupported release or binary claim")
    require(set(targets["fixtures"]) == set(layers.MCUS) and
            set(admission["fixtures"]) == set(binary["fixtures"]) == set(deltas["observations"]) == set(BOARDS),
            "incomplete platform inventory")
    for board, images in targets["fixtures"].items():
        require(len(images) == 2, "image pair missing")
        dev = board in BOARDS
        for sim, item in enumerate(images):
            require(item["sdk_inputs_digest"] == sdk[sim]["sha256"] and item["simulation"] is bool(sim)
                    and item["status"] == (DEV if dev else "STANDARD")
                    and item["officially_verified"] is False
                    and item["model_theorems"] == (135 if dev else None)
                    and item["cpu_test_terminal"] == (f"RESULT 0 FAULTS {int(dev)}" if sim else None),
                    f"stale SDK, terminal, or status for {board}")
            if sim or not dev:
                require("hardware_record" not in item and "observed_elf" not in item, "misassigned HIL")
        if not dev:
            continue
        f = images[0]
        a, asm = admission["fixtures"][board], binary["fixtures"][board]
        delta = deltas["observations"][board]
        prior, after = delta["revisions"]
        require(prior["source"] == PRIOR and after["source"] == SOURCE
                and delta["different_bytes"] == 33 and len(delta["source_location_words"]) == 32
                and f["applications"] == delta["identical_app_bins"], "stale delta")
        require(a["approved"] is False and a["automatic_credit"] is False and
                a["isolation_review_input_only"] is True and a["status"] == DEV
                and set(a["apps"]) == set(f["applications"]) == {"worker","supervisor"}, "app approval")
        for i,name in enumerate(("worker","supervisor")):
            app = a["apps"][name]
            require(app["origin_reviewed"] is False and app["assumptions_reviewed"] is False
                    and f["applications"][name] == app["bin"]
                    and app["elf"] == delta["identical_files"][f"app_{i}/app.elf"], "app mismatch")
        require(f["same_as_observed_elf"] is True and
                a["firmware_elf"] == f["elf"] == asm["elf"] == after["elf"] == f["observed_elf"]
                and f["bin"] == after["bin"] and f["kernel_load"] == after["kernel"] == a["kernel_load"]
                and f["toolchain"] == a["toolchain"] == delta["identical_files"]["toolchain.json"]
                and f["proof_sha256"] == delta["identical_files"]["proof.json"]
                and a["project"] == delta["identical_files"]["resolved.json"], "cross-image drift")
        for suffix, revision in (("", prior),("-delta", after)):
            file = HIL / f"{board}-lifecycle{suffix}.json"
            require(list(revision["inputs"]) == [local(file)], "unexpected lab input")
            rehash(revision["inputs"])
            report = read(file)
            obs, program = report["observation"], report["program"]
            event, = obs["events"]
            rounds = 37 if board == "h743zi" else 36
            require(report["hardware"] and program["verified"] and not obs["verified_protected"]
                    and not program["verified_protected"] and program["status"] == obs["status"] == DEV
                    and program["elf"] == obs["elf"] == revision["elf"] and obs["matched_elf"]
                    and program["model"] == obs["model"] == a["mcu"] and obs["result"] == "PASS"
                    and obs["delta"] == {"rounds":rounds,"pulse":rounds,"ticks":40*rounds}
                    and obs["halted_for_snapshots"] is (board != "h743zi")
                    and event["generation"] == 1 and event["application"] == "worker"
                    and event["tick"] == 200 and event["kind"] == 6 and event["status"] == 65536
                    and event["pc"] == asm["recorded_udf_pc"], "lifecycle record " + board)
            require(len(obs["snapshots"]) == 2 and all((r["paused"],r["resumed"],r["cleaned"],r["generation"])
                    == (2,2,3,4) for r in obs["snapshots"]), "incomplete observations")


def check_models():
    proof = result("proofs")
    require(not proof["implementation_refinement"] and not proof["hardware_time"]
            and len(proof["modules"]) == 13 and proof["declared_theorems"] == 227,
            "unexpected proof scope")
    names = set()
    for module, entries in proof["modules"].items():
        source = (ROOT / f"proof/{module}.lean").read_text(encoding="utf-8")
        namespace, = re.findall(r"^namespace (\S+)", source, re.M)
        declared = [namespace+"."+name for name in re.findall(r"^theorem ([\w']+)",source,re.M)]
        require(sorted(declared) == sorted(entries) and not names.intersection(entries),
                "theorem inventory " + module)
        names.update(entries)
        for axioms in entries.values():
            require(set(axioms) <= {"propext","Classical.choice","Quot.sound"}, "unapproved axiom")
    require(len(names) == 227, "proof count")
    life = result("lifecycle")
    require(life["identical"] and life["transitions"] == 480 and life["retry_pairs"] == 65792
            and {"SS.Assurance."+k:v for k,v in life["axioms"].items()} == proof["modules"]["SSAssurance"],
            "missing lifecycle evidence")
    schedule = read(PF/"architecture-traces.json")
    rehash(schedule["sources"])
    require(len(schedule["targets"]) == 16 and all(r["ticks"] == 1024 and r["switches"] == 512
            and r["context_error_rejected"] and not r["hardware_verified"] for r in schedule["targets"]),
            "architecture trace scope")
    ready = read(PF/"ready-grid.json")
    rehash(ready["inputs"])
    require(ready["differential_grid"]["agreements"] == 4096 and ready["rust_state_transitions"] == 150000
            and not ready["formal_implementation_correspondence"] and not ready["hardware_wcet"],
            "ready grid scope")
    return len(names)


def incremental_obligations():
    data = result("incremental")
    rehash(data["inputs"])
    model = (RESULTS.parent/"Incremental.lean").read_text(encoding="utf-8")
    names = {"SS.Incremental."+n for n in re.findall(r"^theorem (\w+)", model, re.M)}
    require(names == set(data["axioms"]) and len(names) == 10 and
            all(set(a) <= {"propext","Quot.sound","Classical.choice"} for a in data["axioms"].values()),
            "incremental theorem set")
    require((data["cost_pairs"], data["both_conditional"], data["only_high_conditional"]) == (48,33,15)
            and all(data[k] is False for k in ("automatic_credit","costs_established",
                                               "hardware_deadline_miss_observed")), "incremental scope")
    for case, y in zip(data["mutations"], (6,5), strict=True):
        require(case["declared_cost_ticks"] == [4,y] and case["demand"] == [5,5+y]
                and case["net_supply"] == [8,10] and case["system"] == case["model_inputs"]["system.toml"]
                and case["strict_replay"] == ("SS427" if y == 6 else "conditional")
                and case["earlier_replay"] == (None if y == 6 else "SS426")
                and case["deadline_certificates"] == (1 if y == 6 else 2)
                and case["row_status"] == ["conditional","insufficient" if y == 6 else "conditional"],
                "incremental timing screen")
    return len(names)


def validate_time(timing):
    bounds = timing["unconditional_hardware_bounds"]
    require(len(bounds) == 8 and all(v is None for v in bounds.values())
            and timing["automatic_credit"] is False and timing["applies_to_protected_dev"] is False,
            "unsupported hardware bound")
    require(set(timing["boards"]) == set(BOARDS), "timing platforms")
    for name, entry in timing["boards"].items():
        analytic = entry["conditional_example"]
        require(analytic["supply_ticks"]["Adjust_Run"]["margin"] == 0
                and analytic["conditional_stop_ns"] == (3673317 if name == "h743zi" else 3673267),
                "conditional margin or rounding changed")
        for case,elf in entry["measured"]["historical_standard_elf"].items():
            source = read(HIL / f"{name}-{case}-cycles.json")
            require(source["program"]["elf"] == elf == source["observation"]["elf"]
                    and source["observation"]["matched_elf"], "time image mismatch")


def static_review():
    row, flags = result("review"), result("c_coverage")["runs"]
    totals = row["counts"]
    for label, key in (("functions","functions_sha256"),("unsafe_asm","unsafe_asm_sha256")):
        raw = (RESULTS/(label+".csv")).read_bytes()
        require(sha(raw) == row[key], label + " changed")
        data = list(csv.DictReader(io.StringIO(raw.decode())))
        for scope, info in totals.items():
            scoped = [r for r in data if r["scope"] == scope]
            if label == "functions":
                vals = [int(r["estimate"]) for r in scoped]
                require(len(vals) == info["functions"] and max(vals) == info["max"]
                        and sum(v>15 for v in vals) == info["over15"], "complexity input")
            else:
                require(Counter(r["review_kind"] for r in scoped) == info["review"], "unsafe inventory")
    sizes = (sum(t["functions"] for t in totals.values()), sum(t["over15"] for t in totals.values()),
             sum(sum(t["review"].values()) for t in totals.values()))
    require(sizes == (1105,105,249) and totals["common"]["max"] == 15, "review counts")
    for k, pair in {"memory":(0,0), "community_example":(2,2), "shell_1":(92,93), "shell_2":(93,93)}.items():
        stat = flags[k]["summary"]["mcdc"]
        require((stat["covered"],stat["count"]) == pair, "coverage scope")
    require(flags["shell_1"]["missed_mcdc_line_column"] == [[255,41]], "missing condition")
    host = result("host")
    require(host["passed"] == sum(host["tests"].values()) == 177 and
            host["failed"] == host["ignored"] == host["filtered"] == 0, "host results")
    names = [name for name,n in host["tests"].items() for _ in range(n)]
    require(sha("\n".join(sorted(names)).encode()) == host["test_names_sha256"], "host test inventory")
    examples = result("examples")
    expected = {(e,t) for e in "driver shell dynamic rust_dynamic ipc telemetry".split()
                for t in ("simulation","build")}
    require(len(examples) == len(expected) and {(e["example"],e["output"]) for e in examples} == expected
            and all(e["consistency"] == "IMAGE_CONSISTENT" and not e["hardware_verified"] for e in examples),
            "sample scope")
    return dict(functions=sizes[0], over15=sizes[1], review_sites=sizes[2], host_passed=host["passed"])


def provenance(targets):
    for file in ("admission","binary","c_coverage","campaign","drivers","host","lifecycle","privileged","specimens","targets"):
        rehash(result(file)["inputs"])
    for name in ("proofs","timing"):
        rehash(result(name)["sources"])
    privileged.replay(result("privileged"),result("binary"))
    specimens.replay(result("specimens"),targets,result("admission"))
    rehash(result("review")["files"])
    rehash(result("delta")["tool"])
    data = result("layers")
    model = data["model"]
    rehash(model["files"])
    require(layers.snapshot(model) == data and len(data["keys"]) == 56, "inconsistent layer evidence")
    for board, pair in model["fixtures"].items():
        for sim, item in enumerate(pair):
            rehash(item["fixture_sources"])
            require({k:v for k,v in item.items() if k != "fixture_sources"} == targets["fixtures"][board][sim],
                    "integration drift")
    drivers = result("drivers")
    require(drivers["contracts"] == model["contracts"] == read(RESULTS.parent/"driver_contracts.json")
            and drivers["interfaces"] == model["interfaces"] and len(drivers["interfaces"]) == 26
            and drivers["runtime_dispatch_proven"] is False and drivers["wcet_proven"] is False
            and len(drivers["contracts"]) == 10 and all(v["wcet"] is None for v in drivers["contracts"].values()),
            "driver drift")
    dependencies = read(ROOT/"docs/dependencies.json")
    require([len(dependencies[k]) for k in ("cargo","npm","webview","esptool","review")] == [63,33,1,17,3],
            "dependency snapshot changed")
    campaign = result("campaign")
    require(campaign["negative_controls"] == 48 and campaign["irq_field_controls"] == 19
            and not campaign["executed_campaigns"] and campaign["satisfies_24h"] is False
            and campaign["qualified"] is False, "long experiments are not part of this campaign")


def negative_tests(gap, case, args):
    from copy import deepcopy
    def deny(fn, *params):
        try:
            fn(*params)
        except ValueError:
            return
        raise AssertionError("invalid cross-reference accepted")
    deny(trace, gap.replace("| P01 | 部分验证", "| P01 | 已验证"), case)
    deny(trace, gap.replace("| P07 |", "| X07 |"), case)
    deny(trace, gap, case.replace("P01 ", "Z99 ",1))
    for key in ("applies_to_protected_dev","automatic_credit","unconditional_hardware_bounds"):
        timing = result("timing")
        if key == "unconditional_hardware_bounds":
            timing[key]["external_irq_response"] = 0
        else:
            timing[key] = True
        deny(validate_time, timing)
    for i in range(7):
        values = deepcopy(args)
        target, dossiers, assembly, delta, sdk = values
        if i == 0:
            target["fixtures"]["g474rc"][0]["same_as_observed_elf"] = False
        if i == 1:
            dossiers["fixtures"]["h743zi"]["approved"] = True
        if i == 2:
            assembly["fixtures"]["f407ve"]["elf"] = "a"*64
        if i == 3:
            delta["observations"]["g474rc"]["revisions"][1]["source"] = PRIOR
        if i == 4:
            sdk[1]["sha256"] = sdk[0]["sha256"]
        if i == 5:
            target["fixtures"]["f103c8"][1]["hardware_record"] = "not measured"
        if i == 6:
            dossiers["fixtures"]["f407ve"]["apps"]["worker"]["bin"] = "0"*64
        deny(validate_profiles, *values)
    return 13


def inventory(matrix):
    docs = ["README.md","CONTRIBUTING.md","docs/ASSURANCE_GAP.md","docs/ASSURANCE_CASE.md",
            "docs/SAFETY_MANUAL.md","docs/KNOWN_ISSUES.md","docs/LONG_VERIFICATION.md",
            "docs/PROTECTED.md","docs/VERIFICATION.md","docs/DRIVER_PACKAGES.md","docs/QUICKSTART.en.md",
            "docs/dependencies.json","scripts/dependencies.py","tests/hardware/README.md",
            "scripts/check-review.py","docs/EXAMPLE_RESULTS.md","docs/ASSURANCE_GAP.html","docs/REVIEW.html"]
    paths = {ROOT / s for s in docs}
    paths.update(ROOT / s for s in matrix["by_evidence"] if (ROOT / s).is_file())
    paths.update(HIL.glob("*.json"))
    paths.update(PF.glob("*.json"))
    paths.update(collect(RESULTS.parent, {".md",".py",".lean",".json",".csv",".txt",".lock",".in",".cjs"}))
    paths.update(p for p in (ROOT/"docs/licenses").rglob("*") if p.is_file())
    for name in ("driver","shell","dynamic","rust_dynamic","ipc","telemetry","incremental"):
        paths.update(collect(ROOT/"examples"/name, EXT))
    paths.discard(INDEX)
    return fingerprints(paths)


def report(history):
    sdk = sdk_tree(history)
    gap, case = [p.read_text(encoding="utf-8") for p in (GAP,CASE)]
    matrix = trace(gap,case)
    args = [result(name) for name in ("targets","admission","binary","delta")] + [sdk]
    validate_profiles(*args)
    validate_time(result("timing"))
    provenance(args[0])
    metrics = static_review()
    metrics["named_model_theorems"] = check_models()
    metrics["supplementary_incremental_theorems"] = incremental_obligations()
    metrics["hardware_records"] = len(list(HIL.glob("*.json")))
    require(metrics["hardware_records"] == 145 and SOURCE in gap, "baseline drift")
    controls = negative_tests(gap,case,args)
    return {"schema":1, "scope":"development evidence only, no automatic approval",
            "revision":{"before":START,"initial_lifecycle":PRIOR,"firmware_inputs":SOURCE},
            "sdk_inputs":{"firmware":sdk[0],"simulation":sdk[1]},
            "approved":False, "automatic_credit":False, "hardware_wcet_proven":False,
            "metrics":metrics, "negative_controls":controls, **matrix, "files":inventory(matrix)}


def main(options):
    require(__debug__, "run without -O")
    data = report(options.history)
    if not options.write and INDEX.exists():
        old = read(INDEX)["files"]
        change = [k for k in sorted(old.keys() | data["files"].keys()) if old.get(k) != data["files"].get(k)]
        require(not change, "review changed evidence first " + str(change[:12]))
    from view import VIEW, render
    require(VIEW.read_bytes() == render(GAP.read_text(encoding="utf-8"), data), "stale HTML review page")
    if options.write:
        require(options.history, "confirm SDK revision with --history when issuing a new snapshot")
    save("index.json", data, not options.write)
    print(f"PASS {len(data['requirements'])} checks mapped to 6 risk groups, {len(data['files'])} files,"
          " SDK, image and evidence references, 13 denial controls. No release credit.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="refresh the index only after review")
    mode.add_argument("--check", action="store_true", help="default, read-only comparison")
    cli.add_argument("--history", action="store_true", help="also compare SDK to the full Git history")
    main(cli.parse_args())
