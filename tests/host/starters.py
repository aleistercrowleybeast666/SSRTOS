"""Check every advertised no-pad template/MCU pair. No probe access."""
import argparse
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
             "protected_records", "multiboard_demo")


def read(folder, name):
    return tomllib.loads((folder / (name + ".toml")).read_text(encoding="utf-8"))


def check(root, template, mcu, build):
    path = root / (template + "_" + mcu)
    created = run("new", path, template, "--mcu", mcu)
    assert (created["mcu"], created["board"]) == (mcu, "SWD-HSI")
    assert run("editor", path)["model"] == run("validate", path)
    hw = read(path, "hardware")
    package, mhz, flash, ram = PARTS[mcu]
    assert (hw["mcu"], hw["package"], hw["board"], hw["cpu_hz"], hw["flash_bytes"], hw["ram_bytes"]) == (
        mcu, package, "SWD-HSI", mhz * 1_000_000, flash * 1024, ram * 1024)
    assert not any(hw.get(k) for k in ("devices", "pins", "sdram", "icache", "dcache", "external"))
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
    opts = args.parse_args()
    if not __debug__:
        raise RuntimeError("assertions required")
    catalog = run("catalog")["templates"]
    with tempfile.TemporaryDirectory(prefix="ss-starters-") as tmp:
        d = Path(tmp)
        tested = 0
        for row in catalog:
            template = row["id"]
            targets = row["starter_mcus"]
            if template not in TEMPLATES:
                assert targets == []
                continue
            assert targets == list(PARTS)[:len(PARTS) if template == "minimal" else 3]
            for part in targets:
                check(d, template, part, opts.build)
                tested += 1
        assert tested == 31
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
