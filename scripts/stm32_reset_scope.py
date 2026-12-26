"""Join reset-only profiles to a limited reference contract, never to a board result."""
import json
import re

import stm32_reference as ref
from stm32_reference import LAB, ROOT, require

LEDGER = LAB/"reference-reset.json"
FAMILIES = {"STM32F4": (82, 98), "STM32G4": (102, 102), "STM32H7": (150, 164)}
TABLE = ROOT/"tools/config/src/chip/reset/parts.rs"
NATIVE = LAB/"variants.json"


def inputs():
    pin = ref.pinned()
    paths = (TABLE, NATIVE, ROOT/"platform/stm32/src/budget.rs", ROOT/"scripts/stm32_compare.py",
             ROOT/"tools/config/src/chip/variants.rs", ROOT/"tools/stm32/variants.py",
             ROOT/"tools/stm32/cmsis.py", ROOT/"tools/stm32/target.py",
             ROOT/"scripts/stm32_reset_scope.py", ROOT/"scripts/stm32_contracts.py",
             LAB/"reference_drivers.py", LAB/"reference_reset.py")
    return {**{k: pin[k] for k in ("sdk", "cli", "silicon", "variants", "policy")},
            **{p.relative_to(ROOT).as_posix(): ref.sha(p) for p in paths}}


def candidates(index, mapping):
    subset = {}
    for family, (anchor, _, lines) in ref.FAMILIES.items():
        native, padded = FAMILIES[family]
        base = index[anchor]
        require(base["irq_count"] == native, "different native vectors")
        for chip, group in mapping.items():
            if chip[:7] != family or chip[5:9] not in lines or group["kind"] != "reset":
                continue
            row = index[chip]
            diff = ["reset_port"] if padded == native else ["irq_count", "reset_port"]
            require(group["delta"] == diff and row["irq_count"] == padded
                    and base["compare"] == row["compare"] and row["native"] is False
                    and row["budget_timer"] == ["TIM5", 50] and row["secondary_condition"] is None
                    and group["reference"] == anchor and row["classification"]["key"] == "protected_capable"
                    and all(row[k] == base[k] for k in ref.FIELDS if k != "irq_count"),
                    "unexpected reset-port difference "+chip)
            subset[chip] = anchor
    return subset


def masks(family):
    # These are differences in shared TIM_TypeDef macro definitions, not a
    # declaration that every channel implements the full mask in silicon.
    if family != "STM32G4":
        return {}
    return {f"CCR{i}": [0xffff if i != 5 else 0xffffffff, 0xffffffff if i <= 4 else 0xfffff]
            for i in range(1, 7)}


def published_headers():
    source = TABLE.read_text("utf8")
    lines = source.split("static HEADERS: &[Header] = &[", 1)[1].split("];", 1)[0]
    headers = [s for s in lines.splitlines() if "Header {" in s]
    items = re.findall(r'Order\("(\w+)", "([^"]+)", (\d+), (\d+), (\d+), "([0-9a-f]{64})"\)', source)
    require(items and headers and len(items) == len({r[0] for r in items}), "ambiguous reset table")
    return {chip: (package, int(flash), int(ram), db, headers[int(n)])
            for chip, package, n, flash, ram, db in items}


def verify(data, index, mapping, builds):
    require(data["schema"] == 1 and data["inputs"] == inputs() and data["status"] == "PASS"
            and data["physical"] == "NOT RUN" and data["native_grants"] is False,
            "reset scope or source drift")
    parts = data["profiles"]
    subset = candidates(index, mapping)
    orders = published_headers()
    native = json.loads(NATIVE.read_bytes())
    require(parts.keys() == subset.keys() and {m[5:9] for m in parts} == data["headers"].keys()
            and native["rules_sha256"] == data["inputs"]["variants"]
            and native["result_sha256"] == data["inputs"]["tools/config/src/chip/variants.rs"]
            and data["anchors"].keys() == {r[0] for r in ref.FAMILIES.values()}, "reset coverage")
    for chip, anchor in subset.items():
        family, line = chip[:7], chip[5:9]
        cpu, reset = FAMILIES[family]
        token = "STM32"+line+"xx"
        entry = data["headers"][line]
        row = index[chip]
        package, flash, ram, db, header = orders[chip]
        require(f'define: "{token}"' in header and f'family: "{family}"' in header
                and f"vectors: {reset}," in header and f"cmsis_vectors: {cpu}," in header
                and f'clock: Bank::{anchor[5:9]}, timer: 5, irq: 50,' in header
                and f'hash: "{entry["reset"]}"' in header and ref.digest(entry["reset"])
                and entry["native"] == native["headers"][token.lower()+".h"]["sha256"]
                and entry["vectors"] == cpu and entry["mask_delta"] == masks(family)
                and ref.digest(entry["selected_fields"]), "unreviewed CMSIS difference "+line)
        item = parts[chip]
        require(package == row["package"] and item["db"] == db and item["anchor"] == anchor
                and flash*1024 == row["code_bytes"] and ram*1024 == row["ram_bytes"]
                and ref.digest(item["profile"]) and ref.digest(item["configuration"])
                and item["shared"] == data["anchors"][anchor] and ref.digest(item["shared"]),
                "unmatched reset profile "+chip)
        require(ref.digest(item["hardware"]) and ref.digest(item["system"]), "input hash")
        if chip in builds:
            require(all(item[k] == builds[chip][k] for k in ("hardware", "system")),
                    "different input used to build "+chip)
    for k in ("hardware", "system", "configuration", "profile"):
        require(len({r[k] for r in parts.values()}) == len(parts), "duplicate reset "+k)
    return parts
