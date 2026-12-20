"""Exercise board-specific reuse, incomplete evidence, and negative outcomes offline."""
from copy import deepcopy
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/acceptance"))
import baseline


def main():
    records = baseline.reference()
    board = "f407ve-lifecycle"
    key = ("D14", board)
    sample = records[key]
    row = {k: sample["program"][k] for k in ("mode", "elf", "config")}
    row.update(source=sample["source"], image=sample["image"])
    data = {"runs": {board: deepcopy(row)}}
    assert baseline.classify(data, {key: sample})[board] == ("same_inputs", "D14")
    assert baseline.classify(data, {})[board] == ("UNKNOWN", None)
    assert baseline.classify(data, {("D14", "g474rc-lifecycle"): sample})[board] == ("UNKNOWN", None)
    for field in ("kernel", "commands", "inputs"):
        v = deepcopy(data)
        v["runs"][board]["source"][field] = "0" * 64
        assert baseline.classify(v, {key: sample})[board] == ("same_artifact", "D14")
    for path in ("elf", "config", "mode", "image.flash", "image.ram",
                 "image.timer", "image.cache", "source.toolchain"):
        v = deepcopy(data)
        obj, *fields = path.split(".")
        container = v["runs"][board]
        if fields:
            container = container[obj]
            obj = fields[0]
        container[obj] = None
        assert baseline.classify(v, {key: sample})[board] == ("UNKNOWN", None)
    bad = deepcopy(sample)
    bad["observation"]["result"] = "FAIL"
    candidates = {key: sample, ("counterexample", board): bad}
    assert baseline.classify(data, candidates)[board] == ("FAIL", "counterexample")
    bad["program"]["elf"] = "0" * 64
    assert baseline.classify(data, candidates)[board] == ("same_inputs", "D14")
    print("PASS", len(baseline.keys(records)), "profiles, 16 identity, scope and failure controls")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("assertions required")
    main()
