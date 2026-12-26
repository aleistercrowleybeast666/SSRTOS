"""Compare 43 reset starters with the pin-free core configuration of their reference.

Uses the local CMSIS inputs for *both* native and reset maps. No vendor files
are copied to the project or published. No target is connected or programmed.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from reference_drivers import ROOT, call, stamp
import stm32_compare as compare
from stm32_compare import cmsis
import stm32_contracts as contracts
import stm32_modes as modes
import stm32_reference as ref
from stm32_reference import require
import stm32_reset_scope as scope


def fields(path, family):
    h = cmsis.Header(path)
    f4 = family == "STM32F4"
    names = ("TIM5", "TIM2" if f4 else "TIM1", "USART2", "DMA1",
             "ADC3" if family == "STM32H7" else "ADC1", "SPI1" if f4 else "DMAMUX1", "RCC", "DBGMCU")
    selected = {name: h.peripheral(name) for name in names}
    require(all(isinstance(item["base"], int) and item["registers"] for item in selected.values()),
            "absent register map")
    return dict(irq=h.irq, peripherals=selected)


def differences(a, b, family):
    expected = scope.masks(family)
    for instance in ("TIM5", "TIM1"):
        for name, (left, right) in expected.items():
            original, other = [d["peripherals"][instance]["registers"][name]["fields"][name]
                               for d in (a, b)]
            require(original == {"mask": left} and other == {"mask": right}, "unreviewed timer mask")
            # Retain both exact masks in the receipt. Compare every other
            # selected register, field, address and IRQ without exclusions.
            original["mask"] = right
    require(a == b, "other differences between CMSIS sources")
    return expected


def headers(index, lab, reference):
    sources = json.loads(lab.read_bytes())["parts"]
    receipts = {}
    for family, (anchor, _, lines) in ref.FAMILIES.items():
        row = index[anchor]
        bank = anchor[5:9]
        for line in lines:
            name = f"stm32{line.lower()}xx.h"
            a = Path(sources[bank]["header"]).with_name(name)
            b = compare.includes(reference, name[:7]+"xx")/name
            checks = [compare.review(p, bank, 5, 50, row["cpu"], row["fpu"]) for p in (a, b)]
            require(checks[0][0] == checks[1][0] == row["irq_count"], "CMSIS IRQ coverage")
            before, after = fields(a, family), fields(b, family)
            delta = differences(before, after, family)
            receipts[line] = dict(native=checks[0][1], reset=checks[1][1], vectors=checks[0][0],
                                  selected_fields=ref.identity(after), mask_delta=delta)
    return receipts


def common(files, cfg, client, row, anchor):
    hardware, system = dict(cfg["hardware"]), dict(cfg["system"])
    require(hardware.pop("mcu") == system.pop("name") == row["part"]
            and hardware.pop("package") == row["package"] and hardware["flash_bytes"] == 131072
            and hardware["ram_bytes"] == row["ram_bytes"] and hardware["cpu_hz"] == row["clock_hz"]
            and hardware["ram_bank"] == "Main" and not hardware["devices"] and not hardware["pins"]
            and not hardware["icache"] and not hardware["dcache"] and not hardware["external"]
            and system["mode"] == "Protected" and system["kernel"]["mpu"]
            and system["kernel"]["recovery"] and system["kernel"]["enforce_permissions"]
            and system["build"] == dict(opt="0", lean=True, impact=True, lto=False)
            and len(system["apps"]) == 1 and not system["apps"][0]["permissions"], "starter changed")
    checked = dict(files)
    require(json.loads(checked.pop("resolved.json")) == cfg, "resolved input mismatch")
    tag = stamp(cfg)
    binding = checked["bindings.rs"]
    require(binding.count(tag) == binding.count(b"static IMAGE_CONFIG:") == 1, "incorrect config stamp")
    binding = binding.replace(tag, b"<configuration>", 1)
    if row["native"]:
        require(hardware.pop("board") == "SWD-HSI" and "target" not in hardware
                and row["part"] == anchor, "unexpected native reference")
    else:
        target = hardware.pop("target")
        family = row["family"]
        require(hardware.pop("board") == "CubeMX-Protected" and target["source"] == "cubemx"
                and target["family"] == family and target["series"] == family.lower()+"xx"
                and target["cmsis_define"] == row["part"][:9]+"xx"
                and target["cpu"] == row["cpu"] and target["fpu"] == row["fpu"]
                and target["flash_base"] == 0x08000000 and target["flash_max_bytes"] == row["code_bytes"]
                and target["ram_base"] == (0x24000000 if family == "STM32H7" else 0x20000000)
                and target["ram_max_bytes"] == row["ram_bytes"] and target["irq_count"] == row["irq_count"]
                and target["reset_clock_hz"] == row["clock_hz"] and target["db_version"] == "DB.6.0.150",
                "reset target drift")
        declaration = f"const RESET_COMPARE:ss_stm32::budget::Clock=ss_stm32::budget::Clock::{anchor[5:9]};\n".encode()
        require(binding.count(declaration) == 1, "wrong compare initializer")
        binding = binding.replace(declaration, b"", 1)
    require(b"RESET_COMPARE" not in binding and
            {"app_0/app.ld", "link.ld", "timing.json", "devices.json", "partitions.json"} <= checked.keys(),
            "unknown generated files")
    checked["bindings.rs"] = binding
    return dict(hardware=hardware, system=system, client=ref.sha(client),
                files={k: sha256(blob).hexdigest() for k, blob in checked.items()})


def project(cli, row, anchor):
    with TemporaryDirectory(prefix="ss-reset-") as root:
        name = row["part"]
        path = Path(root)/name
        call(cli, "new", path, "protected_app", "--mcu", name, "--shared-sdk")
        status = call(cli, "assess", path)
        expected = "native" if row["native"] else "reset_cpu_mpu_compare"
        require(status["mode"] == "Protected" and status["protected"]["configuration"] == "PASS"
                and status["physical"]["status"] == "UNKNOWN" and status["part"] == name
                and status["protected_scope"] == expected and status["automatic_fallback"] is False
                and status["mpu"] is True and status["budget_timer"] == row["budget_timer"]
                and not status["devices"], "unexpected starter assessment")
        output = call(cli, "generate", path)
        require(output["mode"] == "Protected" and output["compiled"] is False, "wrong operation")
        directory = path/".ss/generated"
        files = {p.relative_to(directory).as_posix(): p.read_bytes() for p in directory.rglob("*") if p.is_file()}
        cfg = json.loads(files["resolved.json"])
        shared = common(files, cfg, path/"client.c", row, anchor)
        if row["native"]:
            return shared, None
        target = cfg["hardware"]["target"]
        return shared, dict(anchor=anchor, configuration=contracts.tag(cfg), shared=ref.identity(shared),
                            profile=target["profile_sha256"], db=target["db_sha256"],
                            hardware=ref.sha(path/"hardware.toml"), system=ref.sha(path/"system.toml"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", required=True, type=Path)
    parser.add_argument("--lab", required=True, type=Path, help="local input manifest for variants.py")
    parser.add_argument("--ref", type=Path, default=Path(os.environ.get(
        "STM32_REF_DIR", Path(os.environ.get("SS_TOOLS", Path.home()))/"STM32-Reference")))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    cli = args.cli.resolve(strict=True)
    require(ref.sha(cli) == scope.inputs()["cli"], "use the recorded ss executable")
    table = json.loads((ROOT/"docs/stm32-support.json").read_bytes())
    index = modes.catalogue(call(cli, "stm32", "modes"), table, json.loads((ROOT/modes.HISTORY).read_bytes())["runs"])
    mapping = ref.plan(index, table)
    profiles, source = {}, headers(index, args.lab, args.ref)
    print(len(source), "pairs of CMSIS headers checked", flush=True)
    anchors = {p: project(cli, index[p], p)[0] for p, _, _ in ref.FAMILIES.values()}
    for chip, anchor in scope.candidates(index, mapping).items():
        shared, result = project(cli, index[chip], anchor)
        require(shared == anchors[anchor], chip+" application or layout drift")
        profiles[chip] = result
        print(chip, "shared layout, separate reset initialization", flush=True)
    report = dict(schema=1, status="PASS", physical="NOT RUN", native_grants=False, inputs=scope.inputs(),
                  headers=source, anchors={k: ref.identity(v) for k, v in anchors.items()}, profiles=profiles)
    scope.verify(report, index, mapping, {})
    if args.out:
        with args.out.open("x", encoding="utf8", newline="\n") as out:
            out.write(json.dumps(report, sort_keys=True, indent=2)+"\n")
    else:
        require(report == json.loads(scope.LEDGER.read_bytes()), "changed reset profiles")
    print("PASS", len(profiles), "generated profiles. No native grants or board observations transferred.")


if __name__ == "__main__":
    main()
