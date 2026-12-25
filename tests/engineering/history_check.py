"""Audit the bounded pre-Studio archive. Preserve original failures even after successful reruns."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PIN = HERE / "history.json"
FOLDERS = ["acceptance/checkpoints", "acceptance/validation", "alpha/results", "hardware/results",
           "performance/results", "assurance/results"]
# Keys that can describe a missing external fixture, a host-only build or an unclosed formal claim.
# None is considered a successful measurement.
NON_TARGET = {"hardware", "hardware_status", "hardware_bound", "machine_proof", "board_status",
              "hardware_time_status", "implementation_status", "hardware_bounds_status",
              "schedulability_status", "complete_review", "machine_code_proof", "physical",
              "project", "platform"}
OUTCOMES = {"FAIL", "UNKNOWN", "INCOMPLETE", "ERROR", "TIMEOUT", "INCONCLUSIVE", "MISMATCH",
            "ABORTED", "BLOCKED", "UNEXPECTED"}
# Map to cases in FIELD_REVIEW.md. This does not confer PASS on earlier records.
GROUPS = {
    "fixture": "B5 B5diag C0 C1 D9a D9b D11tr continuity mixed-m4 mixed-pilot mixed-pll control",
    "dma": "D2a D2b h743-dma",
    "debug": "D15 D17 D19b adc-incidents adc-readback adc-path adc-idle adc-witness adc-open "
             "board-incidents guard-incidents device-observations retest retest31 rerun-a",
    "clock": "clock-incidents",
    "history": "C2 soak-history soak-night soak-gaps after-nor can-acquisition",
    "controller": "controller-before controller-recovery",
    "storage": "nor-incidents sector7 four-fixtures field30 withdraw-incomplete relay-failed "
               "relay-interrupted relay-display relay-live storage-boards",
    "tools": "editor-current editor engineering-host host simulation-incidents style-current development",
    "limits": "field-history impact current timing",
}


def files():
    for folder in FOLDERS:
        base = ROOT / "tests" / folder
        for file in sorted(base.rglob("*.json")):
            yield file


def markers(value, field=""):
    if isinstance(value, dict):
        for key, item in value.items():
            yield from markers(item, key)
    elif isinstance(value, list):
        for item in value:
            yield from markers(item, field)
    elif isinstance(value, str):
        key = value.upper()
        if key in OUTCOMES:
            yield "declared-limit" if field in NON_TARGET and key == "UNKNOWN" else key
        elif field in {"error", "repeat_error"} and not re.fullmatch(r"(?:0x)?0+", value):
            yield "error-field"


def describe(paths):
    groups = {key: group for group, names in GROUPS.items() for key in names.split()}
    result = {}
    for path in paths:
        name = path.relative_to(ROOT).as_posix()
        raw = path.read_bytes()
        counters = Counter(markers(json.loads(raw)))
        row = {"sha256": sha256(raw).hexdigest()}
        if path.stem in groups:
            row["review"] = groups[path.stem]
        if counters:
            row["markers"] = dict(counters)
            if counters.keys() - {"declared-limit"} and "review" not in row:
                raise ValueError(f"unreviewed historical result {name}: {counters}")
        result[name] = row
    return result


def audit():
    raw = PIN.read_bytes()
    if sha256(raw).hexdigest() != "98183e4f7b0afc47d60fbfc8e8c4c9ee1f66e1e7c14586ae9244eef1c479dbeb":
        raise ValueError("unreviewed history index")
    data = json.loads(raw)
    # Filenames are fixed to the specified campaign. Later projects need their own comparison.
    sources = [ROOT / k for k in data]
    if any(not p.resolve().is_relative_to(ROOT / "tests") for p in sources):
        raise ValueError("invalid archive name")
    if describe(sources) != data:
        raise ValueError("historical input or classification changed")
    print("PASS",len(sources),"archived JSON files,",sum("review" in r for r in data.values()),
          "files mapped to case notes, no historical grades modified")


if __name__ == "__main__":
    audit()
