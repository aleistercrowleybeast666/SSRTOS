"""Per-configuration software scope for F4, G4 and H7 Protected starters."""
from collections import defaultdict
import stm32_reference as ref
from stm32_reference import LAB, ROOT, require, identity, digest

RECORD = LAB/"reference-family.json"
SCOPE = "Protected starter, HSI, no device grants, no transfer of board verdict"


def signature(row):
    # An expectation to *test*. A matching signature is not a verified binary.
    return dict({key: row[key] for key in ref.FIELDS}, family=row["family"], native=row["native"],
                template=row["classification"]["protected_template"],
                flash=min(131072, row["code_bytes"]))


def plan(index):
    groups = defaultdict(list)
    for part, row in sorted(index.items()):
        if row["family"] in ref.FAMILIES and row["classification"]["protected_possible"]:
            groups[identity(signature(row))].append(part)
    by_ref = {}
    for members in groups.values():
        reference = ref.FAMILIES[index[members[0]]["family"]][0]
        anchor = reference if reference in members else members[0]
        by_ref[anchor] = members
    return dict(sorted(by_ref.items()))


def inputs(built, chosen):
    keys = ("hardware", "system", "binary", "elf", "flash", "ram", "model_checks")
    return {**ref.pinned(), "method": ref.sha(ROOT/"scripts/stm32_family.py"),
            "reader": ref.sha(LAB/"reference_family.py"),
            "selected": identity({p: {k: built[p][k] for k in keys} for p in chosen})}


def verify(report, index, built, native, reset):
    groups = plan(index)
    expected = {p for row in groups.values() for p in row}
    present = expected & built.keys()
    missing = sorted(expected-present)
    require(report["schema"] == 1 and report["scope"] == SCOPE and report["physical"] == "NOT RUN"
            and report["status"] == ("UNKNOWN" if missing else "PASS")
            and report["inputs"] == inputs(built, present) and report["missing"] == missing,
            "wrong family scope or membership")
    rows, checked = report["groups"], {}
    require(rows.keys() == groups.keys(), "missing binary group")
    programs, reports, applications = set(), set(), set()
    for anchor, members in groups.items():
        group = rows[anchor]
        profile = signature(index[anchor])
        actual = sorted(set(members) & present)
        require(group["shape"] == profile and group["checked"] == actual and actual
                and group["base"] == (anchor if anchor in actual else actual[0])
                and group["total"] == len(members) and len(actual) == len(set(actual)),
                "incorrect comparison members "+anchor)
        key = group["base"]
        for k in ("program", "report", "application", "tags"):
            require(digest(group[k]), "missing binary receipt")
        require(group["report"] not in reports and group["program"] not in programs,
                "duplicate group receipts")
        programs.add(group["program"])
        reports.add(group["report"])
        require(group["offset"] % 4 == 0 and 4*(16+profile["irq_count"])+12 <= group["offset"]
                and group["offset"]+32 <= profile["flash"], "unrecognized configuration data")
        for part in actual:
            require(all(built[part][field] == built[key][field] for field in ("model_checks", "ram", "flash"))
                    and part not in checked, "unmatched starter footprint")
            checked[part] = key
            if part in native:
                require(all(native[part][k] == group[k] for k in ("program", "report", "offset"))
                        and native[part]["reference"] == key == anchor, "native comparison mismatch")
        if profile["template"] == "protected_app":
            require(group["application_bytes"] == 176, "client size")
            applications.add(group["application"])
        else:
            require(profile["template"] == "protected_small" and group["application_bytes"] == 188,
                    "compact client size")
    require(checked.keys() == present and len(applications) == 1, "incomplete per-part comparison")
    by_base = {r["base"]: r for r in rows.values()}
    for p in reset.keys() & checked.keys():
        a = reset[p]["anchor"]
        here, there = by_base[checked[p]], rows[a]
        require(here["application"] == there["application"] and here["program"] != there["program"]
                and not here["shape"]["native"] and there["shape"]["native"], "reset port confusion")
    return checked
