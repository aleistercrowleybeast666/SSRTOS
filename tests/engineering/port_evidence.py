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


def reference_controls(index, table, direct):
    import stm32_reference as reference
    from reference_images import same_payload
    report = json.loads((catalog.LAB / "reference-images.json").read_bytes())
    mapping = reference.plan(index, table)
    assert len(mapping) == 593
    for family, targets in zip(reference.FAMILIES, [(18, 18, 175, 0), (48, 51, 69, 14), (15, 8, 177, 0)], strict=True):
        counts = [sum(x["kind"] == kind and k.startswith(family) for k, x in mapping.items())
                  for kind in reference.KINDS]
        assert counts == list(targets)
    assert all(r["current_board"] == "UNKNOWN" for r in mapping.values())
    assert {m for m in mapping if mapping[m]["kind"] == "common" and m.startswith("STM32G474")} == {
        r["mcu"] for r in table["parts"] if r["mcu"].startswith("STM32G474")
    }
    for name, reason in (("STM32F411CCU6", "irq_count"), ("STM32G431RBT6", "budget_timer"),
                         ("STM32H742BGT6", "ram_bytes"), ("STM32F407IEHx", "reset_port")):
        assert reason in mapping[name]["delta"] and mapping[name]["kind"] != "common"
    assert mapping["STM32G474CBT6"]["absent"] == ["UART4", "UART5"]
    assert mapping["STM32G474QET6"]["extra"] == ["SPI4"]
    assert mapping["STM32H743VIT6"]["absent"] == ["FMC", "SPI5"]
    assert mapping["STM32G431C6T6"]["kind"] == "standard"
    m = "STM32G474CET6"
    anchor = "STM32G474RET6"
    def verify(data):
        return reference.verify_images(data, mapping, direct)
    cases = [
        (("physical",), "PASS"), (("status",), "FAIL"), (("missing",), [m]),
        (("inputs", "silicon"), "0" * 64), (("inputs", "sdk"), "1" * 64),
        (("images", m, "reference"), "STM32F407VET6"), (("images", m, "part"), anchor),
        (("images", m, "checks"), 0), (("images", m, "offset"), 656),
        (("images", m, "different_bytes"), 33),
        (("images", m, "configuration"), report["images"][anchor]["configuration"]),
        *((("images", m, k), report["images"]["STM32H743ZIT6"][k])
          for k in ("hardware", "system", "elf", "binary", "program", "report"))]
    n = negative(verify, report, cases)
    # A new memory map, ABI, compare path or startup constraint must not
    # borrow a good result merely by preserving the part prefix.
    for key in reference.FIELDS:
        revised = dict(index[m], **{key: "different"})
        assert key in reference.differences(revised, index[anchor], {"driver":"g474"}, ("G474",))
        n += 1
    # Synthetic data only. Exercise the two edges of the sole exclusion.
    a = bytes(range(96))
    for i in (32, 63):
        b = bytearray(a)
        b[i] ^= 1
        assert same_payload(a, b, 32) == 1
    n += negative(lambda data: same_payload(bytes(data), a, 32), list(a),
                  [((i,), 250) for i in (0, 31, 64, 95)])
    return n


def family_controls(index, table, built):
    import stm32_family as family
    import stm32_reference as reference
    import stm32_reset_scope as reset
    rows = json.loads(family.RECORD.read_bytes())
    mapped = reference.plan(index, table)
    receipts = json.loads((catalog.LAB/"reference-images.json").read_bytes())
    native = reference.verify_images(receipts, mapped, built)
    other = reset.verify(json.loads(reset.LEDGER.read_bytes()), index, mapped, built)
    def verify(data):
        return family.verify(data, index, built, native, other)
    result = verify(rows)
    assert [sum(k.startswith(f) for k in rows["groups"]) for f in reference.FAMILIES] == [13, 12, 8]
    assert len(result) + len(rows["missing"]) == 579
    assert result["STM32G474RET6"] == "STM32G474RET6" and result["STM32G474MEYx"] != result["STM32G474RET6"]
    base = ("groups", "STM32F407VET6")
    return negative(verify, rows, [
        (("physical",), "PASS"), (("scope",), "all F4"), (("status",), "FAIL"),
        (("inputs", "selected"), "f"*64), (("groups",), {}),
        (base+("checked",), []), (base+("base",), "STM32G474RET6"),
        (base+("offset",), 8), (base+("shape", "native"), False),
        (base+("shape", "compare", 1), 0), (base+("report",), "a"*64),
        (base+("program",), "b"*64), (base+("application",), "d"*64),
        (base+("application_bytes",), 188),
    ])


