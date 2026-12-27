"""Compare compiled internal driver fixtures. No new peripheral or bench permissions."""
import json
from collections import Counter

from stm32_reference import LAB, ROOT, require, identity, digest, sha
import stm32_contracts as fixtures

RECORD = LAB/"reference-device-images.json"
CASES = fixtures.CASES
HARDWARE = {"f407ve": "STM32F407VET6", "g474rc": "STM32G474RCT6", "h743zi": "STM32H743ZIT6"}


# The F4 stepped fixture includes internal SPI1 in addition to USART2.
# Only the two application flash reservations change in this offline profile.
RESIZED = {"f407ve-stepped"}


def expected_config(data, key, row):
    resolved = fixtures.replace_identity(data["fixtures"][key]["resolved"], row)
    if key in RESIZED:
        apps = resolved["system"]["apps"]
        require([(a["name"], a["flash_bytes"]) for a in apps] ==
                [("worker", 8192), ("supervisor", 8192)], "changed baseline slots")
        for app in apps:
            app["flash_bytes"] = 4096
    return resolved


def original_source(text, key):
    if key not in RESIZED:
        return text
    require(text.count("flash_bytes = 4096") == 2, "incorrect revised reservations")
    return text.replace("flash_bytes = 4096", "flash_bytes = 8192")


def revise(path, key):
    if key in RESIZED:
        original = path.read_text("utf8")
        current = original.replace("flash_bytes = 8192", "flash_bytes = 4096")
        require(original_source(current, key) == original, "unexpected baseline edit")
        path.write_text(current, encoding="utf8", newline="\n")



LIMITS = LAB/"driver-slot-review.json"


def audit_layout(record, data, summary=None):
    original = data["fixtures"]["f407ve-stepped"]
    require(record["schema"] == 1 and record["physical"] == "NOT RUN"
            and record["case"] == "f407ve-stepped" and record["sdk"] == fixtures.inputs()["sdk"]
            and record["from_config"] == original["history"]["configuration"]
            and record["to_config"] != record["from_config"] and digest(record["to_config"])
            and record["code"] == "SS503" and record["original"] == "FAIL" and record["link"] == "PASS",
            "missing original overlap")
    require(record["flash"] == 131072 and record["app_bytes"] == [1616, 1028]
            and record["slot_before"] == 8192 and record["slot_after"] == 4096
            and record["load_end"] == 116976 and record["overlap"] == 2288 and record["headroom"] == 5904
            and record["load_end"]+2*record["slot_before"]-record["flash"] == record["overlap"]
            and record["flash"]-record["load_end"]-2*record["slot_after"] == record["headroom"],
            "incorrect flash review")
    if summary is not None:
        require(summary["configuration"] == record["to_config"] and summary["adjusted"] is True
                and summary["headroom"] == record["headroom"]
                and summary["unused_in_smallest_app_slot"] == record["slot_after"]-max(record["app_bytes"]),
                "review does not describe this rebuilt image")

def pins():
    keys = (LIMITS, LAB/"driver_slots.py", LAB/"reference_device_images.py", LAB/"reference_images.py", fixtures.RECEIPT,
            LAB/"order_queue.py", ROOT/"scripts/stm32_device_images.py")
    return {**fixtures.inputs(), **{p.relative_to(ROOT).as_posix(): sha(p) for p in keys}}


def scope(data):
    for chip in data["parts"]:
        board = fixtures.BOARDS[chip[:7]]
        for case in CASES:
            yield chip, board, case


def key_of(board, case):
    return board+"-"+case


def verify(report, data, index):
    require(report["schema"] == 1 and report["inputs"] == pins() and report["physical"] == "NOT RUN",
            "different driver image scope")
    groups = report["groups"]
    rows = report["images"]
    cases = dict(((part, case), board) for part, board, case in scope(data))
    require(groups.keys() == data["fixtures"].keys() and rows.keys() <= data["parts"].keys()
            and all(row and row.keys() <= set(CASES) for row in rows.values()), "driver image membership")
    audit_layout(json.loads(LIMITS.read_bytes()), data, groups["f407ve-stepped"])
    expected = set(cases)
    complete = {(part, case) for part in rows for case in rows[part]}
    missing = sorted(part+"/"+case for part, case in expected - complete)
    failures = report["failures"]
    require(all(e["test"] in {p+"/"+c for p, c in expected} and digest(e["record"]) for e in failures),
            "unrelated build failure")
    require(report["missing"] == missing and report["status"] == ("UNKNOWN" if missing or failures else "PASS"),
            "incomplete driver image comparison")
    for name, summary in groups.items():
        board, case = name.split("-", 1)
        chip = HARDWARE[board]
        old = data["fixtures"][name]
        anchor_tag = fixtures.tag(expected_config(data, name, index[chip]))
        require(summary["adjusted"] is (name in RESIZED)
                and (anchor_tag != old["history"]["configuration"]) is (name in RESIZED)
                and summary["headroom"] >= 0 and summary["unused_in_smallest_app_slot"] >= 0
                and old["resolved"]["hardware"]["mcu"] == chip and summary["part"] == chip
                and summary["configuration"] == anchor_tag
                and 0 < summary["flash"] <= 131072 and 0 < summary["ram"] <= old["resolved"]["hardware"]["ram_bytes"]
                and digest(summary["program"]) and digest(summary["report"]) and summary["checks"] > 0
                and (chip, case) in complete and summary["offset"] % 4 == 0 and 0 < summary["offset"] < 131072,
                "invalid anchor "+name)
    seen = set()
    counts = Counter()
    for chip, case in sorted(complete):
        key = key_of(cases[chip, case], case)
        values = rows[chip][case]
        require(len(values) == 4, "unknown driver image fields")
        elf, binary, tag, check = values
        require(all(digest(h) for h in values) and tag == fixtures.tag(expected_config(data, key, index[chip]))
                and check == identity(groups[key]) and elf not in seen and binary not in seen and elf != binary,
                "unbound or duplicate driver image")
        seen.update([elf, binary])
        counts[chip] += 1
    return dict(counts)
