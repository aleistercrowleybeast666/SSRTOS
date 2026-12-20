"""Recompute real interval traces, including counter wrap and negative tests."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import tomllib
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/hardware"))
import guard
import prepare
import quota
import rollover


def verify(record, config):
    program = record["program"]
    observation = record["observation"]
    if (not program["verified"] or program["write_protection"] or program["rdp"] != "aa"
            or any(program[k] != observation[k] for k in
                   ("model", "cpuid", "idcode", "board", "flash_kib_observed", "elf"))):
        raise ValueError("wrong board or executable")
    guard.replay(program, observation, config)
    wrap = record["wrap"]
    if wrap["elf"] != program["elf"] or wrap["model"] != program["model"] or wrap["halted_for_wrap"]:
        raise ValueError("inconsistent wrap witness")
    rollover.replay(wrap)


def negatives(record, config):
    count = 0
    for path, mask in [
        (("trace", "header", 4), 1), (("trace", "header", 5), 1), (("trace", "header", 22), 1),
        (("trace", "rows", 0, 0), 60), (("trace", "rows", 2, 1), 256),
        (("trace", "rows", 1, 1), 1 << 24), (("trace", "rows", 7, 2), 1 << 31),
        (("trace", "rows", 3, 3), 1), (("trace", "rows", 4, 4), 1),
        (("trace", "rows", 10, 5), 1), (("trace", "rows", 5, 6), 1),
        (("trace", "rows", 20, 7), 1), (("trace", "summary", "observed_peak_excess"), 1),
        (("trace", "summary", "compare_expirations"), 1), (("delta", "rounds"), 1),
        (("events", 1, "kind"), 1), (("snapshots", 0, "events", 1, "generation"), 1),
    ]:
        changed = deepcopy(record)
        node = obs = changed["observation"]
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] ^= mask
        trace = obs["trace"]
        # Re-seal every mutation. Structural and arithmetic checks must reject.
        trace["sha256"] = hashlib.sha256(quota.trace_bytes(trace["header"], trace["rows"])).hexdigest()
        try:
            verify(changed, config)
        except ValueError:
            count += 1
        else:
            raise AssertionError(f"accepted mutation {path}")
    changed = deepcopy(record)
    changed["wrap"]["before"]["count"] = changed["wrap"]["after"]["count"]
    try:
        verify(changed, config)
    except ValueError:
        count += 1
    else:
        raise AssertionError("accepted wrap without a counter decrease")
    return count


def exercise(document, temp):
    runs = document["runs"]
    assert set(runs) == {b + "-quota" for b in ("f407ve", "g474rc", "h743zi")}
    for name, data in sorted(runs.items()):
        board = name.split("-")[0]
        project = prepare.prepare(board, "quota", temp)
        config = tomllib.loads((project / "system.toml").read_text(encoding="utf-8"))
        verify(data, config)
        n = negatives(data, config)
        print(f"PASS {board} 512 debits, measured masks, counter wrap and {n} negative controls")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("assertions required")
    doc = ROOT / "tests/acceptance/checkpoints/B3.json"
    with TemporaryDirectory(prefix="quota-check-") as base:
        exercise(json.loads(doc.read_bytes()), Path(base))
