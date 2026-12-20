"""Offline checks of the small Standard example, its source identity and restoration."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "acceptance"))
import minimal_bench as h
from replay import read, require


def rejected(call):
    try:
        call()
    except ValueError:
        return
    raise AssertionError("unexpected acceptance")


def change(record, keys, value):
    result = deepcopy(record)
    obj = result
    for k in keys[:-1]:
        obj = obj[k]
    obj[keys[-1]] = value
    return result


def observations():
    data = read(h.SAVED)
    h.review(data)
    first = data["boards"]["f407ve"]["minimal"]
    ref = h.reference("f407ve")
    n = first["samples"][0][0][0]
    controls = [
        (("board",), "h743zi"), (("schema",), "unrelated"), (("inputs",), "0" * 64),
        (("address",), ref["address"] + 4), (("gap_ms",), 1000),
        (("program", "probe"), "not-for-export"), (("program", "rdp"), "00"),
        (("program", "model"), "STM32F407VGT6"), (("program", "lean_theorems"), 0),
        (("program", "mode"), "Protected"), (("program", "status"), "PROTECTED"),
        (("program", "verified"), 1), (("program", "write_protection"), True),
        (("program", "segments"), []), (("program", "elf"), "0" * 64),
        (("program", "config"), "0" * 64), (("program", "cpuid"), "410fc271"),
        (("program", "idcode"), "10076469"), (("program", "flash_kib_observed"), 128),
        (("cpu", "hsi_field"), False), (("cpu", "rcc_cfgr_raw"), "0x8"),
        (("cpu", "ccr"), "0x10000"), (("cpu", "vtor"), "0x8000400"),
        (("cpu", "systick_load"), 31999), (("cpu", "halted_for_snapshots"), False),
        (("cpu", "matched_elf"), False), (("cpu", "cfsr"), 1),
        (("samples", 0), [[True], [True]]), (("samples", 1), [[0], [0]]),
        (("samples", 0), [[n]]), (("samples", 0), [[n], [n + 1]]),
        (("utc",), "2020-01-01T00:00:00Z"),
    ]
    controls += [(("samples", 1), [[n + delta]] * 2) for delta in (-1, 0, 1, 7, 2 ** 32)]
    for keys, value in controls:
        rejected(lambda: h.check("f407ve", ref, change(first, keys, value)))
    for delta in (2, 6):
        row = change(first, ("samples", 1), [[n + delta]] * 2)
        require(h.check("f407ve", ref, row) == (n, n + delta), "lost boundary")
    stages = [
        (("before", "samples"), read(h.demo.SAVED)["boards"]["f407ve"]["samples"]),
        (("before", "program"), {}), (("again", "samples"), first["samples"]),
        (("again", "utc"), first["utc"]), (("again", "address"), ref["address"]),
        (("restored", "cpu", "matched_elf"), False), (("restored", "samples", 1, 0, 2), 1),
        (("restored", "program", "elf"), ref["elf"]), (("restored", "program", "lean_theorems"), 0),
        (("restored", "program", "observed_utc"), first["utc"]),
    ]
    for keys, value in stages:
        rejected(lambda: h.review(change(data, ("boards", "f407ve", *keys), value)))
    rejected(lambda: h.review(change(data, ("prior",), "0" * 64)))
    rejected(lambda: h.review(change(data, ("boards",), {})))
    with patch.object(h, "INPUT_SHA", "0" * 64):
        rejected(lambda: h.reference("f407ve"))
    return len(controls) + len(stages) + 3


def gates():
    plan = dict(board="f407ve", project=".", run_id="pretend", probe="test-probe", confirm=None,
                execute=False, expect_elf=None, observe_only=None)
    with patch.object(h, "bind", return_value=()), \
            patch.object(h.swd, "confirm_core", side_effect=AssertionError("unexpected probe")), \
            patch.object(h.swd, "read_status", side_effect=AssertionError("unexpected read")), \
            patch.object(h.demo, "program", side_effect=AssertionError("unexpected program")), \
            patch.object(h.bench, "location", return_value=Path(__file__).with_suffix(".unused")):
        require(h.attempt(SimpleNamespace(**plan))["dry_run"], "expected plan")
        plan["execute"] = True
        rejected(lambda: h.attempt(SimpleNamespace(**plan)))
        plan["confirm"] = "STM32G474RCT6@SWD-HSI"
        rejected(lambda: h.attempt(SimpleNamespace(**plan)))
        plan["confirm"] = "STM32F407VET6@SWD-HSI"
        rejected(lambda: h.attempt(SimpleNamespace(**plan)))
        plan["expect_elf"] = "0" * 64
        rejected(lambda: h.attempt(SimpleNamespace(**plan)))


if __name__ == "__main__":
    gates()
    print("PASS", observations(), "identity, measurement and restoration controls, two bounds and four gates, no SWD")
