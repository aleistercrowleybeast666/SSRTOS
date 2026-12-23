"""Bind this host supplement to the SDK and summarize only emitted observations."""
from pathlib import Path
from zipfile import ZipFile
import copy
import hashlib
import io
import json

import oracle

BASE = "bad8383e13a02f99119fa3c6dbece77a8adab20a"
SDK_HASH = "e129e59e526048d7c6e9fc6113b405e6e5dcbdc77c97f9f3f04d820d1ac0d7e5"
PREFIX = "SSRTOS-v0.1.0-alpha.1-sdk/"
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
HELPERS = [
    "tests/acceptance/coverage_kernel.py", "tests/acceptance/calendar_model.py",
    "tests/acceptance/meter_model.py", "tests/alpha/results/coverage.json",
    "tests/acceptance/coverage_c.py", "tests/alpha/media_adapter.c", "sdk/c/src/ss_media.c",
]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def files(paths):
    return {path.relative_to(ROOT).as_posix(): sha(path.read_bytes()) for path in sorted(paths)}


def binding(inputs):
    extra = files([ROOT / p for p in HELPERS])
    suite = files([*HERE.glob("*.rs"), *HERE.glob("*.py")])
    return dict(commit=BASE, sdk_sha256=SDK_HASH, rust_inputs=inputs, helpers=extra, suite=suite)


def bind_zip(path, identity):
    data = path.read_bytes()
    require(sha(data) == SDK_HASH, "wrong SDK archive")
    with ZipFile(io.BytesIO(data)) as archive:
        manifest = json.loads(archive.read(PREFIX + "_release/manifest.json"))
        require(manifest["git"] == BASE and manifest["role"] == "sdk", "wrong SDK source")
        for name, digest in {**identity["rust_inputs"], **identity["helpers"]}.items():
            raw = archive.read(PREFIX + name)
            require(digest == sha(raw) and manifest["files"][name] ==
                    {"bytes": len(raw), "sha256": digest}, f"SDK input mismatch {name}")


def c_record():
    # Read earlier C evidence as-is, never mix its denominators into the Rust run.
    report = json.loads((ROOT / "tests/alpha/results/coverage.json").read_bytes())
    require(report["schema"] == "ssrtos-llvm-host-v2", "C evidence schema changed")
    result = {}
    for key, item in sorted(report["runs"].items()):
        if not key.startswith("media_"):
            continue
        for name in (item["harness"], item["source"]):
            require(sha((ROOT / name).read_bytes()) == report["inputs"][name], "stale C evidence")
        result[key] = {name: item[name] for name in ("counts", "folded", "missed_pairs", "missed_branches")}
    require(set(result) == {"media_" + c + "_" + a for c in ("SDIO", "SDMMC1", "QUADSPI")
                            for a in ("0", "1")}, "missing C reference")
    return result


def totals(ranges):
    stats = {}
    for name, values in ranges.items():
        seen = set()
        missing = []
        emitted = 0
        raw = 0
        for start, column, end, last, copies, positive, negative in values:
            key = (start, column, end, last)
            require(key not in seen and copies > 0 and 0 <= positive <= copies and
                    0 <= negative <= copies, "invalid coverage counts")
            seen.add(key)
            emitted += copies * 2
            raw += positive + negative
            for direction, covered in (("T", positive), ("F", negative)):
                if not covered:
                    missing.append([start, column, direction])
        count = len(values) * 2
        stats[name] = dict(source_directions=[count - len(missing), count], missing=missing,
                           raw_entry_directions=[raw, emitted])
    return stats


def identical(actual, reference):
    # Compare serialized JSON as well as keys, so true is not interchangeable with 1.
    def canonical(v):
        return json.dumps(v, sort_keys=True, allow_nan=False, separators=(",", ":"))
    different = sorted(k for k in set(actual) | set(reference) if
                       k not in reference or k not in actual or canonical(actual[k]) != canonical(reference[k]))
    require(not different, "record mismatch in " + ", ".join(different))


def negative(trace, ro, report):
    def reject(fn, *args):
        try:
            fn(*args)
        except ValueError:
            return
        raise ValueError("invalid result accepted")
    start = trace.index("cuts F407 Read Cancel ")
    first = trace.index("R", start + len("cuts F407 Read Cancel "))
    second = trace.index("I", trace.index("cuts F407 Read Stuck "))
    changed = [
        trace[:first] + "I" + trace[first+1:],
        trace[:second] + "R" + trace[second+1:],
        trace.replace("-R-R-", "RR-R-", 1),
        trace[:-1], trace + trace[:start], trace[start:],
        trace.replace("45 23 45", "45 24 45", 1),
        trace.replace("last H743 4294967295", "last H743 4294967294", 1),
        trace.replace("early_end Fault", "early_end Io", 1),
    ]
    for wrong in changed:
        reject(oracle.verify, wrong, ro)
    reject(oracle.verify, trace, ro.replace("Denied", "Unsupported", 1))
    reject(oracle.verify, trace, "")
    keys = [
        ("identity", "commit"), ("identity", "sdk_sha256"),
        ("identity", "rust_inputs", "driver/src/media.rs"),
        ("calculated", "isolated"), ("calculated", "polls"),
        ("reference_c", "media_SDIO_0", "missed_pairs"),
    ]
    if "coverage" in report:
        keys += [("coverage", "ranges", "platform/stm32/src/nor.rs"),
                 ("coverage", "probe"), ("coverage", "tools")]
    for path in keys:
        wrong = copy.deepcopy(report)
        entry = wrong
        for name in path[:-1]:
            entry = entry[name]
        del entry[path[-1]]
        reject(identical, report, wrong)
    return len(changed) + 2 + len(keys)
