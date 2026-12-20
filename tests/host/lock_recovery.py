"""Offline contract tests for the pin-free recovery recorder. Never access a probe."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import tomllib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hardware"))
import lock_recovery as bench
import stepped
import swd

SITE = dict(pc=0x0801e556, inject_start=0x0801e510, inject_bytes=96, text_bytes=1800,
            opcode_le="00de", worker_sha256="4" * 64)
LOADS = [["0x8000000", 76500], ["0x8012ad8", 1500], ["0x801a000", 1500],
         ["0x801c000", 340], ["0x801e000", 1804]]


def refuse(call, *args):
    try:
        call(*args)
    except ValueError:
        return
    raise AssertionError("accepted malformed lock recovery evidence")


def plan(board, path):
    hw = stepped.layout(board)
    lines = [f"{k} = {json.dumps(v)}" for k, v in hw.items()]
    (path / "hardware.toml").write_text("\n".join(lines) + "\n", encoding="ascii")
    bench.materialize(board, path)
    system = tomllib.loads((path / "system.toml").read_text(encoding="ascii"))
    bench.validate_plan(hw, system)
    assert system["name"] == bench.CASE and system["mode"] == "Protected"
    assert system["self_test"]["expected_faults"] == 1
    assert [t["priority"] for t in system["apps"][0]["threads"]] == [2, 5, 8]
    assert [w["length_ticks"] for w in system["windows"]] == [40, 8, 16]
    assert sum(a["ram_bytes"] for a in system["apps"]) == 3 * 16384
    assert all(a["flash_bytes"] == 8192 for a in system["apps"])
    for name in ["worker.c", "beacon.c", "supervisor.c", "stand_plan.h", "system.toml"]:
        assert (path / name).read_bytes() == (bench.SOURCE / name).read_bytes()
    for key, value in (("pins", {"PA4": "GPIO"}), ("devices", [{"name": "USART1"}]),
                       ("flash_bytes", 262144), ("ram_bytes", hw["ram_bytes"] + 4),
                       ("cpu_hz", 8_000_000), ("dcache", True)):
        refuse(bench.validate_plan, dict(hw, **{key: value}), system)
    bad = copy.deepcopy(system)
    bad["apps"][0]["threads"][1]["priority"] = 10
    refuse(bench.validate_plan, hw, bad)
    bad = copy.deepcopy(system)
    bad["connections"][0]["overflow"] = "drop_oldest"
    refuse(bench.validate_plan, hw, bad)


def publication(model, n):
    sp = bench.top(model) - 2 * 4096 - 96
    return [bench.MAGIC, 1, 0, n, (n-1)*64 + 50, 1, 12, n,
            6, 0, 2, 1, 69, SITE["pc"], sp, 0x10000, 0, 0xfffffffd,
            n, n, 2, 2, n-3, n-2, 1, 7, 2*(n-2), 4*(n-2), 2*(n-1), n-2, n]


def offline(board):
    model, _, hz, _, _ = stepped.BOARDS[board]
    first, second = publication(model, 5), publication(model, 21)
    torn = first.copy()
    torn[7] = 0
    pair = bench.snapshots([[torn, first, first], [second, second]], model, SITE)
    record = dict(test=bench.CASE, result="PASS", matched_elf=True, frequency_measured=False,
                  vtor="0x8000000", cfsr=0, systick_load=hz//500-1, snapshots=pair,
                  events=[pair[1]["fault"]], delta=bench.progress(pair, model, SITE),
                  status_address=hex(bench.top(model) - 49152), fault_site=SITE)
    bench.replay(record, model, LOADS)
    assert record["delta"]["received"] == 32 and record["delta"]["rejected"] == 64
    for i in range(bench.WORDS):
        bad = first.copy()
        bad[i] ^= 0x80000000
        refuse(bench.snapshots, [[bad], [second]], model, SITE)
    for index, value in [(2, 43), (8, 4), (10, 0), (12, 104), (13, SITE["pc"] + 2),
                         (14, first[14] + 4096), (14, first[14] + 4), (15, 0x10001),
                         (17, 0xfffffff9), (25, 6), (25, 16)]:
        bad = first.copy()
        bad[index] = value
        refuse(bench.snapshots, [[bad], [second]], model, SITE)
    refuse(bench.snapshots, [[second, first]], model, SITE)
    refuse(bench.snapshots, [[torn]], model, SITE)
    refuse(bench.progress, [pair[0], pair[0]], model, SITE)
    refuse(bench.progress, [pair[0], dict(pair[1], wait_ticks=9)], model, SITE)
    refuse(bench.progress, [pair[0], dict(pair[1], fault=dict(pair[1]["fault"], tick=76))], model, SITE)
    for key, value in (("opcode_le", "00bf"), ("pc", SITE["pc"] + 1),
                       ("inject_start", SITE["pc"] + 2), ("text_bytes", 9000),
                       ("worker_sha256", "x" * 64)):
        refuse(bench.replay, dict(record, fault_site=dict(SITE, **{key: value})), model, LOADS)
    for key, value in (("events", []), ("delta", {}), ("cfsr", 1), ("systick_load", 99),
                       ("matched_elf", False), ("status_address", "0x20000000")):
        refuse(bench.replay, dict(record, **{key: value}), model, LOADS)
    refuse(bench.replay, record, model, LOADS[:-1])
    refuse(bench.replay, record, model, LOADS[:-1] + [["0x801e000", 40]])
    print("PASS", board, "synthetic publication, plan, progress and refusal controls")


def linked(path):
    """Validate the actual symbols without simulating or probing the board."""
    out = path / ".ss/build"
    hw = tomllib.loads((path / "hardware.toml").read_text(encoding="ascii"))
    bench.validate_plan(hw, tomllib.loads((path / "system.toml").read_text(encoding="ascii")))
    image = json.loads((out / "image.json").read_bytes())
    elf = (out / "firmware.elf").read_bytes()
    assert hashlib.sha256(elf).hexdigest() == image["elf_sha256"]
    ranges = swd.flash_ranges(elf, hw["mcu"], hw["flash_bytes"])
    site = bench.identify_site(out, image, ranges)
    with tempfile.TemporaryDirectory(prefix="ss_lock_") as tmp:
        address = swd.application_symbol(out, Path(tmp), image, "supervisor",
                                         "s_bench_report", bench.WORDS * 4)
    assert address == bench.top(hw["mcu"]) - 49152
    start, body = ranges[-1]
    offset = site["pc"] - start
    altered = body[:offset] + b"\x00\xbf" + body[offset + 2:]
    wrong = ranges[:-1] + [(start, altered)]
    refuse(bench.identify_site, out, image, wrong)
    image["applications"][0]["bin_sha256"] = hashlib.sha256(altered).hexdigest()
    refuse(bench.identify_site, out, image, wrong)
    print("PASS", hw["mcu"], "linked UDF", hex(site["pc"]), "status", hex(address),
          "and NOP substitution, no physical observation")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("assertions required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--linked", type=Path, help="existing generated physical project (.ss/build)")
    args = parser.parse_args()
    for board_key in stepped.BOARDS:
        with tempfile.TemporaryDirectory(prefix="ss_lock_") as folder:
            plan(board_key, Path(folder))
        offline(board_key)
    if args.linked:
        linked(args.linked)
