"""Exercise the pin-free fixture and replay logic offline. Never opens SWD."""
import argparse
from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import tomllib

from editor import ROOT, run
from stepped_build import check_features
sys.path.insert(0, str(ROOT / "tests/hardware"))
import stepped


def reject(func, *args):
    try:
        func(*args)
    except ValueError:
        return
    raise AssertionError(f"{func.__name__} accepted a deliberately invalid record")


def fake_row(model, round_number):
    """Synthetic parser input only. Never saved as a test or hardware result."""
    r = round_number
    internal = r if model == "STM32F407VET6" else 0
    return [0x53534931, 1, 0, r, 40 * (r - 1) + 21, 0, 10, r, r, r - 1, r, r,
            3 * internal, internal, 112, 32000, r]


def parser_tests(model):
    first, second = fake_row(model, 11), fake_row(model, 36)
    torn = first.copy()
    torn[-1] += 1
    rows = stepped.snapshots([[torn, first], [second]], model)
    delta = stepped.progress(rows, model)
    assert delta["rounds"] == 25 and delta["completed_tx"] == 25
    assert ("spi_generation" in delta) == (model == "STM32F407VET6")
    result = dict(test="bench_stepped", events=[], result="PASS", scope=stepped.scope(model),
                  vtor="0x8000000", cfsr=0, matched_elf=True, frequency_measured=False,
                  systick_load=stepped.BOARDS[stepped.NAMES[model]][2] // 500 - 1,
                  snapshots=rows, delta=delta)
    stepped.replay(result, model)
    reject(stepped.snapshots, [[first[:-1]], [second]], model)
    reject(stepped.snapshots, [[torn], [second]], model)
    reject(stepped.progress, rows[::-1], model)
    reject(stepped.progress, rows[:1], model)
    reject(stepped.progress, [rows[0], rows[0]], model)
    for i, key in enumerate(stepped.FIELDS):
        bad = deepcopy(result)
        bad["snapshots"][0][key] = 0 if first[i] else 1
        reject(stepped.replay, bad, model)
    for key, value in (("scope", {"external_pads": True}), ("delta", {"rounds": 25}),
                       ("matched_elf", False), ("events", [1]), ("systick_load", 3),
                       ("cfsr", 1), ("frequency_measured", True), ("test", "bench_dma")):
        reject(stepped.replay, dict(result, **{key: value}), model)


def check(path, board, matrix):
    path.mkdir()
    source = stepped.layout(board)
    (path / "hardware.toml").write_text("".join(f"{k} = {v!r}\n" for k, v in source.items()),
                                         encoding="ascii", newline="\n")
    stepped.materialize(board, path)
    hw, system = [tomllib.loads((path / f"{kind}.toml").read_text(encoding="ascii"))
                  for kind in ("hardware", "system")]
    stepped.validate_plan(hw, system)
    reject(stepped.validate_plan, dict(hw, pins={"PA2": "USART2_TX"}), system)
    reject(stepped.validate_plan, dict(hw, devices=hw["devices"] + [dict(name="GPIOA")]), system)
    reject(stepped.validate_plan, dict(hw, mcu="STM32F103C8T6"), system)
    reject(stepped.validate_plan, hw, dict(system, mode="Standard"))
    changed = deepcopy(hw)
    changed["devices"][0]["settings"]["internal_test"] = 0
    reject(stepped.validate_plan, changed, system)
    if len(hw["devices"]) > 1:
        changed = deepcopy(hw)
        changed["devices"][1]["settings"]["internal_test"] = 0
        reject(stepped.validate_plan, changed, system)
    parser_tests(hw["mcu"])
    run("validate", path)
    if matrix:
        image = run("build", path)
        verified = run("verify", path)
        assert image["image"] == verified["image"] == "IMAGE_CONSISTENT"
        assert not verified.get("hardware_verified", False)
        check_features(image, protected=True, bus=board == "f407ve", rx=True)
    print("PASS", board, "pin-free fixture and synthetic evidence rejections",
          "with cross-build" if matrix else "", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="ss-stepped-", dir=ROOT / "target") as work:
        for name in stepped.BOARDS:
            check(Path(work) / name, name, args.matrix)
