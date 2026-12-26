"""SSRTOS local machine description importer. Never opens a probe or device."""
from pathlib import Path
import argparse
import json
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parent))
import emit
import inventory
import model
import target as target_model


def run():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("operation", choices=("list", "inspect", "generate", "select", "headers", "vendor", "target"))
    for name in ("db", "ioc", "header", "svd", "patch", "hal", "out", "pack", "core"):
        parser.add_argument("--" + name, type=Path)
    parser.add_argument("--no-db", action="store_true")
    parser.add_argument("--mcu")
    parser.add_argument("--filter", default="")
    parser.add_argument("--select", help="comma separated peripherals")
    parser.add_argument("--generation")
    options = parser.parse_args()
    if options.operation == "vendor":
        from vendor_pack import snapshot
        return snapshot(options)
    if options.operation == "target":
        import cube
        ioc = cube.parse_ioc(options.ioc) if options.ioc else None
        part = (options.mcu or (ioc or {}).get("part") or "").strip().upper()
        inventory.require(bool(part), "supply --mcu or --ioc with Mcu.CPN")
        db = inventory.db_path(options.db)
        res = target_model.resolve(db, part, pack=options.pack, header=options.header)
        if ioc:
            details = cube.details(db, part)
            cube.validate_ioc(ioc, part, details["identity"], details["pads"])
            res["ioc"] = ioc
        return res
    if options.operation == "list":
        db = inventory.db_path(options.db)
        rows = inventory.products(db)
        parts = [row for k, row in sorted(rows.items()) if options.filter.upper() in k.upper()]
        return dict(**inventory.summary(db, rows), matches=parts)
    if options.operation == "headers":
        inventory.require(options.hal, "HAL source --hal is required")
        return inventory.hal_inventory(options.hal)
    if options.operation == "select":
        inventory.require(options.generation and options.out, "choose --generation in --out")
        return emit.publish(options.out, revision=options.generation)
    information = model.collect(options)
    if options.operation == "inspect":
        return information
    inventory.require(options.out, "choose a dedicated output folder with --out")
    return emit.publish(options.out, emit.create(information))


if __name__ == "__main__":
    try:
        print(json.dumps(run(), ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    except (OSError, ValueError, TypeError, KeyError, ET.ParseError) as error:
        print(error, file=sys.stderr)
        raise SystemExit(2)
