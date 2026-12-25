"""Audit the hand-reviewed ADC paths against a user's installed STM32 CMSIS and LL macros."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tomllib

import inventory

SOURCE = Path(__file__).resolve().parents[2] / "platform/stm32/analog.toml"
DEVICES = ["F103xB", "F407xx", "F401xC", "F401xE", "F405xx", "F411xE", "F415xx", "F417xx",
           "G474xx", "H743xx", "C031xx", "C071xx", "G071xx"]
# Macros name a channel, not the instances wired to it. This is a separate
# review of the converter restrictions in the reference manuals and LL notes.
ROUTES = {"g474": {"ADC1": "tvb", "ADC3": "vb", "ADC4": "v", "ADC5": "tvb"},
          "h743": {"ADC3": "tvb"}, "f103": {"ADC1": "tv"},
          "c031": {"ADC1": "tv"}, "c071": {"ADC1": "tv"}}
KEYS = {"v": ("VREFINT", "vref"), "t": ("TEMPSENSOR", "temperature"), "b": ("VBAT", "vbat")}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def identity(path):
    terms = inventory.license_info(path.parents[1])
    if not terms.get("notice"):
        raise ValueError(("missing source notice", path.name))
    return dict(file=path.name, sha256=digest(path), terms=terms)


def audit(gcc, parts, tag, table):
    profile = tag[:4].lower()
    key = "f407" if profile.startswith("f4") else profile
    model = profile if profile in table else key
    info = parts[key.upper()]
    device = "STM32" + tag
    cmsis = Path(info["cmsis"]) / (device.lower() + ".h")
    inc = Path(info["hal"])
    ll = inc / ("stm32" + tag[:2].lower() + "xx_ll_adc.h")
    options = [gcc, "-x", "c", "-std=c11", "-D" + device, "-mthumb",
               "-mcpu=cortex-" + {"F1": "m3", "C0": "m0plus", "G0": "m0plus",
                                   "H7": "m7"}.get(tag[:2], "m4")]
    options += ["-I" + info[name] for name in ("cmsis", "core", "hal")]
    include = f"#include <{ll.name}>\n"
    macros = subprocess.check_output(options + ["-E", "-dM", "-"], input=include.encode()).decode()
    names = re.findall(r"(?m)^#define LL_ADC_CHANNEL_(TEMPSENSOR\w*|VBAT|VREFINT)\s+"
                       r"\(LL_ADC_CHANNEL_(\d+)", macros)
    delay = int(re.search(r"(?m)^#define LL_ADC_DELAY_TEMPSENSOR_STAB_US\s+\(\s*(\d+)", macros)[1])
    channels = {}
    selected = set()
    for adc, available in ROUTES.get(model, {"ADC1": "tvb"}).items():
        inputs = {}
        for code in available:
            macro, field = KEYS[code]
            if model == "g474" and code == "t":
                macro += "_" + adc
            inputs[field] = int(dict(names)[macro])
            selected.add(macro)
        if inputs.get("temperature", -1) == inputs.get("vbat", -2):
            inputs["shared"] = True
        channels[adc] = inputs
    if selected != set(dict(names)) or channels != table[model]:
        raise ValueError((device, channels, table[model]))
    legacy = model.startswith("f")
    bits = {"TEMPSENSOR": 23, "VREFINT": 23 if legacy else 22}
    if "VBAT" in selected:
        bits["VBAT"] = 22 if legacy else 24
    budget = 25 if legacy else 150
    assertions = [f'_Static_assert(LL_ADC_PATH_INTERNAL_{n}==(1UL<<{b}),"{n}");' for n,b in bits.items()]
    assertions.append(f'_Static_assert(LL_ADC_DELAY_TEMPSENSOR_STAB_US<={budget},"delay");')
    subprocess.run(options + ["-fsyntax-only", "-"], input=(include + "\n".join(assertions)).encode(), check=True)
    return dict(device=device, profile=model, controllers=channels, enable_bits=bits, ll_delay_us=delay,
                cmsis=identity(cmsis), ll=identity(ll), version=inventory.hal_version(inc))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", type=Path, required=True)
    parser.add_argument("--gcc", default="arm-none-eabi-gcc")
    parser.add_argument("--record", type=Path)
    args = parser.parse_args()
    parts = json.loads(args.local.read_bytes())["parts"]
    table = tomllib.loads(SOURCE.read_text(encoding="utf8"))
    rows = [audit(args.gcc, parts, tag, table) for tag in DEVICES]
    if set(table) != {r["profile"] for r in rows}:
        raise ValueError("unaudited ADC map")
    result = dict(scope="Macro expansion, static enables, startup delay and curated instance restrictions. No conversion performed.",
                  compiler=subprocess.check_output([args.gcc, "--version"]).decode().splitlines()[0],
                  table=digest(SOURCE), audit=digest(Path(__file__)), sources=rows)
    if args.record:
        args.record.write_text(json.dumps(result, indent=2)+"\n", encoding="utf8", newline="\n")
    print("PASS", len(rows), "device headers and LL ADC mappings")


if __name__ == "__main__":
    main()
