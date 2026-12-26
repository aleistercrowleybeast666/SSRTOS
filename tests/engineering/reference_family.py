"""Read original ELF, flash data, configs and image reports across F4/G4/H7.

Only the checked per-project configuration hash is excluded from byte comparison.
Every actual build must match the representative for its whole software profile.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from copy import deepcopy
import tomllib

import reference_images as images
import stm32_family as family
import stm32_reference as ref
import stm32_modes as modes
import stm32_reset_scope as resets
from stm32_reference import LAB, ROOT, require


def inspect(blob, row, ledger):
    hw, system, report, elf, binary, ihex = blob
    chip = row["part"]
    config = tomllib.loads(hw.decode())
    cfg = tomllib.loads(system.decode())
    native = row["native"]
    cap = min(row["code_bytes"], 131072)
    require(chip == ledger["built"] == cfg["name"] == config["mcu"] and config["package"] == row["package"]
            and config["board"] == ("SWD-HSI" if native else "CubeMX-Protected")
            and config["flash_bytes"] == cap and config["ram_bytes"] == row["ram_bytes"]
            and config["cpu_hz"] == row["clock_hz"] and ("target" in config) != native
            and not any(config.get(k) for k in ("vendor", "devices", "external", "bindings",
                                                "pins", "icache", "dcache")), chip+" bad starter inputs")
    require(cfg["mode"] == "Protected" and len(cfg["apps"]) == 1 and cfg["kernel"]["tick_hz"] == 1000
            and not cfg["apps"][0].get("permissions") and cfg["kernel"]["enforce_permissions"]
            and cfg["kernel"]["mpu"] and cfg["kernel"]["recovery"] and cfg["build"]["lean"]
            and cfg["build"]["impact"] and cfg["build"]["opt"] == "0" and not cfg["build"]["lto"],
            "incorrect application or policy")
    meta = json.loads(report)
    for key, data in zip(("hardware", "system", "elf", "binary"), (hw, system, elf, binary), strict=True):
        require(sha256(data).hexdigest() == ledger[key], "archive changed "+chip+" "+key)
    require(meta["elf_sha256"] == ledger["elf"] and meta["bin_sha256"] == ledger["binary"]
            and meta["hex_sha256"] == sha256(ihex).hexdigest() and meta["mode"] == "Protected"
            and meta["outcome"] == "IMAGE_CONSISTENT" and meta["simulation"] is False
            and meta["cpu"] == row["cpu"] and meta["fpu"] == row["fpu"]
            and meta["interrupts"] == row["irq_count"] and meta["clock_tree"]["source"] == "HSI"
            and meta["clock_tree"]["cpu_hz"] == row["clock_hz"] and not meta["cache"]["compiled"]
            and not meta["cache"]["instruction_requested"] and not meta["cache"]["data_requested"],
            "unmatched clock, ABI or cache")
    bank, flash = meta["ram"], meta["flash"]
    require(bank["all_banks_bytes"] == ledger["ram"] and bank["capacity"] == row["ram_bytes"]
            and flash["base"] == 0x08000000 and flash["capacity"] == cap
            and flash["programmed_bytes"] == ledger["flash"] and flash["raw_bin_bytes"] == len(binary) <= cap,
            "wrong memory layout")
    timer, irq = row["budget_timer"]
    meter = meta["time_enforcement"]
    require(meter.get("reset_port_binding") == (None if native else row["compare"])
            and meter["source"] == timer+"_CH1" and meter["irq"] == irq
            and meter["unit_counts"]*1000 == row["clock_hz"] and meter["forced_compare_vector"] is True
            and meter["hardware_status"] == "UNKNOWN" and meter["proven_stop_bound"] is None, "wrong timer")
    [app] = meta["applications"]
    start = app["partition"]["flash"]-flash["base"]
    length = app["flash_image_bytes"]
    require(0 < start < len(binary) and start+length == len(binary) and app["name"] == "client"
            and sha256(binary[start:]).hexdigest() == app["bin_sha256"], "client mismatch")
    offset, stamp = images.address(elf, row["irq_count"])
    tag = meta["configuration_sha256"]
    require(ref.digest(tag) and stamp == b"SSCFG01\0\0\1\1\1"+bytes.fromhex(tag)
            and binary[offset:offset+44] == stamp and binary.count(stamp) == 1, "incorrect identity field")
    offset += 12
    comparable = deepcopy(meta)
    for name in ("configuration_sha256", "elf_sha256", "bin_sha256", "hex_sha256"):
        comparable.pop(name)
    if native:
        comparable["time_enforcement"].pop("reset_port_binding", None)
    result = dict(application=app["bin_sha256"], application_bytes=length, offset=offset,
                  program=sha256(binary[:offset]+bytes(32)+binary[offset+32:]).hexdigest(),
                  report=ref.identity(comparable))
    return result, tag, binary, comparable


def compare(index, receipts, extra, layouts, cache):
    groups, application = {}, None
    expected = family.plan(index)
    requested = {part for group in expected.values() for part in group}
    checked = requested.intersection(receipts)
    for anchor, members in expected.items():
        present = sorted(set(members) & checked)
        require(present, "missing whole group "+anchor)
        key = anchor if anchor in present else present[0]
        tags = {}
        body, original, reference = None, None, None
        for part in [key]+[p for p in present if p != key]:
            raw = images.read_files(part, part in extra, layouts, cache)
            summary, tag, binary, report = inspect(raw, index[part], receipts[part])
            tags[part] = tag
            if part == key:
                body, original, reference = binary, report, summary
            require(summary == reference and report == original, "different load report "+part)
            count = images.same_payload(binary, body, summary["offset"])
            require((count == 0) is (part == key), "missing or unexpected configuration difference")
            if index[part]["classification"]["protected_template"] == "protected_app":
                client = binary[-summary["application_bytes"]:]
                if application is None:
                    application = client
                require(client == application, "different stock client")
        require(len(set(tags.values())) == len(present), "duplicate tag")
        groups[anchor] = dict(reference, base=key, shape=family.signature(index[anchor]), total=len(members),
                              checked=present, tags=ref.identity(tags))
    missing = sorted(requested-checked)
    return dict(schema=1, physical="NOT RUN", status="UNKNOWN" if missing else "PASS", scope=family.SCOPE,
                inputs=family.inputs(receipts, checked), groups=groups, missing=missing)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--layouts", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--cli", type=Path, required=True)
    parser.add_argument("--orders", type=Path, default=LAB/"protected-orders.json")
    parser.add_argument("--matched", type=Path, default=LAB/"reference-images.json")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    require(ref.sha(args.cli) == ref.pinned()["cli"], "wrong CLI")
    stock = json.loads(subprocess.check_output([args.cli.resolve(), "stm32", "modes", "--json"]))["data"]
    table = json.loads((ROOT/"docs/stm32-support.json").read_bytes())
    index = modes.catalogue(stock, table, json.loads((ROOT/modes.HISTORY).read_bytes())["runs"])
    layout = modes.load_record("protected-layouts", "protected_ports")
    extra = modes.linked_orders(json.loads(args.orders.read_bytes()), layout, index, modes.representatives(layout, index))
    built = {**{r["built"]: r for r in layout["results"]}, **extra}
    plan = ref.plan(index, table)
    native = ref.verify_images(json.loads(args.matched.read_bytes()), plan, built)
    reset = resets.verify(json.loads(resets.LEDGER.read_bytes()), index, plan, built)
    report = compare(index, built, extra, args.layouts, args.cache)
    checked = family.verify(report, index, built, native, reset)
    if args.out:
        with args.out.open("x", encoding="utf8", newline="\n") as out:
            out.write(json.dumps(report, indent=2, sort_keys=True)+"\n")
    else:
        require(report == json.loads(family.RECORD.read_bytes()), "family evidence changed")
    print(report["status"], len(checked), "checked across", len(report["groups"]), "groups,",
          len(report["missing"]), "missing, no board transfer")
    return int(bool(report["missing"]))


if __name__ == "__main__":
    raise SystemExit(main())
