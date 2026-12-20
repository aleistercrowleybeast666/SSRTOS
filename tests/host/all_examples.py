"""Rebuild and independently verify every shipped example in place. No probes."""
import argparse
import json
from pathlib import Path

from editor import ROOT, run
from flash_layout import check_flash


def check(example, simulation):
    project = ROOT / "examples" / example["id"]
    dev = example["mode"] == "Protected"
    arguments = ["--protected-dev"] if dev else []
    status = "test" if simulation else "build"
    output = "simulation" if simulation else "protected-dev" if dev else "build"
    result = run(status, project, *arguments)
    assert result["image"] == "IMAGE_CONSISTENT"
    if dev:
        assert result["status"] == "PROTECTED_DEV_UNVERIFIED" and result["lean_theorems"] > 0
    checked = run("verify", project, *arguments, *(["--simulation"] if simulation else []))
    assert not checked["verified_protected"] and not checked["hardware_verified"]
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
                bin_sha256=checked["bin_sha256"], hardware_verified=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("examples", nargs="*")
    parser.add_argument("--output", type=Path, default=ROOT / "target/acceptance/examples.json")
    options = parser.parse_args()
    catalog = run("catalog")
    templates = {r["id"]: r for r in catalog["templates"]}
    assert templates.keys() == {p.parent.name for p in (ROOT / "examples").glob("*/system.toml")}
    if not __debug__ or not set(options.examples).issubset(templates):
        raise SystemExit("Enable assertions and choose an existing template")
    sim_only = {r["mcu"] for r in catalog["profiles"] if r["simulation_only"]}
    accepted, failures = [], []
    for name in options.examples or sorted(templates):
        item = templates[name]
        # Do not silently lose coverage if an existing template stops working in QEMU.
        assert item["requires_board"] == (name in ("f103_adc", "sd_read", "sd_fat")), name
        for simulation in [False, True]:
            if simulation and item["requires_board"]:
                run("test", ROOT / "examples" / name, error="SS512")
                print(f"PASS {name} device initialization requires hardware (SS512)", flush=True)
                continue
            if not simulation and item["mcu"] in sim_only:
                continue
            try:
                accepted.append(check(item, simulation))
            except Exception as error:
                failures.append((name, "simulation" if simulation else "build"))
                print("FAIL", *failures[-1], str(error)[:1100], flush=True)
    if failures:
        raise SystemExit(f"Checks failed: {failures}")
    options.output.parent.mkdir(exist_ok=True, parents=True)
    options.output.write_text(json.dumps(accepted, indent=2)+"\n", encoding="utf-8", newline="\n")
    print("Verified", len(accepted), "images", flush=True)


if __name__ == "__main__":
    main()
