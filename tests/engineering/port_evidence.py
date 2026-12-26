"""Cross-check that the offline starter page cannot promote unrelated evidence."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import stm32_modes as catalog


def negative(check, target, mutations):
    check(target)
    for path, value in mutations:
        revised = deepcopy(target)
        at = revised
        for key in path[:-1]:
            at = at[key]
        assert at[path[-1]] != value, path
        at[path[-1]] = value
        try:
            check(revised)
        except ValueError:
            continue
        raise AssertionError("mutation accepted " + str(path))
    return len(mutations)


def main():
    if not __debug__:
        raise SystemExit("enable assertions")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cli", type=Path, required=True)
    args = p.parse_args()
    exe = args.cli.resolve(strict=True)
    def run(*words):
        data = subprocess.check_output([exe, "stm32", "modes", *words, "--json"], cwd=ROOT)
        return json.loads(data)["data"]
    stock = run()
    table = json.loads((ROOT / "docs/stm32-support.json").read_bytes())
    runs = json.loads((ROOT / catalog.HISTORY).read_bytes())["runs"]
    index = catalog.catalogue(stock, table, runs)
    for name in catalog.KEYS:
        result = run("--class", name)
        assert [row["part"] for row in result["matches"]] == table["stm32_modes"]["classes"][name]
    assert [r["part"] for r in run("--filter", "stm32l476rgt6")["matches"]] == ["STM32L476RGTx"]
    assert run("--filter", "STM32L476RGT6Q")["matches"] == []
    assert [r["part"] for r in run("--filter", "G474", "--class", "protected_board_verified")["matches"]] == [
        "STM32G474RET6"]
    row = index["STM32G474RET6"]
    n = negative(lambda r: catalog.history(r, runs), row, [
        (("classification", "current_board"), "PASS"),
        (("classification", "historical_reference", "compiled_as"), "STM32G474RET6"),
        (("classification", "historical_reference", "hardware"), "STM32G474RCT6"),
        (("classification", "historical_reference", "elf_sha256"), "a" * 64),
        (("classification", "historical_reference", "run"), "f407ve-quota"),
        (("classification", "historical_reference", "applies_to_current_board"), True),
        (("part",), "STM32G474RCT6"),
    ])
    n += negative(lambda data: catalog.history(row, data), runs, [
        (("g474rc-quota", "observation", "matched_elf"), False),
        (("g474rc-quota", "program", "mode"), "Standard"),
        (("g474rc-quota", "wrap", "elf"), "b" * 64),
    ])
    limits = catalog.load_record("protected-limits", "protected_limits")
    n += negative(lambda data: catalog.limits(data, index), limits, [
        (("rejected", 0, "count"), 0), (("rejected", 0, "code"), "PASS"),
        (("links", 1, "build"), "PASS"), (("links", 0, "layout", "flash_nominal"), 65536),
    ])
    first = catalog.load_record("protected-proxies", "protected_proxies")
    replay = catalog.load_record("h563-host-wait", "protected_proxies")
    n += negative(lambda data: catalog.proxy_matrix(data, replay), first, [
        (("incomplete",), []), (("results", 0, "faults"), [3]), (("results", 0, "guard"), 32),
    ])
    n += negative(lambda data: catalog.proxy_matrix(first, data), replay, [
        (("previous", 0, "status"), "PASS"), (("previous", 1, "elf"), "c" * 64),
    ])
    builds = catalog.load_record("protected-layouts","protected_ports")
    n += negative(lambda data: catalog.representatives(data, index), builds, [
        (("selection",), "orders"), (("incomplete",), ["STM32H743ZIT6"]),
        (("results", 0, "vectors_rejected"), False), (("results", 0, "binding_rejected"), False),
        (("results", 0, "mpu_words_rejected"), 0), (("results", 0, "model_checks"), 0),
        (("results", 0, "elf"), "0" * 64), (("results", 0, "stack_user_capacity"), [0]),
        (("results", 0, "unit_counts"), 0), (("results", 0, "layout", 5, 6), 999),
        (("results", 0, "members", 0), "STM32F103C8T6"),
        (("results", 0, "members"), builds["results"][0]["members"] * 2),
        (("results",), builds["results"][:-1]),
    ])
    guard = catalog.load_record("g474-guard", "g474_guard")
    n += negative(catalog.physical_plans, guard, [
        (("relabelled_history_rejected",), False), (("physical",), "PASS"),
        (("results", 0, "mcu"), "STM32G474RET6"),
        (("results", 1, "timer", "hardware_status"), "PASS"),
        (("results", 2, "timer"), dict(guard["results"][2]["timer"], reset_port_binding=None)),
        (("results", 3, "hardware"), guard["results"][0]["hardware"]),
        (("results", 4, "timer", "unit_counts"), 31999),
        (("results", 5, "negative_controls"), 0),
    ])
    rc = catalog.physical_plans(guard)
    inspection = json.loads((catalog.LAB / "port-recheck.json").read_bytes())
    name = builds["results"][0]["built"]
    n += negative(lambda data: catalog.reinspection(data, builds, rc), inspection, [
        (("repeated_original",), False), (("original_verifier",), "d" * 64),
        (("omitted_null",), 0), (("results", name, "elf"), "e" * 64),
        (("results", name, "after"), "f" * 64),
        (("quota", "old_guard"), "PASS"), (("quota", "new_guard"), "FAIL"),
        (("quota", "elf"), guard["results"][3]["elf"]),
    ])
    kit = json.loads((catalog.LAB / "portable-modes.json").read_bytes())
    n += negative(lambda data: catalog.portable(data, stock), kit, [
        (("created", "Protected"), 0), (("physical",), "PASS"), (("source",), "external"),
    ])
    print("PASS four filters, grade, suffix, historical boundary and", n, "negative controls")


if __name__ == "__main__":
    main()