def reset_controls(index, table, built):
    import stm32_reference as reference
    import stm32_reset_scope as reset
    record = json.loads(reset.LEDGER.read_bytes())
    mapping = reference.plan(index, table)
    def verify(data):
        return reset.verify(data, index, mapping, built)
    parts = verify(record)
    assert len(parts) == 43 and all(mapping[k]["kind"] == "reset" for k in parts)
    assert [sum(k.startswith("STM32"+p) for k in parts) for p in ("F407", "G474", "H743")] == [2, 7, 8]
    g = ("profiles", "STM32G474MEYx")
    n = negative(verify, record, [
        (("physical",), "PASS"), (("native_grants",), True), (("profiles",), {}),
        (("headers", "H743", "vectors"), 164), (("headers", "F407", "reset"), "0"*64),
        (("headers", "G474", "mask_delta", "CCR1", 1), 0xffff),
        (g+("anchor",), "STM32G474RCT6"), (g+("db",), "1"*64),
        (g+("configuration",), parts["STM32H743VIHx"]["configuration"]),
        (g+("hardware",), "3"*64), (g+("shared",), "5"*64),
    ])
    for field, value in (("irq_count", 82), ("native", True), ("secondary_condition", "BOOT"),
                         ("budget_timer", ["TIM2", 28]), ("clock_hz", 8_000_000)):
        key = "STM32F407IEHx"
        copy = {**index, key: {**index[key], field: value}}
        try:
            reset.candidates(copy, mapping)
        except ValueError:
            n += 1
        else:
            raise AssertionError("different reset " + field)
    return n


def driver_controls(index, table):
    import stm32_reference as reference
    import stm32_contracts as contracts
    data = json.loads(contracts.RECEIPT.read_bytes())
    mapping = reference.plan(index, table)
    assert len(data["parts"]) == 81 and len(data["fixtures"]) == 12
    def verify(record):
        return contracts.verify(record, mapping, index)
    case = ("fixtures", "g474rc-dma_recovery", "resolved")
    hw = case+("hardware",)
    timer = ("fixtures", "f407ve-device")
    old = ("fixtures", "h743zi-adc_window", "history")
    peer = ("parts", "STM32G474CET6", "stepped")
    return negative(verify, data, [
        (("physical",), "PASS"), (("status",), "UNKNOWN"), (("compiled",), True),
        (("inputs", "sdk"), "0"*64),
        (hw+("devices", 0, "dma"), "DMA1_Channel2_DMAMUX1_Request27"),
        (hw+("devices", 0, "irq"), 39), (hw+("devices", 0, "pins"), ["PA2"]),
        (hw+("ram_bytes",), 8192), (hw+("package",), "LQFP100"),
        (case+("system", "kernel", "enforce_permissions"), False),
        (case+("system", "build", "lean"), False),
        (timer+("files", "app_2/app.ld"), "0"*64), (old+("rounds",), 0),
        (old+("retest",), data["fixtures"]["h743zi-adc_window"]["history"]["original"]),
        (peer+(0,), data["parts"]["STM32G474RET6"]["stepped"][0]),
        (peer+(1,), data["parts"]["STM32F407VET6"]["stepped"][1]),
        (("parts", "STM32G474CET6"), {}), (("parts",), {}),
    ])


