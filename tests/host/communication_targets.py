"""Exercise mixed-language IPC with the actual Thumb-1/Thumb-2 SVC stubs."""
import argparse
from pathlib import Path
import tempfile

from cortex_models import CASES
from editor import ROOT, run


def exercise(home, example, target):
    project = home / f"test_{example}"
    run("new", project, example)
    if target == "f103":
        hardware = ROOT / "examples/f103/hardware.toml"
    else:
        base = home / "base"
        run("port", "new", base, "--level", "arch", "--mcu", target)
        hardware = base / "hardware.toml"
    (project / "hardware.toml").write_bytes(hardware.read_bytes())
    if example == "blocks":
        cfg = project / "system.toml"
        cfg.write_text(cfg.read_text().replace("mpu = true","mpu = false")
                       .replace("enforce_permissions = true","enforce_permissions = false")
                       .replace("flash_bytes = 16384\nram_bytes = 8192\n",""))
    test = run("test", project)
    assert "RESULT 0 FAULTS 0" in test["simulation"]
    check = run("verify", project, "--simulation")
    assert check["verification"]["status"] == "PASS" and check["image"] == "IMAGE_CONSISTENT"
    print("PASS", example, target, test["flash_programmed"], "B flash,",
          test["ram_reserved"], "B RAM", flush=True)


if __name__ == "__main__":
    targets = ["f103", *[case[0] for case in CASES]]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--example", default="frames")
    parser.add_argument("target", nargs="*")
    args = parser.parse_args()
    if not __debug__ or not set(args.target).issubset(targets):
        raise SystemExit("Enable assertions and specify supported targets")
    for target in args.target or targets:
        with tempfile.TemporaryDirectory(prefix="SSRTOS communication ") as tmp:
            exercise(Path(tmp), args.example, target)
