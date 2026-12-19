"""Offline CMSIS-SVD inventory. No includes, entity declarations or execution."""
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

def read(path):
    if path.stat().st_size > 32 * 1024 * 1024:
        raise ValueError("SVD exceeds the 32 MiB limit")
    text = path.read_text(encoding="utf-8-sig")
    if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
        raise ValueError("external definitions are not permitted")
    node = ET.fromstring(text)
    for item in node.iter():
        item.tag = item.tag.rsplit("}", 1)[-1]
    if node.tag != "device":
        raise ValueError("expected a CMSIS-SVD device")
    peripherals = {}
    for p in node.findall("./peripherals/peripheral"):
        name = p.findtext("name", "").strip()
        if not name or name in peripherals:
            raise ValueError("missing or duplicate peripheral name")
        base = p.findtext("baseAddress")
        irqs = {}
        for irq in p.findall("interrupt"):
            irq_name = irq.findtext("name")
            value = irq.findtext("value")
            if irq_name and value:
                irqs[irq_name] = int(value.strip(), 0)
        peripherals[name] = dict(base=int(base.strip(), 0) if base else None,
                                 interrupts=irqs, derived_from=p.get("derivedFrom"))
    if not peripherals:
        raise ValueError("no peripheral information")
    return dict(name=node.findtext("name"), version=node.findtext("version"),
                cpu=node.findtext("cpu/name"), peripherals=peripherals,
                scope="Inventory only; aliases, inheritance, register semantics, pinmux and errata require review.")

if __name__ == "__main__":
    try:
        print(json.dumps(read(Path(sys.argv[1]))))
    except (OSError, ValueError, ET.ParseError) as error:
        sys.exit(f"SS631 {error}")
