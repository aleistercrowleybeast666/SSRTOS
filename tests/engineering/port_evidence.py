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
    order_record = json.loads((catalog.LAB / "protected-orders.json").read_bytes())
    eligible = catalog.representatives(builds, index)
    def review_orders(data):
        return catalog.linked_orders(data, builds, index, eligible)
    actual = review_orders(order_record)
    assert sum(p.startswith("STM32G474") for p in actual) == 23
    previous = builds["results"]
    def report(rows):
        return catalog.starter_table(stock, index, rows, actual, order_record)
    # Aggregate counts include each directly linked build once. A layout
    # member cannot fill a missing archive. Do not add historical runs here.
    totals = [len(index), *(stock["totals"][k] for k in catalog.KEYS), len(previous) + len(actual)]
    assert "| 合计 | " + " | ".join(f"{n:,}" for n in totals) + " |" in report(previous)
    n += negative(report, previous, [
        ((0, "built"), next(iter(actual))),
        ((0, "built"), previous[1]["built"]),
        *(((0, key), previous[1][key]) for key in ("hardware", "system", "elf", "binary")),
    ])
    first_build = builds["results"][0]["built"]
    other = order_record["results"][1]
    binding = order_record["results"][0][9]
    n += negative(review_orders, order_record, [
        (("inputs", "runner"), "d"*64), (("inputs", "verifier"), "e"*64),
        (("inputs", "test"), "a"*64), (("inputs", "recheck"), "b"*64),
        (("physical",), "PASS"), (("requested",), 0),
        (("status",), "PASS" if order_record["status"] != "PASS" else "UNKNOWN"),
        (("missing",), [first_build]),
        (("fields", 2), "elf"),
        (("results", 0, 0), first_build), (("results", 0, 0), other[0]),
        (("results", 0, 0), "STM32F103C8T6"),
        (("results", 0, 1), other[1]), (("results", 0, 2), other[2]),
        (("results", 0, 3), other[3]), (("results", 0, 4), other[4]),
        (("results", 0, 5), 0), (("results", 0, 6), 2**32), (("results", 0, 7), 0),
        (("results", 0, 8), False), (("results", 0, 9), None if binding else True),
        (("results", 0, 10), 999), (("results",), order_record["results"][:-1]),
    ])
    import stm32_observations as bench
    plan = bench.read("port-night-preflight")
    repeated = bench.read("port-short-repeat")
    initial = bench.read("port-short-first")
    def review(value):
        return bench.wired(value, plan, "f407ve", 150, 30, "port-short-repeat")
    ref = repeated["results"][0]
    n += negative(review, repeated, [
        (("version",), "0"*64), (("test",), "a"*64),
        (("monitor_at_review",), "b"*64),
        (("results", 1, "site"), ref["site"]),
        (("results", 1, "journal"), ref["journal"]),
        (("results", 0, "model"), "STM32G474RET6"),
        (("results", 0, "elf"), "a"*64),
        (("results", 0, "toolchain"), "c"*64),
        (("results", 0, "sdk"), "c"*64),
        (("results", 0, "period"), 40),
        (("results", 0, "endpoints", "finish_utc"), ref["endpoints"]["start_utc"]),
        (("results", 0, "endpoints", "boots", 0), 1),
        (("results", 0, "endpoints", "unchanged_boot_record"), False),
        (("results", 0, "delta", "missed"), 1),
        (("results", 0, "delta", "budgets"), 0),
        (("results", 0, "groups"), 2),
        (("results", 0, "accepted_frames"), 0),
        (("results", 0, "field_review", "status"), "PASS"),
    ])
    n += negative(lambda x: bench.wired(x, plan, "f407ve", 120, 24, "port-short-first"),
                  initial, [(("results", i, "original", "status"), "PASS") for i in range(3)])
    h7 = bench.read("port-short-h7")
    setup = bench.read("port-h7-setup")
    assert [s["phase"] for s in setup["attempts"]] == ["verify", "program"]
    assert all(s["board"] == "H7" and s["status"] == "UNKNOWN" and catalog.digest(s["journal"])
               and s["utc"] < setup["next_program"] for s in setup["attempts"])
    assert setup["next_elf"] == h7["results"][0]["elf"]
    assert setup["next_program"] < h7["results"][0]["endpoints"]["start_utc"]
    n += negative(lambda x: bench.wired(x, plan, "h743zi", 120, 24, "port-short-h7"), h7, [
        (("results", 0, "site"), "F4-A"),
        (("results", 0, "elf"), ref["elf"]),
        (("results", 0, "delta", "restarts"), 0),
        (("results", 0, "endpoints", "boots", 1), 3),
        (("results", 0, "gaps"), [2]),
    ])
    app = bench.read("g474-application")
    record = bench.read("g474-application-short")
    n += negative(lambda x: bench.radio(x, app, "short", "radio"), record, [
        (("application", "updater"), "uncertain"),
        (("application", "source_binary"), "e"*64),
        (("observation", "status"), "UNKNOWN"),
        (("observation", "first"), 1),
        (("observation", "from_validated_rounds", "restarts"), 0),
        (("samples", 0, "samples", 0, "same_session"), False),
        (("samples", 1, "samples", 1, "tag"), 0xDB000024),
    ])
    n += negative(lambda x: bench.radio(record, x, "short", "radio"), app, [
        (("mcu",), "STM32G474RCT6"), (("physical",), "PASS"),
        (("application_start",), 0x08000000), (("guard",), "2"*64),
    ])
    print("PASS four filters, grade, suffix, board evidence and", n, "negative controls")


if __name__ == "__main__":
    main()