def image_controls(index):
    import stm32_contracts as contracts
    import stm32_device_images as devices
    source = json.loads(contracts.RECEIPT.read_bytes())
    stats = json.loads((catalog.LAB/"reference-device-images.json").read_bytes())
    limits = json.loads(devices.LIMITS.read_bytes())
    def check(result):
        return devices.verify(result, source, index)
    counts = check(stats)
    assert 12 <= sum(counts.values()) <= 324 and max(counts.values()) == 4
    f4 = ("groups", "f407ve-stepped")
    h7 = ("groups", "h743zi-device")
    g4 = ("images", "STM32G474RCT6", "adc_window")
    changes = [
        (("physical",), "PASS"), (("inputs", "sdk"), "0"*64),
        (("status",), "PASS" if stats["status"] != "PASS" else "UNKNOWN"),
        (("missing",), ["STM32H743ZIT6/device"]),
        (("failures",), [{"test":"other", "record":"0"*64}]),
        (f4+("adjusted",), False), (f4+("configuration",), limits["from_config"]),
        (f4+("headroom",), 0), (f4+("unused_in_smallest_app_slot",), 0),
        (h7+("adjusted",), True), (h7+("part",), "STM32H743VIT6"),
        (h7+("checks",), 0), (h7+("flash",), 131073), (h7+("ram",), 0),
        (h7+("program",), "1"*64), (h7+("report",), "2"*64),
        (g4+(0,), stats["images"]["STM32H743ZIT6"]["adc_window"][0]),
        (g4+(1,), stats["images"]["STM32G474RCT6"]["stepped"][1]),
        (g4+(2,), stats["images"]["STM32G474RCT6"]["stepped"][2]),
        (g4+(3,), "0"*64), (("images","STM32G474RCT6"), {}),
    ]
    n = negative(check, stats, changes)
    return n + negative(lambda result: devices.audit_layout(result, source, stats["groups"]["f407ve-stepped"]),
                        limits, [(("original",), "PASS"), (("slot_before",), 4096),
                                 (("slot_after",), 2048), (("load_end",), 116977),
                                 (("overlap",), 0), (("app_bytes",), [4097, 1028])])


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
    for k, count in {"standard_protected": 1704, "standard_only": 716, "unavailable": 22}.items():
        group = run("--capability", k)
        assert group["count"] == count and all(
            r["classification"]["capability"] == k for r in group["matches"])
    for k, count in {"starter": 2420, "linked": 687, "grouped": 81, "board": 3}.items():
        group = run("--evidence", k)
        assert group["count"] == count and all(
            k in r["classification"]["evidence"] for r in group["matches"])
    assert run("--capability", "standard_only", "--evidence", "board")["count"] == 0
    assert run("--filter", "F407", "--capability", "standard_protected", "--evidence", "grouped")["count"] == 6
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
    t = stock["totals"]
    totals = [len(index), t["unavailable"], t["standard_only"],
              t["protected_capable"] + t["protected_board_verified"], t["protected_board_verified"],
              len(previous) + len(actual)]
    assert "| 合计 | " + " | ".join(f"{n:,}" for n in totals) + " |" in report(previous)
    n += negative(report, previous, [
        ((0, "built"), next(iter(actual))),
        ((0, "built"), previous[1]["built"]),
        *(((0, key), previous[1][key]) for key in ("hardware", "system", "elf", "binary")),
    ])
    linked = {**{r["built"]: r for r in previous}, **actual}
    reuse, _, _ = catalog.stm32_reference_view.summary(index, table, linked)
    order = [r["part"] for r in stock["matches"]].index("STM32F407ZGT6")
    n += negative(lambda data: catalog.check_badges(data, linked, reuse), stock, [
        (("matches", order, "classification", "capability"), "standard_only"),
        (("matches", order, "classification", "evidence_reference"), "STM32F407VET6"),
        (("matches", order, "classification", "evidence"), ["starter", "linked", "grouped", "board"]),
        (("evidence_totals", "linked"), 688),
        (("capability_totals", "standard_protected"), 1701),
    ])
    n += family_controls(index, table, {**{r["built"]: r for r in previous}, **actual})
    n += reset_controls(index, table, {**{r["built"]: r for r in previous}, **actual})
    n += driver_controls(index, table)
    n += image_controls(index)
    n += reference_controls(index, table, {**{r["built"]: r for r in previous}, **actual})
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
    print("PASS capabilities, evidence, legacy filters, grade, suffix, board evidence and", n, "negative controls")


if __name__ == "__main__":
    main()
