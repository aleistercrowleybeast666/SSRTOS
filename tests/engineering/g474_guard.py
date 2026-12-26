"""Offline pin-free G474RE preparation, guard layout checks and RC reference.

Never enumerate a probe or launch a target. No output is a permit to program.
"""
from argparse import ArgumentParser
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import tomllib

from tier_b_lab import CLI, ROOT, run_ss, save, sha
sys.path.insert(0, str(ROOT / "tests/hardware"))
import accept
import guard
import prepare


def reject(what):
    try:
        what()
    except ValueError:
        return
    raise AssertionError("accepted invalid guard record")


def inspect(board, case, work):
    path = prepare.prepare(board, case, work)
    assert accept.fixture(board, case, work) == path
    hw = tomllib.loads((path/"hardware.toml").read_text("utf8"))
    syscfg = tomllib.loads((path/"system.toml").read_text("utf8"))
    name = syscfg["name"]
    mcu = hw["mcu"]
    assert mcu == ("STM32G474RET6" if board == "g474re" else "STM32G474RCT6")
    assert hw["package"] == "LQFP64" and hw["board"] == "SWD-HSI" and hw["cpu_hz"] == 16000000
    assert not hw.get("pins") and not hw.get("devices") and hw["flash_bytes"] == 131072
    assert syscfg["mode"] == "Protected" and syscfg["kernel"]["tick_hz"] == 500
    guard.validate_plan(hw, syscfg)
    built = run_ss(["build", path])
    out = path/".ss/build"
    verified = run_ss(["verify", path])
    assert built["image"] == verified["image"] == "IMAGE_CONSISTENT"
    assert verified["verification"]["status"] == "PASS" and verified["lean_theorems"] > 0
    inspection = CLI.with_name("ss-verify" + CLI.suffix)
    image = json.loads(subprocess.check_output([inspection, path], cwd=ROOT, timeout=60))
    assert image == json.loads((out/"image.json").read_bytes())
    assert image["elf_sha256"] == verified["elf_sha256"] == sha(out/"firmware.elf")
    assert image["bin_sha256"] == verified["bin_sha256"] == sha(out/"firmware.bin")
    guard.validate_layout(image, name, mcu)
    timer = image["time_enforcement"]
    assert "reset_port_binding" not in timer and timer["source"] == "TIM5_CH1" and timer["irq"] == 50
    assert timer["unit_counts"] == 32000 and timer["hardware_status"] == "UNKNOWN"
    for change in ({"irq": 28}, {"source": "TIM2_CH1"}, {"forced_compare_vector": False},
                   {"unit_counts": 31999}, {"reset_port_binding": None}):
        bad = dict(image, time_enforcement=timer | change)
        reject(lambda: guard.validate_layout(bad, name, mcu))
    assert built["flash_programmed"] <= 131072 and built["ram_reserved"] <= hw["ram_bytes"]
    print("PASS", mcu, case, built["flash_programmed"], built["ram_reserved"], verified["lean_theorems"], flush=True)
    return dict(mcu=mcu, case=case, elf=verified["elf_sha256"], binary=verified["bin_sha256"],
                hardware=sha(path/"hardware.toml"), system=sha(path/"system.toml"),
                checks=verified["lean_theorems"], timer=timer, flash=built["flash_programmed"],
                ram=built["ram_reserved"], negative_controls=5, status="PASS")


def check(work):
    rows = [inspect("g474rc", "quota", work)]
    for case in prepare.RE_GUARD:
        rows.append(inspect("g474re", case, work))
    [re] = [r for r in rows if r["case"] == "quota" and r["mcu"] == "STM32G474RET6"]
    assert re["hardware"] != rows[0]["hardware"] and re["system"] == rows[0]["system"]
    old = json.loads((ROOT/"tests/acceptance/checkpoints/B3.json").read_bytes())["runs"]["g474rc-quota"]
    syscfg = tomllib.loads((work/"g474re-quota/system.toml").read_text("utf8"))
    wrong = dict(old["observation"], model=re["mcu"])
    reject(lambda: guard.replay(old["program"], wrong, syscfg))
    return rows


def main():
    p = ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path)
    p.add_argument("--keep", type=Path, help="retain artifacts in a fresh offline directory")
    args = p.parse_args()
    assert not args.out or not args.out.exists()
    if args.keep:
        folder = args.keep.absolute()
        if folder.resolve() != folder:
            raise ValueError("redirected destination")
        folder.mkdir(exist_ok=False)
        rows = check(folder)
    else:
        with TemporaryDirectory(dir=ROOT/"target") as temp:
            rows = check(Path(temp))
    save(args.out, __file__, dict(results=rows, relabelled_history_rejected=True,
         boundary="Offline guard plans and binaries only. No physical observation or replacement-board identification."))


if __name__ == "__main__":
    main()
