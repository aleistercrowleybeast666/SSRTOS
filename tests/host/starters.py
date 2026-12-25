"""Check every advertised portable template/MCU pair. No probe access."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import tomllib

from editor import ROOT, run

PARTS = {
    "STM32F407VET6": ("LQFP100", 16, 128, 128),
    "STM32G474RCT6": ("LQFP64", 16, 128, 96),
    "STM32H743ZIT6": ("LQFP144", 64, 128, 512),
    "STM32F103C8T6": ("LQFP48", 8, 64, 20),
    "STM32F407VGT6": ("LQFP100", 16, 128, 128),
    "STM32F407ZET6": ("LQFP144", 16, 128, 128),
    "STM32G474RET6": ("LQFP64", 16, 128, 96),
}
TEMPLATES = ("minimal", "components", "bus", "mixed", "rust_app", "services", "control_loop",
             "protected_records", "protected_app", "protected_small", "dual_storage", "multiboard_demo", "usb_cdc", "serial_nor")


def read(folder, name):
    return tomllib.loads((folder / (name + ".toml")).read_text(encoding="utf-8"))


def check(root, template, mcu, build):
    path = root / (template + "_" + mcu)
    created = run("new", path, template, "--mcu", mcu, "--shared-sdk")
    cdc = template == "usb_cdc"
    nor = template == "serial_nor"
    board = "USB-FS-HSI48" if cdc else "QUADSPI-Bank1-example" if nor else "SWD-HSI"
    assert (created["mcu"], created["board"]) == (mcu, board)
    assert run("editor", path)["model"] == run("validate", path)
    hw = read(path, "hardware")
    package, mhz, flash, ram = PARTS[mcu]
    if cdc and mcu.startswith("STM32C071"):
        mhz = 48
        assert hw["clock"]["source"] == "HSI"
    assert (hw["mcu"], hw["package"], hw["board"], hw["cpu_hz"], hw["flash_bytes"], hw["ram_bytes"]) == (
        mcu, package, board, mhz * 1_000_000, flash * 1024, ram * 1024)
    assert not any(hw.get(k) for k in ("sdram", "icache", "dcache", "external"))
    if cdc:
        assert hw["pins"] == {"PA11":"USB_DM", "PA12":"USB_DP"}
        assert [(d["name"],d["settings"]) for d in hw["devices"]] == [("USB",{"init":1})]
    elif nor:
        [device] = hw["devices"]
        assert device["name"]=="QUADSPI" and device["settings"]=={"init":1,"nor_blocks":1}
        assert device["irq"]==(95 if mcu.startswith("STM32G4") else 92)
        assert set(hw["pins"])==set(device["pins"]) and len(device["pins"])==6
    else:
        assert not hw.get("devices") and not hw.get("pins")
    origin = ROOT / "examples" / template
    expected = read(origin, "system")
    expected["name"] = path.name
    assert read(path, "system") == expected
    for app in expected["apps"]:
        for src in app["sources"]:
            assert (origin / src).read_bytes() == (path / src).read_bytes()
    if build:
        result = run("build", path)
        output = run("verify", path)
        assert result["image"] == "IMAGE_CONSISTENT" and output["verification"]["status"] == "PASS"
        print("PASS", template, mcu, result["flash_programmed"], result["ram_reserved"],
              output["elf_sha256"], flush=True)


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--build", action="store_true", help="also cross-compile and check all starter images")
    args.add_argument("--only",choices=TEMPLATES,help="check only the affected template on every eligible part")
    opts = args.parse_args()
    if not __debug__:
        raise RuntimeError("assertions required")
    data = run("catalog")
    catalog = data["templates"]
    supported={r["mcu"] for r in data["profiles"] if r["mcu"].startswith("STM32")}
    assert len(supported)>=112 and set(PARTS)<=supported
    for row in data["profiles"]:
        part=row["mcu"]
        if part in supported:
            hw=(row["package"],row["clock_hz"]//1_000_000,min(128,row["flash_bytes"]//1024),row["ram_bytes"]//1024)
            assert PARTS.get(part,hw)==hw
            PARTS[part]=hw
    assert set(PARTS)==supported
    with tempfile.TemporaryDirectory(prefix="ss-starters-") as tmp:
        d = Path(tmp)
        cases = []
        for row in catalog:
            template = row["id"]
            targets = row["starter_mcus"]
            if template not in TEMPLATES:
                assert targets == []
                continue
            if template == "usb_cdc":
                eligible = {p for p in supported if p.startswith(("STM32G4","STM32C071"))}
            elif template=="serial_nor":
                eligible = {p for p in supported if p[5:9] in
                            ("G471","G473","G474","G483","G484","G491","G4A1","H742","H743","H750","H753")
                            and p[9]!="K"}
            elif template in ("minimal","rust_app","mixed","components","bus"):
                eligible = supported
            else:
                if template in ("services","control_loop"):
                    eligible = {p for p in supported if PARTS[p][3]>=64}
                else:
                    eligible = {p for p in supported if p[5:9] in
                                ("F401","F405","F407","F411","F415","F417","G471","G473","G474","G483","G484","G491","G4A1",
                                 "H742","H743","H750","H753")}
                if template=="protected_small":
                    eligible.update(p for p in supported if p[5:9] in ("G431","G441") and PARTS[p][2]>=64)
                if template=="control_loop":
                    eligible.update(p for p in supported if p[5:9] in ("G431","G441"))
                if template in ("dual_storage","protected_records"):
                    eligible = {p for p in eligible if PARTS[p][3] > 64}
            assert len(targets)==len(eligible) and set(targets)==eligible,(template,set(targets)^eligible)
            cases.extend((template, part) for part in targets)
        assert len(cases) >= 952
        if opts.only:
            cases=[c for c in cases if c[0]==opts.only]
            assert cases
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(lambda case:check(d,*case,opts.build),cases))
        tested=len(cases)
        for name, mcu in (("protected_records", "STM32F103C8T6"), ("sd_read", "STM32F407VET6"),
                          ("stepped_io", "STM32G474RCT6"), ("minimal", "not-a-part")):
            run("new", d / "bad", name, "--mcu", mcu, error="SS015")
            assert not (d / "bad").exists()
        run("new", d / "defaults", "--mcu", "STM32H743ZIT6")
        assert read(d / "defaults", "system")["apps"][0]["name"] == "blink"
        run("new", d / "defaults", "--mcu", "STM32F407VET6", error="SS012")
        assert read(d / "defaults", "hardware")["mcu"] == "STM32H743ZIT6"
        run("new", d / "ordinary", "components")
        assert read(d / "ordinary", "hardware") == read(ROOT / "examples/components", "hardware")
    print("PASS", tested, "starter configurations, defaults, unsupported migrations and existing files")


if __name__ == "__main__":
    main()
