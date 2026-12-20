"""Offline pipeline evidence and execution-gate checks. No board or host toolchain needed."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "acceptance"))
import pipeline_bench as demo
from replay import read, require


def reject(call):
    try:
        call()
    except ValueError:
        return
    raise AssertionError("invalid input accepted")


def mutations():
    original = read(demo.SAVED)
    demo.review(original)
    samples = original["boards"]["f407ve"]["samples"]
    edits = [
        (("program", "probe"), "not-for-export"),
        (("program", "model"), "other"),
        (("program", "cpuid"), "410fc271"),
        (("program", "idcode"), "10076469"),
        (("program", "rdp"), "00"),
        (("program", "write_protection"), True),
        (("program", "verified"), 1),
        (("program", "lean_theorems"), 0),
        (("program", "mode"), "Standard"),
        (("program", "config"), "0" * 64),
        (("program", "elf"), "0" * 64),
        (("image", "project", "filter.rs"), "0" * 64),
        (("image", "segments"), []),
        (("image", "unit"), 16000),
        (("image", "ram_bank"), 0),
        (("cpu", "rcc_cfgr_raw"), "0x8"),
        (("cpu", "systick_load"), 32000),
        (("cpu", "matched_elf"), False),
        (("cpu", "halted_for_snapshots"), False),
        (("cpu", "ccr"), "0x10000"),
        (("cpu", "vtor"), "0x8000100"),
        (("cpu", "cfsr"), 1),
        (("address",), 0x20000000),
        (("samples", 0, 0, 1), 0),
        (("samples", 0), [[15, 1226, 0]] * 2),
        (("samples", 0), [[25, 0, 0]] * 2),
        (("samples", 1), [[43, 1118, 1]] * 2),
        (("samples", 1), [[43, 1118, False]] * 2),
        (("samples", 1), samples[0]),
        (("again", "samples"), samples),
        (("again", "utc"), original["boards"]["f407ve"]["utc"]),
        (("again", "gap_ms"), 0),
        (("again", "cpu", "matched_elf"), False),
    ]
    for keys, new in edits:
        data = deepcopy(original)
        item = data["boards"]["f407ve"]
        for key in keys[:-1]:
            item = item[key]
        item[keys[-1]] = new
        reject(lambda: demo.review(data))
    return len(edits)


def gates():
    # If any control were to reach the adapter, stop before the first access.
    row = read(demo.SAVED)["boards"]["f407ve"]
    args = SimpleNamespace(board="f407ve", project=".", run_id="review-pretend", probe="test-probe",
                           confirm=None, execute=False, observe_only=None, expect_elf=None)
    with patch.object(demo, "bind", return_value=(row["image"], row["address"], ())), \
            patch.object(demo.swd, "confirm_core", side_effect=AssertionError("unexpected probe use")), \
            patch.object(demo, "program", side_effect=AssertionError("unexpected program")), \
            patch.object(demo.swd, "read_status", side_effect=AssertionError("unexpected read")), \
            patch.object(demo.bench, "location", return_value=Path(__file__).with_suffix(".unused")):
        require(demo.attempt(args)["dry_run"] is True, "expected plan only")
        args.execute = True
        reject(lambda: demo.attempt(args))
        args.confirm = "STM32G474RCT6@SWD-HSI"
        reject(lambda: demo.attempt(args))
        args.confirm = row["program"]["board"]
        reject(lambda: demo.attempt(args))
        args.expect_elf = "0" * 64
        reject(lambda: demo.attempt(args))


if __name__ == "__main__":
    gates()
    require([demo.average(n) for n in (16, 17, 18)] == [1021, 1072, 1251], "different average sequence")
    print("PASS", mutations(), "observation controls, plan and four execution gates, no board")
