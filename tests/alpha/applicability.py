"""Recheck every exclusion and the paths that bring it back. Does not grade unprovided features."""
import argparse
from copy import deepcopy
import shutil
import sys
import tempfile
import alpha_support as c
from alpha_support import require
import scope
sys.path.insert(0, str(c.ROOT / "tests/host"))
from editor import run
import packages
from port_contract import ISOLATED

DATA = c.RECORDS / "applicability.json"


def probe(folder):
    records = {}
    path = folder / "records"
    shutil.copytree(c.ROOT / "examples/protected_records", path, ignore=shutil.ignore_patterns(".ss"))
    run("validate", path)
    for name, file, old, new, code, text in [
        ("A17.channel", "system", 'channel = "Queue"', 'channel = "SharedPointer"', "SS101", "SharedPointer"),
        ("A17.region", "system", "[[apps]]", "[[apps]]\nshared_memory=true", "SS101", "shared_memory"),
        ("E03.app", "system", "[[apps]]", "[[apps]]\nprivileged=true", "SS101", "privileged"),
        ("E02.instance", "hardware", "ram_bytes = 131072", 'ram_bytes = 131072\n[[devices]]\nname="VIRTUAL_ADC"',
         "SS208", "unsupported peripheral instance"),
    ]:
        f = path / (file + ".toml")
        saved = f.read_bytes()
        require(old.encode() in saved, "fixture drift")
        f.write_bytes(saved.replace(old.encode(), new.encode(), 1))
        info = run("validate", path, error=code)["diagnostic"]
        require(text in info["message"] and info["file"] == f.name, "unrelated rejection")
        records[name] = dict(code=code, field=info["field"], line=info["line"], term=text)
        f.write_bytes(saved)
    run("validate", path)
    target = folder / "f103"
    run("port", "new", target, "--mcu", "STM32F103C8T6")
    std = run("port", "check", target)["capabilities"]
    require(std["supports"] == dict(standard=True, protected=False), "F103 capability changed")
    f = target / "system.toml"
    f.write_bytes(f.read_bytes().replace(b'"Standard"', b'"Protected"'))
    plan = run("port", "inspect", target)["capabilities"]
    require(plan["status"] == "FAIL" and all(plan["checks"][k]["status"] == "FAIL" for k in ISOLATED),
            "protected plan admitted")
    run("port", "check", target, error="SS407")
    records["B40.adapter"] = dict(code="SS407", missing=sorted(ISOLATED))
    flat = folder / "packages"
    run("new", flat, "minimal")
    f = flat / "system.toml"
    original = f.read_bytes()
    packages.store(flat / "Begin/begin.c", packages.START)
    packages.store(flat / "Begin/driver.toml", packages.manifest("Begin", "begin.c", None))
    for suffix, flags in [("plan", []), ("apply", ["--apply"])]:
        result = packages.attach(flat, "Begin/driver.toml", "blink", *flags, error="SS336")
        require(f.read_bytes() == original and "MPU" in result["diagnostic"]["message"],
                "unrelated rejection or project changed")
        records["E03." + suffix] = dict(code=result["code"], unchanged=True)
    return records


def controls():
    policy = c.read(scope.APPLICABILITY)
    rows = scope.catalogue(scope.historical())
    require(scope.NA == set(policy) == scope.REVIEWED_SCOPE, "update exception evidence for changed support")
    scope.exercise(rows)
    counts = dict(declared=0, changed=0, missing=0, unsupported=0)
    for key in sorted(policy):
        for mode in ("Standard", "Protected"):
            try:
                scope.selection(mode, [key], rows)
            except ValueError:
                counts["unsupported"] += 1
            else:
                raise ValueError("excluded claim accepted")
        for case, patch in [("declared", {"declared": True}), ("changed", {"reviewed": "0" * 64}),
                            ("missing", {"watch": ["tests/alpha/missing-example.none"]})]:
            sample = deepcopy(policy)
            sample[key].update(patch)
            old = scope.NA
            try:
                scope.NA = scope.exclusions(sample)
                require(scope.NA == old - {key}, "incorrect scope propagation")
                mode = "Protected" if key.startswith("B") else "Standard"
                for supplied in (None, "FAIL", "PASS"):
                    results = {} if not supplied else {key: [("synthetic", supplied)]}
                    require(scope.assess(mode, [key], rows, results)["criteria"][key] == (supplied or "UNKNOWN"),
                            "silent grade transfer")
                counts[case] += 1
            finally:
                scope.NA = old
    # Former B13h ban was replaced. Never leave it excluded or optional for native Protected storage.
    for feature in ("A29", "A30"):
        require({"B13h", "A53", "B48"} <= scope.selection("Protected", [feature], rows),
                "missing storage obligations")
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    require(__debug__ and not (args.save and args.check), "live assertions required")
    if args.check:
        records = c.read(DATA)["refusals"]
    else:
        with tempfile.TemporaryDirectory() as folder:
            records = probe(c.Path(folder))
    counts = controls()
    result = dict(inputs=c.digest(scope.APPLICABILITY), sdk=c.identity(c.lineage.current()),
                  refusals=records, controls=counts, scope=sorted(scope.NA))
    require(len(records) == 7 and counts == dict(declared=9, changed=9, missing=9, unsupported=18),
            "scope count")
    if args.save:
        c.write_new(DATA, result)
    else:
        require(c.read(DATA) == result, "different exception results")
    print("PASS 9 exclusions, 27 reopening cases, 18 scope refusals and 7 CLI controls",
          "recorded" if args.check else "live")


if __name__ == "__main__":
    main()
