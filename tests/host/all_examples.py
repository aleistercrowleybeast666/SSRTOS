"""Rebuild and independently verify shipped examples in place or in scratch directories. No probes."""
import argparse
import json
from pathlib import Path
import re
import shutil
import tempfile

from editor import ROOT, run
from flash_layout import check_flash


def check(example, simulation, project=None):
    project = project or ROOT / "examples" / example["id"]
    dev = example["mode"] == "Protected"
    status = "test" if simulation else "build"
    output = "simulation" if simulation else "build"
    result = run(status, project)
    assert result["image"] == "IMAGE_CONSISTENT"
    if dev:
        assert result["status"] == "PROTECTED" and result["lean_theorems"] > 0
    checked = run("verify", project, *(["--simulation"] if simulation else []))
    assert checked["verification"]["status"] == "PASS" and checked["verification"]["scope"] == "artifact"
    info = json.loads((project / ".ss" / output / "image.json").read_bytes())
    check_flash(project / ".ss" / output, info["flash"])
    assert checked["bin_sha256"] == info["bin_sha256"] and checked["elf_sha256"] == info["elf_sha256"]
    system = run("validate", project)["system"]
    if simulation:
        assert result["simulation"]
        if system.get("self_test"):
            assert f"RESULT 0 FAULTS {system['self_test']['expected_faults']}" in result["simulation"]
    print("PASS", project.name, output, result["flash_programmed"], "B code,",
          result["ram_reserved"], "B RAM,", checked["lean_theorems"], "theorems", flush=True)
    return dict(example=project.name, target=example["mcu"], mode=example["mode"], output=output,
                status=result["status"], consistency=result["image"],
                flash_programmed=result["flash_programmed"], ram_reserved=result["ram_reserved"],
                theorems=checked["lean_theorems"], elf_sha256=checked["elf_sha256"],
                bin_sha256=checked["bin_sha256"], artifact=checked["verification"]["status"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("examples", nargs="*")
    parser.add_argument("--temporary", action="store_true", help="use a fresh copy per target, skip existing .ss files")
    parser.add_argument("--stm32", action="store_true", help="select STM32F103/F407/G474/H743 only")
    parser.add_argument("--output", type=Path, default=ROOT / "target/acceptance/examples.json")
    options = parser.parse_args()
    catalog = run("catalog")
    templates = {r["id"]: r for r in catalog["templates"]}
    assert templates.keys() == {p.parent.name for p in (ROOT / "examples").glob("*/system.toml")}
    if not __debug__ or not set(options.examples).issubset(templates):
        raise SystemExit("Enable assertions and choose an existing template")
    sim_only = {r["mcu"] for r in catalog["profiles"] if r["simulation_only"]}
    accepted, failures = [], []
    if options.stm32 and options.examples:
        raise SystemExit("choose --stm32 or named templates")
    names = options.examples or sorted(templates)
    if options.stm32:
        names = [name for name in names if templates[name]["mcu"].startswith("STM32")]
        assert len(names) == 49 and {"serial_nor", "uart_frames", "protected_small", "can_tickets", "protected_app", "multiboard_demo", "display_demo", "storage_demo", "dual_storage", "usb_cdc"} <= set(names), (
            "review STM32 template coverage", names)
    for name in names:
        item = templates[name]
        # Do not silently lose coverage if an existing template stops working in QEMU.
        assert item["requires_board"] == (name in ("can_tickets", "f103_adc", "sd_read", "sd_fat", "stepped_io", "storage_demo", "usb_cdc", "serial_nor", "uart_frames")), name
        for simulation in [False, True]:
            if not simulation and item["mcu"] in sim_only:
                continue
            try:
                def exercise(project):
                    if simulation and item["requires_board"]:
                        run("test", project, error="SS512")
                        print(f"PASS {name} device initialization requires hardware (SS512)", flush=True)
                        return
                    accepted.append(check(item, simulation, project))

                source = ROOT / "examples" / name
                if not options.temporary:
                    exercise(source)
                else:
                    with tempfile.TemporaryDirectory(prefix="ss-ex-") as tmp:
                        project = Path(tmp) / name
                        shutil.copytree(source, project, ignore=shutil.ignore_patterns(".ss"))
                        exercise(project)
            except Exception as error:
                failures.append((name, "simulation" if simulation else "build"))
                print("FAIL", *failures[-1], str(error)[:1100], flush=True)
    if failures:
        options.output.parent.mkdir(exist_ok=True, parents=True)
        # Keep successful cases for diagnosis, never publish an incomplete
        # table as a successful run or replace the last complete result.
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf8", newline="\n", delete=False,
                                         prefix="partial-", suffix=".json", dir=options.output.parent) as out:
            json.dump({"successful": accepted, "failed": failures}, out, indent=2)
        raise SystemExit(f"Checks failed: {failures}. Partial evidence in {out.name}")
    options.output.parent.mkdir(exist_ok=True, parents=True)
    options.output.write_text(json.dumps(accepted, indent=2)+"\n", encoding="utf-8", newline="\n")
    print("Verified", len(accepted), "images", flush=True)


if __name__ == "__main__":
    main()
