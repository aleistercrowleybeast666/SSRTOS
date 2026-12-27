"""Extract the first failed and subsequent successful F407 fixture layout.

Requires the private interim linker files. No board connection. The compact
public report contains no local paths, compiler output or probe information.
"""
import argparse
import json
from pathlib import Path
import re

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"scripts"))
import stm32_device_images as receipts
from stm32_reference import require
import stm32_contracts as fixtures


def extract(failed, revised, log):
    name = "f407ve-stepped"
    require("SS503" in log and "kernel flash overlaps application" in log
            and not (failed.parent/"build/.complete").exists(), "missing rejected configuration")
    data = json.loads(fixtures.RECEIPT.read_bytes())
    before, after = [json.loads((p/"resolved.json").read_bytes()) for p in (failed, revised)]
    original = data["fixtures"][name]["resolved"]
    expected = receipts.expected_config(data, name, dict(part="STM32F407VET6", package="LQFP100"))
    require(before == original and after == expected, "unexpected fixture change")
    old, new = [cfg["system"]["apps"][0]["flash_bytes"] for cfg in (before, after)]
    cap = before["hardware"]["flash_bytes"]
    offsets = []
    for folder, slot in ((failed, old), (revised, new)):
        raw = (folder/"firmware.map").read_text("utf8", errors="replace")
        [(size, start)] = re.findall(r"(?m)^\.data\s+0x20000000\s+0x([0-9a-f]+) load address 0x([0-9a-f]+)", raw)
        end = int(start, 16)+int(size, 16)-0x08000000
        limit = cap-2*slot
        require(f"SIZEOF(.data)<=0x{0x08000000+limit:x}" in (folder/"link.ld").read_text("utf8"),
                "different link limit")
        app = [(folder/f"app_{i}/app.bin").stat().st_size for i in range(2)]
        require(max(app) <= slot, "application overlap")
        offsets.append((end, app))
    meta = json.loads((revised/"image.json").read_bytes())
    require(offsets[0] == offsets[1] and meta["flash"]["capacity"] == cap
            and meta["outcome"] == "IMAGE_CONSISTENT", "different load footprint")
    end, app = offsets[0]
    result = dict(schema=1, sdk=fixtures.inputs()["sdk"], case=name, code="SS503", original="FAIL",
                  link="PASS", physical="NOT RUN", from_config=fixtures.tag(before), to_config=fixtures.tag(after),
                  flash=cap, load_end=end, app_bytes=app, slot_before=old, slot_after=new,
                  overlap=end+old*2-cap, headroom=meta["flash"]["headroom_before_partitions"])
    receipts.audit_layout(result, data)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    key = "f407ve-stepped/.ss"
    logs = list(args.cache.glob("STM32F407VET6-stepped-failure-*.txt"))
    raw = "\n".join(f.read_text("utf8") for f in logs)
    result = extract(args.cache/key/"build.pending", args.cache/"revised"/key/"build", raw)
    if args.out:
        with args.out.open("x", encoding="utf8", newline="\n") as file:
            file.write(json.dumps(result, indent=2)+"\n")
    else:
        require(result == json.loads(receipts.LIMITS.read_bytes()), "different slot review")
    print("Retained SS503. Overlap", result["overlap"], "bytes. Revised headroom", result["headroom"])


if __name__ == "__main__":
    main()
