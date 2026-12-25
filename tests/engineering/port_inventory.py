"""Inventory locally installed STM32Cube headers. Keep only digests and declaration counts."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/stm32"))
from inventory import db_path, encode, hal_inventory, products, summary, require

BASE = Path(__file__).with_name("port-inventory.json")


def check(data):
    require(data["cubemx"]["count"] > 0 and data["cubemx"]["packages"] > 0, "missing part counts")
    for family in ("F103", "F407", "G474", "H743", "C031"):
        info = data["drivers"][family]
        require(info["license"]["redistribute"] is False and len(info["headers"]) > 20,
                "incomplete or redistributed source")
        for module in ("UART", "SPI", "I2C", "TIM", "ADC"):
            require(info["modules"][module]["hal"]["declarations"] > 0, family + "/" + module)
        print(family, "HAL", info["version"], len(info["headers"]), "headers")
    print("PASS lexical inventory", data["cubemx"]["count"], "catalog references")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", type=Path, help="private input paths JSON, never packaged")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.local:
        lab = json.loads(args.local.read_bytes())
        db = db_path(lab.get("mx"))
        data = dict(cubemx=summary(db, products(db)), drivers={
            f: hal_inventory(Path(d["hal"])) for f, d in sorted(lab["parts"].items())})
    else:
        data = json.loads(BASE.read_bytes())
    check(data)
    if args.out and args.local:
        with args.out.open("xb") as f:
            f.write(encode(data))
    elif args.local:
        require(data == json.loads(BASE.read_bytes()), "local inputs differ from baseline")


if __name__ == "__main__":
    main()
