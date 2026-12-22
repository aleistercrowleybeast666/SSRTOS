"""Assemble or check host reports, including unsuccessful earlier attempts."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import runpy
import tomllib

import baseline
import replay
from replay import require

ROOT = baseline.ROOT
DEFAULT = baseline.DEFAULT.parent
RUNNER = ROOT / "scripts/check-cortex-m.py"
EXTRA = ROOT / "scripts/check-runtime.py"
RUNTIME = runpy.run_path(str(EXTRA))["GROUPS"]
GROUPS = {**runpy.run_path(str(RUNNER))["GROUPS"], **RUNTIME}
COMMANDS = {c: group for group, commands in GROUPS.items() for c in commands}
EXAMPLES, STARTERS = GROUPS["templates"]
PHYSICAL = {"f103_adc", "sd_read", "sd_fat", "stepped_io"}
GENERIC = ("minimal", "components", "bus", "mixed", "rust_app", "services", "control_loop",
           "protected_records")
MCUS = ("STM32F407VET6", "STM32G474RCT6", "STM32H743ZIT6", "STM32F103C8T6")
STARTER_PATTERN = r"PASS ([a-z_0-9]+) (STM32[A-Z0-9]+) (\d+) (\d+) ([a-f0-9]{64})"
STARTER_END = "PASS 25 starter configurations, defaults, unsupported migrations and existing files"


# The historical command set stays immutable. New tests use the same runner
# and validation rules but have their own coverage list and artifact.
CURRENT = DEFAULT / "engineering-host.json"
EXAMPLE_RUN = "tests/host/all_examples.py --stm32 --temporary --output target/reconcile/checks/new-templates/STM32.json"
ADDITIONAL = {
    "development": [
        "tests/host/source_editor.py",
        "tests/host/clock_tree.py --elf",
        "tests/host/vendor.py",
        "tests/host/build_routes.py",
        "tests/host/ioc_roundtrip.py",
        "tests/host/demo_io.py",
        "tests/host/service_io.py --integration",
        "tests/host/kit.py",
    ],
    "records": [
        "scripts/check-review.py --records-only --assurance",
        "tests/acceptance/replay.py --json",
        "tests/acceptance/history.py --previous",
        "tests/acceptance/physical.py",
        "tests/acceptance/demos_live.py",
        "tests/acceptance/measured.py --check",
        "tests/acceptance/protection_runs.py --check --negative",
    ],
    "archive-extensions": [
        "tests/acceptance/physical.py --file tests/acceptance/validation/clock-m7.json",
        "tests/acceptance/demos_live.py --case display_demo",
        "tests/acceptance/demos_live.py --case storage_demo",
        "tests/acceptance/demos_live.py --case scratch",
        "tests/acceptance/demos_live.py --case media",
        "tests/acceptance/coverage_c.py --check",
    ],
    "gui": [
        "node tests/host/studio.cjs --code",
        "node tests/host/studio.cjs --cortex-m",
        "node tests/host/studio.cjs --ports --devices",
        "node tests/host/studio.cjs --impact",
        "node tests/host/studio.cjs --budget-trace",
        "node tests/host/studio.cjs --port-check",
    ],
    "new-templates": [EXAMPLE_RUN, STARTERS],
}
REQUIRED = {c: g for c, g in COMMANDS.items() if g not in ("templates", "records")}
REQUIRED.update({c: "current" for commands in ADDITIONAL.values() for c in commands})
CURRENT_MCUS = (*MCUS, "STM32F407VGT6", "STM32F407ZET6", "STM32G474RET6")
CURRENT_GENERICS = (*GENERIC, "multiboard_demo")
CURRENT_END = STARTER_END.replace("25 starter", "31 starter")


def sha_file(path):
    return sha256(path.read_bytes()).hexdigest()


def stdout_match(item, lines):
    """Check extracted printed rows against the bytes observed by the host runner."""
    require(any(sha256((end.join(lines) + end).encode()).hexdigest() == item["stdout_sha256"]
                for end in ("\r\n", "\n")), "stdout mismatch " + item["command"])


EXAMPLE_SCRIPT = "tests/host/all_examples.py"
OLD_EXAMPLES = "e205ad7b7206998ee338b753cb638b035f3b42c61947fb9950cd57e2e65e0bbc"


def historical_runner(path, expected):
    # Only the original 42-template campaign may use this exact predecessor.
    # Reconstruct it without changing other predicates or accepting arbitrary edits.
    if path == EXAMPLE_SCRIPT and expected == OLD_EXAMPLES:
        new = b'len(names) == 43 and {"multiboard_demo", "display_demo", "storage_demo", "dual_storage"}'
        old = b'len(names) == 42 and {"multiboard_demo", "display_demo", "storage_demo"}'
        raw = (ROOT / path).read_bytes()
        return raw.count(new) == 1 and sha256(raw.replace(new, old)).hexdigest() == expected
    return sha_file(ROOT / path) == expected


def check_checks(sessions, *, commands=COMMANDS):
    """Use last attempt by start time. Never select the last *successful* one."""
    latest = {}
    seen = set()
    for batch in sessions:
        require(batch["schema"] == 1 and batch["board_execution"] is False
                and re.fullmatch("[0-9a-f]{40}", batch["git"])
                and batch["runner"] == sha_file(RUNNER) and batch["checks"], "runner mismatch")
        if "retry" in batch:
            require(batch["retry"] == sha_file(ROOT / "scripts/recheck.py"), "rerun script changed")
        for row in batch["checks"]:
            command = row["command"]
            if row["group"] in RUNTIME:
                require(batch["extension"] == sha_file(EXTRA), "additional runtime checks changed")
            start, end = replay.utc(row["started"]), replay.utc(row["ended"])
            require(row["group"] == commands.get(command) and command in commands and start <= end
                    and (command, start) not in seen, "ambiguous attempt " + command)
            seen.add((command, start))
            require(row["status"] in {"PASS", "FAIL", "UNKNOWN"}, "unknown status tag")
            if row["status"] != "UNKNOWN":
                require(type(row["exit_code"]) is int and (row["exit_code"] == 0) == (row["status"] == "PASS")
                        and all(replay.digest(row[k]) for k in ("stdout_sha256", "stderr_sha256")),
                        "inconsistent process result " + command)
            if command not in latest or start > replay.utc(latest[command]["started"]):
                latest[command] = row
    require(commands.keys() == latest.keys(), "missing commands " + str(sorted(commands.keys() - latest.keys())))
    for name, row in latest.items():
        script = name.split()[0]
        if script.endswith(".py"):
            require(historical_runner(script, row["script_sha256"]), "test has changed " + script)
        if row["status"] == "PASS" and name.startswith("cargo test "):
            counts = row["rust_tests"]
            require(counts["failed"] == 0 and counts["passed"] > 0, "unexpected Rust results")
    return latest


def check_starters(rows, item, current=False):
    generic, mcus = (CURRENT_GENERICS, CURRENT_MCUS) if current else (GENERIC, MCUS)
    expected = {(t, m) for t in generic for m in mcus[:len(mcus) if t == "minimal" else 3]}
    require(len(rows) == len(expected) and {(r["template"], r["mcu"]) for r in rows} == expected,
            "missing starter target")
    lines = []
    for row in rows:
        require(replay.digest(row["elf"]) and min(row["flash"], row["ram"]) > 0, "bad starter")
        lines.append("PASS {template} {mcu} {flash} {ram} {elf}".format(**row))
    stdout_match(item, lines + [CURRENT_END if current else STARTER_END])


def check_templates(images, item, current=False):
    builds, sims = {}, {}
    for row in images:
        name = row["example"]
        require(re.fullmatch("[a-z0-9_]+", name) and row["target"].startswith(("STM32F103", "STM32F407",
                "STM32G474", "STM32H743")) and row["mode"] in ("Standard", "Protected")
                and row["output"] in ("build", "simulation") and row["artifact"] == "PASS"
                and row["consistency"] == "IMAGE_CONSISTENT" and replay.digest(row["elf_sha256"])
                and replay.digest(row["bin_sha256"]) and min(row["flash_programmed"], row["ram_reserved"]) > 0,
                "bad template " + name)
        if row["mode"] == "Protected":
            require(row["theorems"] > 0 and row["status"] == "PROTECTED", "missing Protected checks")
        group = builds if row["output"] == "build" else sims
        require(name not in group, "duplicate template " + name)
        group[name] = row
    hardware_only = PHYSICAL | {"storage_demo"} if current else PHYSICAL
    counts = (43, 38) if current == "alpha" else ((42, 37) if current else (39, 35))
    require((len(builds), len(sims)) == counts and set(sims) == set(builds) - hardware_only, "template set")
    if current == "alpha":
        require("dual_storage" in sims and builds["dual_storage"]["mode"] == "Protected", "missing dual storage")
    if current:
        require({"multiboard_demo", "display_demo", "storage_demo"} <= set(builds), "missing demonstration")
    lines = []
    for name in sorted(builds):
        for group in (builds, sims):
            if name not in group:
                lines.append(f"PASS {name} device initialization requires hardware (SS512)")
                continue
            row = group[name]
            require(all(row[k] == builds[name][k] for k in ("mode", "target")), "different target for " + name)
            lines.append("PASS {example} {output} {flash_programmed} B code, {ram_reserved} B RAM, "
                         "{theorems} theorems".format(**row))
    stdout_match(item, lines + [f"Verified {len(images)} images"])
    return builds, sims


def template_inputs(rows):
    sources = {}
    for name in sorted({r["example"] for r in rows}):
        require(re.fullmatch("[a-z0-9_]+", name), "bad template source path")
        folder = ROOT / "examples" / name
        files = [f for f in folder.rglob("*") if f.suffix in (".toml", ".c", ".h", ".rs")
                 and not any(s.startswith(".") for s in f.relative_to(folder).parts)]
        require((folder / "system.toml") in files and (folder / "hardware.toml") in files,
                "missing template source " + name)
        sources.update({p.relative_to(ROOT).as_posix(): sha_file(p) for p in files})
    return sources


def check_details(latest, details):
    expected = {Path(c.split()[0]).stem for c, row in latest.items()
                if c.endswith("--json") and row["status"] == "PASS"}
    require(expected == set(details), "missing structured results")
    for command, item in latest.items():
        if not command.endswith("--json") or item["status"] != "PASS":
            continue
        key = Path(command.split()[0]).stem
        result = details[key]
        require(baseline.identity(result) == item["result_sha256"], "invalid " + key)
        if key == "check-port-sources":
            require(result["firmware_execution"] == "N/A" and result["lean_execution"] == "N/A"
                    and result["hardware_status"] == "UNKNOWN" and result["status"] == "PASS",
                    "static port check scope changed")
        elif key == "replay":
            records = baseline.reference()
            require(result["recorded"] == Counter(r["observation"]["result"] for r in records.values())
                    and result["board_execution"] is False and result["replay"] == "PASS"
                    and result["files"] == len(replay.catalog(replay.CHECKPOINTS)), "different archive")
        elif key.endswith("_model"):
            baseline.file_map(ROOT, result["sources"], key)
            require(result["rows"] > 0 and (result["status"] == "PASS" if key == "ram_model"
                    else result["identical"] is True), "missing model agreement " + key)


def check_pack(pack, current=False):
    manifest = pack["host"]
    require(manifest["schema"] == "ssrtos-host-v1", "wrong host report")
    latest = check_checks(manifest["sessions"], commands=REQUIRED if current else COMMANDS)
    examples = EXAMPLE_RUN if current else EXAMPLES
    check_details(latest, {k: v for k, v in pack.items() if k not in ("host", "STM32", "starters")})
    require(all(latest[c]["status"] == "PASS" for c in (examples, STARTERS)),
            "a passing template batch is required to attest the template tables")
    check_starters(pack["starters"], latest[STARTERS], current)
    check_templates(pack["STM32"], latest[examples], current)
    require(manifest["examples"] == template_inputs(pack["STM32"]), "template inputs changed")
    require(manifest["artifacts"] == {k: baseline.identity(v) for k, v in pack.items() if k != "host"},
            "invalid attachments")
    return latest


def read_pack(directory=DEFAULT):
    host = replay.read(directory / "host.json")
    result = {"host": host}
    for name in host["artifacts"]:
        require(re.fullmatch("[a-zA-Z0-9_-]+", name) and name != "host", "bad attachment")
        result[name] = replay.read(directory / (name + ".json"))
    return result


def collect(directories, examples, log, current=False):
    sessions = [replay.read(d / "checks.json") for d in directories]
    latest = check_checks(sessions, commands=REQUIRED if current else COMMANDS)
    raw = log.read_text(encoding="utf-8-sig").splitlines()
    starters = []
    for line in raw:
        match = re.fullmatch(STARTER_PATTERN, line)
        if match:
            name, mcu, flash, ram, elf = match.groups()
            starters.append(dict(template=name, mcu=mcu, flash=int(flash), ram=int(ram), elf=elf))
    require(raw.count(CURRENT_END if current else STARTER_END) == 1, "incomplete or concatenated starter output")
    bundle = {"STM32": replay.read(examples), "starters": starters}
    for d, batch in zip(directories, sessions, strict=True):
        if "retry" in batch:
            require(batch["retry"] == sha_file(ROOT / "scripts/recheck.py"), "rerun script changed")
        for row in batch["checks"]:
            if row is latest[row["command"]] and "result_sha256" in row:
                key = Path(row["command"].split()[0]).stem
                bundle[key] = replay.read(d / (key + ".json"))
    bundle["host"] = dict(schema="ssrtos-host-v1", sessions=sessions,
                          examples=template_inputs(bundle["STM32"]),
                          artifacts={k: baseline.identity(v) for k, v in bundle.items()})
    return bundle


def run_group(name, folder):
    """Use the existing runner with an isolated log directory and no access to probes."""
    runner = runpy.run_path(str(RUNNER))
    folder.mkdir(parents=True, exist_ok=False)
    data = dict(schema=1, runner=sha_file(RUNNER), git=runner["revision"](), board_execution=False, checks=[])
    for cmd in ADDITIONAL[name]:
        row = runner["run"](cmd, folder)
        data["checks"].append(dict(group="current", **row))
        (folder / "checks.json").write_text(json.dumps(data, sort_keys=True, indent=2) + "\n",
                                            "utf8", newline="\n")
    if not all(row["status"] == "PASS" for row in data["checks"]):
        raise SystemExit("incomplete host group")


DEVICE = DEFAULT / "device-host.json"
DEVICE_COMMANDS = {
    "cargo fmt --all -- --check": "retirement",
    "tests/acceptance/retirement.py": "retirement",
    "tests/acceptance/controller_case.py --negative": "retirement",
    "tests/acceptance/dma_cache.py --negative": "retirement",
}
HOST_ORIGINAL = "b6171f091c00027e49be8e582abce5030d5512a2eef1d56087dd69bd7aa553a6"



ALPHA = ROOT / "tests/alpha/results"
UPDATED = {
    "tests/host/cli_help.py", "tests/host/port_static.py --rust --cross",
    "scripts/check-port-sources.py --rust --cross --json", "tests/acceptance/dma_model.py --glue --json",
    "tests/acceptance/controller_case.py --negative", "tests/acceptance/dma_cache.py --negative",
}


def attach_alpha(pack, delta):
    """Bind affected rechecks without replacing any earlier attempt."""
    batch = replay.read(ALPHA / "host-update.json")
    require(baseline.identity(delta) == "bd9f8bf7a041c103232e019b663dc0b9b8fbca6e6633dc7469805f848c89dfb2"
            and baseline.identity(batch) == "570b4a7fe99ecd86c419f9c89ae39b4304f2a5d809ded0826d3b44b4009d5199"
            and len(batch["checks"]) == len(UPDATED)
            and {r["command"] for r in batch["checks"]} == UPDATED, "unreviewed host supplement")
    commands = {**REQUIRED, **DEVICE_COMMANDS}
    verified = check_checks([batch], commands={k: commands[k] for k in UPDATED})
    require(all(r["status"] == "PASS" for r in verified.values()), "host supplement failed")
    coverage = replay.read(ALPHA / "host-coverage.json")
    refreshed = replay.read(ALPHA / "host-coverage32.json")
    cmd = "tests/acceptance/coverage_c.py --check"
    require(baseline.identity(coverage) == "e44947f149536e776215ecdef2ed432401412b77e9d96e502b08374a6fd42cc9"
            and baseline.identity(refreshed) == "8d4496bdea5600dcfefee7b0e2670277142f8a2c5aaa924db3ad94e8f81e5868"
            and len(refreshed["checks"]) == 1 and refreshed["checks"][0]["status"] == "PASS"
            and check_checks([coverage, refreshed], commands={cmd: REQUIRED[cmd]})[cmd] == refreshed["checks"][0],
            "unreviewed storage coverage")
    pack["host"]["sessions"].extend([coverage, refreshed])
    pack["host"]["sessions"].append(dict(batch, checks=[
        row for row in batch["checks"] if row["command"] in REQUIRED]))
    ports = replay.read(ALPHA / "host-ports34.json")
    suite = {cmd: REQUIRED[cmd] for cmd in UPDATED & REQUIRED.keys() if REQUIRED[cmd] == "ports"}
    require(baseline.identity(ports) == "aed67d0b139c867fc92f974b09165301ef3be498d59776408f785fc9faee2b23"
            and len(ports["checks"]) == len(suite) == 2
            and all(row["status"] == "PASS" for row in check_checks([ports], commands=suite).values()),
            "incomplete port recheck")
    pack["host"]["sessions"].append(ports)
    kit = replay.read(ALPHA / "host-kit34.json")
    cmd = "tests/host/kit.py"
    require(baseline.identity(kit) == "9514fe2d5d0aeae5b9d6916825d49df13124ce689afb095ee18a6870d3170de6"
            and check_checks([kit], commands={cmd: REQUIRED[cmd]})[cmd]["status"] == "PASS",
            "unreviewed package check")
    pack["host"]["sessions"].append(kit)
    delta["supplement"] = dict(batch, checks=[
        row for row in batch["checks"] if row["command"] in DEVICE_COMMANDS])
    for key, path in (("dma_model", "dma_model"), ("check-port-sources", "ports")):
        previous, updated = pack[key], replay.read(ALPHA / (path + ".json"))
        if key == "dma_model":
            require(dict(previous, sources=updated["sources"]) == updated, "changed DMA model result")
        else:
            earlier, updated = updated, replay.read(ALPHA / "ports34.json")
            require(baseline.identity(updated) == "05394f83c1e7ae2234613a28370395562f108f530270ba9a9b965eee9a8ed394"
                    and dict(earlier, checks=dict(earlier["checks"], inputs=updated["checks"]["inputs"])) == updated,
                    "unreviewed change to port results")
            import sys
            sys.path.insert(0, str(ROOT / "scripts"))
            try:
                checker = runpy.run_path(str(ROOT / "scripts/check-port-sources.py"))
                checks = updated["checks"]
                require(dict(previous, checks=checks) == updated
                        and checks["inputs"]["evidence"] == checker["digest"](ROOT)
                        and checks["checker"]["evidence"] == checker["checker_id"]()
                        and {k: v["status"] for k, v in previous["checks"].items()}
                        == {k: v["status"] for k, v in checks.items()}, "port evidence changed")
            finally:
                sys.path.pop(0)
        pack[key] = updated
        pack["host"]["artifacts"][key] = baseline.identity(updated)


def device_pack():
    """Keep earlier attempts immutable and replace only explicitly rerun attachments."""
    import revision
    base = replay.read(CURRENT)
    delta = replay.read(DEVICE)
    require(baseline.identity(base) == HOST_ORIGINAL == delta["base"]
            and delta["schema"] == "ssrtos-device-host-1" and delta["sdk"] == revision.CURRENT
            and delta["revision"] == revision.PIN
            and delta["affected"]["git"] == revision.PIN, "different original or SDK")
    require(len(delta["affected"]["checks"]) == 23 and delta["details"].keys() ==
            {"check-port-sources", "dma_model"}, "incomplete device reruns")
    require(base["host"]["artifacts"] == {k: baseline.identity(v) for k, v in base.items() if k != "host"},
            "invalid original artifacts")
    for name, entry in delta["details"].items():
        base[name] = entry
        base["host"]["artifacts"][name] = baseline.identity(entry)
    recheck = delta["replay"]
    require([r["command"] for r in recheck["checks"]] == ["tests/acceptance/protection_runs.py --check --negative"],
            "missing replay of renewed traces")
    base["host"]["sessions"].extend([delta["affected"], recheck])
    attach_alpha(base, delta)
    return base, delta


def device_checks(pack, delta):
    import revision
    sdk = revision.device_sdk()
    latest = check_pack(pack, current=True)
    for row in delta["affected"]["checks"]:
        if row["command"] not in UPDATED | {"tests/acceptance/coverage_c.py --check"}:
            require(latest[row["command"]] == row, "stale supplemental check")
    extra = check_checks([delta["additional"], delta["supplement"]], commands=DEVICE_COMMANDS)
    require(len(delta["additional"]["checks"]) == len(extra), "duplicate supplemental commands")
    stdout_match(extra["tests/acceptance/retirement.py"], [
        b + " PASS GPIO generation 4, no implicit writes, 32 TIM polls, CAN checked, restart blocked"
        for b in ("f407", "g474", "h743")])
    require(extra["cargo fmt --all -- --check"]["stdout_sha256"] == sha256(b"").hexdigest(),
            "unexpected formatter output")
    require(all(r["status"] == "PASS" for r in extra.values()), "failed device checks")
    require(delta["inputs"].keys() == {"tests/acceptance/fixtures/retirement.rs", "tests/host/all_examples.py",
            "tests/hardware/swd.py", "tests/hardware/guard.py", "Cargo.toml", "Cargo.lock"},
            "incomplete host input set")
    require(historical_runner(EXAMPLE_SCRIPT, delta["inputs"][EXAMPLE_SCRIPT]), "template runner changed")
    baseline.file_map(ROOT, {k: v for k, v in delta["inputs"].items() if k != EXAMPLE_SCRIPT},
                      "additional test inputs")
    check_relocation(sdk, latest, delta["relocation"])
    # Rebuild every shipped template that contains stock hardware devices.
    # No credit for external devices from this host-only exercise.
    names = {r["example"] for r in pack["STM32"] if r["output"] == "build" and
             tomllib.loads((ROOT / "examples" / r["example"] / "hardware.toml").read_text("utf8")).get("devices")}
    require(len(names) == 12, "different device declarations")
    names.add("f103")  # Additional empty-device legacy layout.
    original = {(r["example"], r["output"]): r for r in pack["STM32"] if r["example"] in names}
    rebuilt = {(r["example"], r["output"]): r for r in delta["templates"]}
    require(len(names) == 13 and len(rebuilt) == len(delta["templates"]) == 21
            and original == rebuilt, "different or incomplete template rerun")
    return {**latest, **extra}


def check_relocation(sdk, latest, record=None):
    a = replay.read(DEFAULT / "relocation-current.json") if record is None else record
    require(a["schema"] == 1 and len(a["pairs"]) == 2 and
            a["negative"] == latest["tests/host/build_routes.py"], "missing relocation controls")
    for item, (mode, mcu) in zip(a["pairs"], [("Standard", "STM32G474RCT6"), ("Protected", "STM32F407VET6")]):
        pair = item["pair"]
        require(item["sdk"] == baseline.identity(sdk) and pair["mode"] == mode and item["mcu"] == mcu
                and item["unexpected_header"] == "rejected" and pair["classification"] == "roots_changed"
                and pair["inputs"] == baseline.identity({"sdk": sdk, "project": item["project"]})
                and pair["hardware"] == "N/A" and pair["rows"] > 0
                and all(replay.digest(pair[k]) for k in ("config", "flags", "elf", "toolchain")),
                "incorrect relocation result")
        if record is not None:
            import revision
            data = revision.active()
            name = "g474rc-timer" if mode == "Standard" else "f407ve-quota"
            row, extra = data["runs"][name], data["extra"][name]
            require(item["key"] == name and item["code"] == "SS454" and row["project"] == item["project"]
                    and pair["elf"] == row["elf"] and pair["inputs"] == row["source"]["inputs"]
                    and pair["flags"] == extra["route"]["canonical"] and pair["rows"] == extra["route"]["rows"]
                    and pair["toolchain"] == row["source"]["toolchain"] and pair["config"] == row["config"],
                    "pair differs from fresh builds")
        elif mode == "Protected":
            data = replay.read(DEFAULT / "reference-builds.json")
            ref = data["runs"]["f407ve-quota"]
            require(pair["config"] == ref["config"] and pair["elf"] == ref["elf"] and
                    pair["flags"] == data["extra"]["f407ve-quota"]["route"]["canonical"] and
                    pair["toolchain"] == ref["source"]["toolchain"], "quota fixture differs")


def current_report(opts):
    if not opts.collect:
        pack, delta = device_pack()
        latest = device_checks(pack, delta)
        pack["host"]["sessions"].extend([delta["additional"], delta["supplement"]])
        return pack, latest
    require(not CURRENT.exists(), "will not replace the host baseline")
    pack = collect(opts.collect, opts.examples, opts.starter_log, current=True)
    latest = check_pack(pack, current=True)
    sdk = replay.read(DEFAULT / "reference-builds.json")["sdk"]
    baseline.file_map(ROOT, sdk, "sdk")
    check_relocation(sdk, latest)
    if opts.collect:
        with CURRENT.open("x", encoding="utf8", newline="\n") as f:
            json.dump(pack, f, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            f.write("\n")
    return pack, latest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--current", action="store_true", help="use the current evidence set, including the new templates")
    parser.add_argument("--run", choices=sorted(ADDITIONAL), help="execute one group in a clean results directory")
    parser.add_argument("--directory", type=Path)
    parser.add_argument("--collect", type=Path, nargs="+", help="one or more output directories from check-cortex-m")
    parser.add_argument("--examples", type=Path, default=ROOT / "target/acceptance/STM32.json")
    parser.add_argument("--starter-log", type=Path)
    opts = parser.parse_args()
    if not __debug__ or bool(opts.collect) != bool(opts.starter_log):
        parser.error("enable assertions and supply --collect and --starter-log together")
    if opts.run:
        if opts.collect or opts.current or not opts.directory:
            parser.error("--run needs its own --directory and cannot also collect or verify")
        return run_group(opts.run, opts.directory)
    if opts.current:
        if opts.directory:
            parser.error("--current uses its own single file")
        pack, latest = current_report(opts)
    else:
        opts.directory = opts.directory or DEFAULT
        pack = collect(opts.collect, opts.examples, opts.starter_log) if opts.collect else read_pack(opts.directory)
        latest = check_pack(pack)
    if opts.collect and not opts.current:
        opts.directory.mkdir(exist_ok=True, parents=True)
        paths = {k: opts.directory / (k + ".json") for k in pack}
        require(not any(p.exists() for p in paths.values()), "use a new or unpopulated output directory")
        for key, path in paths.items():
            with path.open("x", encoding="utf8", newline="\n") as file:
                json.dump(pack[key], file, indent=2, sort_keys=True)
                file.write("\n")
    all_rows = [r for batch in pack["host"]["sessions"] for r in batch["checks"]]
    counts = Counter(r["status"] for r in latest.values())
    print("Attempts", dict(Counter(r["status"] for r in all_rows)), "latest", dict(counts))
    if set(counts) != {"PASS"}:
        raise SystemExit("incomplete host acceptance")


if __name__ == "__main__":
    main()
