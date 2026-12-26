"""Reference-platform evidence for the STM32 preview.

This is a read-only companion to stm32_modes. It never changes the selected
mode, build permissions, supported driver lists, or a target's hardware result.
"""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import tomllib

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / "tests/engineering"
FAMILIES = {
    "STM32F4": ("STM32F407VET6", "RM0090", ("F405", "F407", "F415", "F417")),
    "STM32G4": ("STM32G474RET6", "RM0440", ("G473", "G474", "G483", "G484")),
    "STM32H7": ("STM32H743ZIT6", "RM0433", ("H743", "H750", "H753")),
}
FIELDS = ("cpu", "fpu", "rust_target", "clock_hz", "reset_source", "ram_bytes",
          "irq_count", "budget_timer", "compare", "secondary_condition")
KINDS = ("common", "native_delta", "reset", "standard")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def identity(obj):
    return sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def digest(value):
    return isinstance(value, str) and bool(re.fullmatch("[a-f0-9]{64}", value)) and len(set(value)) > 1


def board_key(chip):
    return chip[5:9].lower()


def silicon():
    return tomllib.loads((ROOT/"platform/stm32/silicon.toml").read_text("utf8"))


def check_anchor(row, native, hw, family):
    chip, manual, _ = FAMILIES[family]
    key = board_key(chip)
    require(row["part"] == chip and row["family"] == family and native["driver"] == key
            and hw["reference"] == manual and hw["mpu"] is True and row["native"] is True
            and row["irq_count"] == hw["vectors"] and row["cpu"] == hw["cpu"]
            and row["budget_timer"] == native["budget"] == ["TIM5", 50]
            and row["compare"][1] == hw["instances"]["TIM5"][0]
            and row["reset_source"] == "HSI" and row["secondary_condition"] is None
            and row["classification"]["protected_template"] == "protected_app"
            and row["classification"]["key"] == "protected_board_verified",
            chip + " unsupported reference")


def differences(row, base, native, allowed):
    """The initial flash window is fixed. The actual part capacity is not."""
    diff = [k for k in FIELDS if row.get(k) != base.get(k)]
    if not row["native"]:
        diff.append("reset_port")
    elif native["driver"] != board_key(base["part"]):
        diff.append("driver")
    if row["part"][5:9] not in allowed:
        diff.append("line")
    if min(row["code_bytes"], base["code_bytes"]) < 131072:
        diff.append("flash")
    if row["classification"]["protected_template"] != "protected_app":
        diff.append("template")
    return diff


def plan(index, table):
    original = table["parts"]
    parts = {r["mcu"]: r for r in original}
    require(len(parts) == len(original), "duplicate native entry")
    models = silicon()
    for family, (ref, _, _) in FAMILIES.items():
        check_anchor(index[ref], parts[ref], models[board_key(ref)], family)
    result = {}
    for chip, row in sorted(index.items()):
        if row["family"] not in FAMILIES:
            continue
        ref, _, allowed = FAMILIES[row["family"]]
        require(chip == row["part"] and chip.startswith(row["family"]) and
                row["native"] is (chip in parts), "inconsistent native classification")
        enabled = row["classification"]["protected_possible"]
        native = parts.get(chip)
        item = dict(reference=ref, current_board="UNKNOWN",
                    delta=differences(row, index[ref], native, allowed))
        if native:
            require(native["cpu"] == row["cpu"] and native["package"] == row["package"]
                    and native["flash"]*1024 == row["code_bytes"]
                    and native["ram"]*1024 == row["ram_bytes"]
                    and native["budget"] == row["budget_timer"]
                    and (native["protected"] == "starter") is enabled, chip+" native data drift")
            a = set(parts[ref]["instances"])
            b = set(native["instances"])
            require(len(b) == len(native["instances"]), "duplicate controller")
            item.update(shared=sorted(a & b), extra=sorted(b - a), absent=sorted(a - b))
        if not enabled:
            kind = "standard"
        elif not native:
            kind = "reset"
        else:
            kind = "native_delta" if item["delta"] else "common"
        result[chip] = dict(item, kind=kind)
    require(all(result[v[0]]["kind"] == "common" for v in FAMILIES.values()), "anchor excluded")
    return result


def pinned():
    bench = json.loads((LAB/"port-night-preflight.json").read_bytes())
    return dict(sdk=bench["current"], cli=bench["cli"]["ss.exe"], verifier=bench["cli"]["ss-verify.exe"],
                silicon=sha(ROOT/"platform/stm32/silicon.toml"),
                variants=sha(ROOT/"platform/stm32/variants.toml"),
                table=sha(ROOT/"docs/stm32-support.json"),
                history=sha(ROOT/"tests/acceptance/checkpoints/B3.json"),
                layout=sha(LAB/"protected-layouts.json"),
                script=sha(LAB/"reference_images.py"), policy=sha(Path(__file__)))


def verify_images(record, mapping, builds):
    """Check the machine-readable publication against its per-part source ledgers."""
    require(record["schema"] == 1 and record["physical"] == "NOT RUN"
            and record["inputs"] == pinned(), "unmatched reference receipts")
    rows = record["images"]
    wanted = {p for p, r in mapping.items() if r["kind"] == "common"}
    present = wanted.intersection(builds)
    require(set(rows) == present and record["missing"] == sorted(wanted - present),
            "partial coverage not identified")
    require(record["status"] == ("PASS" if present == wanted else "UNKNOWN"), "incorrect scope")
    offsets = {"STM32F407VET6": 580, "STM32G474RET6": 644, "STM32H743ZIT6": 836}
    for chip in sorted(present):
        slot = rows[chip]
        ref = mapping[chip]["reference"]
        require(ref in present and slot["reference"] == ref and slot["part"] == chip,
                "unrelated image reference")
        require(all(slot[k] == builds[chip][k] and digest(slot[k]) for k in ("hardware", "system", "elf", "binary"))
                and slot["checks"] == builds[chip]["model_checks"] > 0,
                "starter receipt mismatch " + chip)
        other = rows[ref]
        require(digest(slot["configuration"]) and digest(slot["report"]) and digest(slot["program"]) and
                slot["report"] == other["report"] and slot["program"] == other["program"] and
                type(slot["offset"]) is int and slot["offset"] == other["offset"] and
                slot["offset"] == offsets[ref] and digest(other["configuration"]),
                chip + " unmatched executable, load map or configuration position")
        count = slot["different_bytes"]
        distance = sum(a != b for a, b in zip(bytes.fromhex(slot["configuration"]),
                                              bytes.fromhex(other["configuration"]), strict=True))
        require(type(count) is int and count == distance and ((chip == ref and count == 0) or
                (chip != ref and 1 <= count <= 32 and slot["configuration"] != other["configuration"])),
                chip+" incorrect configuration difference")
    for key in ("configuration", "elf", "binary", "hardware", "system"):
        require(len({r[key] for r in rows.values()}) == len(rows), "duplicate reference " + key)
    require(len({r["report"] for r in rows.values()}) == len(FAMILIES) ==
            len({r["program"] for r in rows.values()}), "shared anchor footprint")
    return rows
