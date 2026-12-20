"""Four source-evidence scopes and per-fixture integration review. Offline, no automatic credit."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
from common import ROOT, RESULTS, fingerprints, require, run, save, sha

MCUS = {
    "f103c8": ("M3", "stm32f103c8", "f103"),
    "f407ve": ("M4", "stm32f407vg", "f407"),
    "g474rc": ("M4", "stm32g474re", "g474"),
    "h743zi": ("M7", "stm32h743zi", "h743"),
}
COMMON = ("core", "kernel", "app", "comm", "dynamic", "service", "multicore", "sdk",
          "tools/config", "tools/cli", "tools/verify", "tools/port", "tools/profiles", "proof")
SOURCE_ROOTS = (*COMMON, "arch/arm", "driver", "platform/stm32", "platform/database",
                "Cargo.toml", "Cargo.lock")
RULE = "source-review-v1"
EXT = {".c", ".h", ".s", ".S", ".rs", ".ld", ".in", ".inc", ".toml", ".lock",
       ".cpp", ".hpp", ".cxx", ".lean", ".json", ".py"}
DRIVER_FILES = {"sector.rs": ["sd"], "sd.rs": ["sd"], "fdcan.rs": ["can"], "timer.rs": ["timer"]}


def digest(obj):
    return sha(json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())


def sources():
    files = run("git", "ls-files", "-z", "--cached", "--others", "--exclude-standard",
                "--", *SOURCE_ROOTS).split("\0")
    paths = [p for p in files if p and (ROOT / p).is_file() and
             (Path(p).suffix in EXT or p == "proof/lean-toolchain")]
    paths.extend(["tests/assurance/layers.py", "tests/assurance/contracts.py"])
    return fingerprints(paths)


def direct(path):
    # Unclassified changes are shared changes. Never infer applicability
    # for the other family members from a short board name alone.
    if path.startswith("arch/arm/"):
        if path.endswith("/driver.rs"):
            return "driver"
        return "cpu:M7" if path == "arch/arm/cache.rs" else "arm"
    if path.startswith(("driver/", "platform/stm32/")):
        if path.startswith("platform/stm32/src/"):
            for board, (_, _, module) in MCUS.items():
                if path == f"platform/stm32/src/{module}.rs":
                    return "mcu:" + board
            if path.endswith(("/h7_memory.rs", "/sdram.rs")):
                return "mcu:h743zi"
        if path in ("driver/src/sector.rs", "platform/stm32/src/sd.rs",
                    "platform/stm32/src/fdcan.rs", "platform/stm32/src/timer.rs"):
            return "family:" + DRIVER_FILES[Path(path).name][0]
        return "driver" if path.startswith("driver/") else "platform"
    for board, (_, database, _) in MCUS.items():
        if path == f"platform/database/{database}.toml":
            return "mcu:" + board
    return "common"


def collect():
    inputs = sources()
    data = json.loads((RESULTS / "targets.json").read_bytes())["fixtures"]
    contracts = json.loads((ROOT / "tests/assurance/driver_contracts.json").read_bytes())
    interfaces = json.loads((RESULTS / "drivers.json").read_bytes())["interfaces"]
    require(set(data) == set(MCUS) and {a["family"] for a in interfaces.values()} == set(contracts),
            "inventory mismatch")
    for board, pair in data.items():
        for image in pair:
            kind = "simulation" if image["simulation"] else "hardware"
            target = ROOT / ("tests/" + kind + "/f103" if board == "f103c8"
                             else "tests/hardware/stand/lifecycle")
            paths = [p for p in target.rglob("*") if p.is_file() and ".ss" not in p.parts]
            if board != "f103c8":
                paths.append(ROOT / "tests/hardware/prepare.py")
            if image.get("hardware_record"):
                paths.append(ROOT / image["hardware_record"])
            image["fixture_sources"] = fingerprints(paths)
    return {"schema": RULE, "files": inputs, "contracts": contracts, "fixtures": data,
            "interfaces": interfaces, "topology": {b: list(m) for b, m in MCUS.items()}}


def compute(model):
    require(model["schema"] == RULE and model["topology"] == {b:list(m) for b,m in MCUS.items()},
            "target or rules changed")
    groups = {}
    for path, value in model["files"].items():
        groups.setdefault(direct(path), {})[path] = value
    for key in ("common", "arm", "driver", "platform"):
        require(bool(groups.get(key)), "missing source group " + key)
    keys = {}
    def node(name, roots, parents, contract=None):
        dependencies = {p: keys[p] for p in parents}
        local = {k: groups.get(k, {}) for k in roots}
        keys[name] = digest([RULE, name, local, dependencies, contract])

    node("common", ["common"], [])
    for cpu in ("M3", "M4", "M7"):
        node("cpu:" + cpu, ["arm", "cpu:" + cpu], ["common"])
    for board, (cpu, db, module) in MCUS.items():
        name = "mcu:" + board
        require(f"platform/database/{db}.toml" in model["files"]
                and f"platform/stm32/src/{module}.rs" in model["files"], "incomplete MCU input")
        node(name, ["platform", name], ["cpu:" + cpu], [db, module])
        parents = [name]
        for family, spec in sorted(model["contracts"].items()):
            # Candidate scopes, not an assertion that every board supports every device.
            entries = {k:v for k,v in model["interfaces"].items() if v["family"] == family}
            require(entries and all(k in spec for k in ("resource", "failure", "time", "dma", "endpoint")),
                    "incomplete contract")
            label = f"driver:{board}:{family}"
            node(label, ["driver", "family:" + family], [name], [spec, entries])
            parents.append(label)
        for i, kind in enumerate(("firmware", "simulation")):
            item = model["fixtures"][board][i]
            require(item["simulation"] == bool(i) and not item["officially_verified"], "invalid scope")
            if board != "f103c8":
                require(set(item["applications"]) == {"supervisor","worker"}
                        and item["status"] == "PROTECTED_DEV_UNVERIFIED", "missing application evidence")
            node(f"integration:{board}:{kind}", [], parents, item)
    return keys


def snapshot(model):
    return {"model": model, "keys": compute(model), "seal": digest(model), "automatic_credit": False}


def comparison(old, new):
    current = compute(new)
    try:
        base = old["model"]
        valid = old.get("automatic_credit") is False and old["seal"] == digest(base)
        valid = valid and old["keys"] == compute(base) and current.keys() == old["keys"].keys()
        valid = valid and base["files"].keys() == new["files"].keys()
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        valid = False
    changed = sorted(k for k, v in current.items() if not valid or v != old["keys"][k])
    return {"invalidated": changed, "review_candidates": sorted(set(current) - set(changed)),
            "baseline_comparable": valid, "automatic_credit": False,
            "required": ["source origin and independent review", "toolchain and final ELF",
                         "application closure and shared resources", "timing and hardware integration"]}


def controls(model):
    prior = snapshot(model)
    require(comparison(prior, model)["invalidated"] == [], "identity mismatch")
    cases = [
        ("kernel/src/scheduler.rs", 56, "common"),
        ("tools/profiles/protected-v1.toml", 56, "common"),
        ("arch/arm/entry.S", 55, "cpu:M3"),
        ("arch/arm/cache.rs", 14, "cpu:M7"),
        ("platform/stm32/src/f407.rs", 13, "mcu:f407ve"),
        ("platform/database/stm32g474re.toml", 13, "mcu:g474rc"),
        ("platform/stm32/src/f103.rs", 13, "mcu:f103c8"),
        ("driver/src/lib.rs", 48, "driver:f407ve:timer"),
        ("driver/src/sector.rs", 12, "driver:h743zi:sd"),
    ]
    for path, count, example in cases:
        require(path in model["files"], path)
        mutation = deepcopy(model)
        mutation["files"][path] = "1" * 64
        changed = comparison(prior, mutation)["invalidated"]
        require(len(changed) == count and example in changed, (path, len(changed)))
    for key in ("configuration", "toolchain", "commands", "kernel_load", "applications", "fixture_sources"):
        mutation = deepcopy(model)
        image = mutation["fixtures"]["f407ve"][0]
        if key == "applications":
            image[key]["worker"] = "0" * 64
        else:
            image[key] = "0" * 64
        diff = comparison(prior, mutation)
        require(diff["invalidated"] == ["integration:f407ve:firmware"] and not diff["automatic_credit"],
                "affected integration scope was missed")
    mutation = deepcopy(model)
    mutation["contracts"]["uart_dma"]["time"] = "changed"
    require(len(comparison(prior, mutation)["invalidated"]) == 12, "DMA contract scope")
    for edit in ("bad_seal", "missing_record", "missing_key", "new_file", "removed_file"):
        other = deepcopy(prior)
        if edit == "bad_seal":
            other["seal"] = ""
        elif edit == "missing_record":
            other["model"]["fixtures"].pop("f407ve")
        elif edit == "missing_key":
            other["keys"].pop("common")
        else:
            files = other["model"]["files"]
            if edit == "new_file":
                files["kernel/new.rs"] = "0"*64
            else:
                files.pop("core/src/lib.rs")
            other = snapshot(other["model"])
        diff = comparison(other, model)
        require(not diff["baseline_comparable"] and not diff["review_candidates"], edit)
    print("PASS identity and 21 selective or fail-closed change controls")


def main(options):
    model = collect()
    controls(model)
    if options.compare:
        try:
            previous = json.loads(options.compare.read_bytes())
        except (OSError, ValueError):
            previous = {}
        print(json.dumps(comparison(previous, model), indent=2))
    else:
        save("layers.json", snapshot(model), options.check)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--compare", type=Path, help="show candidates only, never skip a check")
    mode.add_argument("--check", action="store_true")
    main(parser.parse_args())
