"""Inventory public model theorems by asking Lean for transitive axiom dependencies."""
import argparse
import re
import tomllib
from common import ROOT, LOCAL, fingerprints, require, run, save

PROOF = ROOT / "proof"
ALLOWED = {"propext", "Classical.choice", "Quot.sound"}


def decode(output, expected):
    records = re.findall(r"'([\w.']+)' (?:depends on axioms: \[([^\]]*)\]|does not depend on any axioms)", output)
    require(len(records) == len(expected) and set(expected) == {name for name, _ in records},
            "missing or duplicate transitive axiom report")
    facts = {}
    for name, text in records:
        axioms = sorted(a.strip() for a in text.split(",") if a.strip())
        require(set(axioms) <= ALLOWED, name + " uses nonstandard assumptions")
        facts[name] = axioms
    return facts


def check_parser():
    for text in ("", "'SS.x' depends on axioms: [sorryAx]", "'SS.z' depends on axioms: [propext]",
                 "'SS.x' depends on axioms: [importedPostulate]",
                 "'SS.x' does not depend on any axioms\n'SS.x' does not depend on any axioms"):
        try:
            decode(text, ["SS.x"])
        except ValueError:
            continue
        raise AssertionError("unverified declaration accepted")


def main(check):
    check_parser()
    models = sorted(PROOF.glob("SS*.lean"))
    targets = tomllib.loads((PROOF / "lakefile.toml").read_text(encoding="utf-8"))["defaultTargets"]
    require({m.stem for m in models} == set(targets), "model not in default build")
    run("lake", "build", cwd=PROOF, timeout=300)
    imports, owners = [], {}
    for model in models:
        source = model.read_text(encoding="utf-8")
        imports.append(f"import {model.stem}")
        names = re.findall(r"^namespace (\S+)", source, re.M)
        theorems = re.findall(r"^theorem ([\w']+)", source, re.M)
        require(len(names) == 1 and theorems and sorted(theorems) ==
                sorted(re.findall(r"^#print axioms ([\w']+)", source, re.M)), str(model))
        for th in theorems:
            name = names[0] + "." + th
            require(name not in owners, "duplicate theorem")
            owners[name] = model.stem
    LOCAL.mkdir(parents=True, exist_ok=True)
    inspector = LOCAL / "Audit.lean"
    inspector.write_text("\n".join(imports + ["#print axioms " + th for th in owners]) + "\n",
                         encoding="utf-8", newline="\n")
    report = run("lake", "env", "lean", "-DwarningAsError=true", inspector, cwd=PROOF)
    observed = decode(report, owners)
    ledger = {m: {} for m in targets}
    for name, module in owners.items():
        ledger[module][name] = observed[name]
    save("proofs.json", {
        "scope": "named root model theorems, no generated numeric instances or binary claims",
        "lean": run("lean", "--version", cwd=PROOF).strip(),
        "sources": fingerprints([*models, PROOF / "lakefile.toml", PROOF / "lean-toolchain",
                                 PROOF / "lake-manifest.json", "tests/assurance/proofs.py"]),
        "modules": ledger, "declared_theorems": len(observed),
        "implementation_refinement": False, "hardware_time": False,
    }, check)
    print(f"PASS {len(models)} modules, {len(observed)} named theorems, five negative ledger controls")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    main(parser.parse_args().check)
