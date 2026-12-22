"""Independent host oracle for a finite transaction on each endpoint."""
import argparse
from pathlib import Path
import subprocess
import tempfile

import links
import alpha_support as c
from alpha_support import require

SAVED = c.RECORDS / "link-host.json"
SIM_SPI = 0xef4017
SIM_I2C = 0x19ef


def fnv(words):
    value = 2166136261
    for word in words:
        value = ((value ^ word) * 16777619) & 0xffffffff
    return value


def verify(key, report, expected=None):
    require(len(report) == 11 and all(type(v) is int and 0 <= v <= 0xffffffff for v in report), "bad fields")
    magic, role, failure, n, size, digest, first, last, start, end, commit = report
    require((magic, role, failure, commit) == (0x414c4e4b, links.PLAN[key][0], 0, 0x43544d54),
            "uncommitted, wrong role or device failure")
    limit = {1: 18000, 2: 260000, 3: 250100, 4: 5000, 5: 2000, 6: 2000, 7: 25000}[role]
    require(0 < ((end-start) & 0xffffffff) <= limit, "wrong elapsed ticks")
    if role <= 2:
        values = [((i * 2654435769) & 0xffffffff) ^ 0x1b74c52e for i in range(1, 129)]
        unit = 4
    elif role <= 4:
        values = [(83 + i * 71 + (i // 256) * 13) % 256 for i in range(8192)]
        unit = 1
    else:
        if role == 5:
            require(0 < first < 0xffffff, "invalid JEDEC ID")
        if role == 6:
            require(0 <= first <= 65535, "invalid register value")
        if expected is not None:
            require(first == expected, "not the expected reference")
        values = [first] * (8 if role == 7 else 32)
        unit = {5: 4, 6: 2, 7: 512}[role]
    require((n, size, digest, first, last) ==
            (len(values), unit*len(values), fnv(values), values[0], values[-1]), "wrong peer content")
    return "PASS" if role <= 4 or expected is not None else "UNKNOWN"


def pair(group, results):
    keys = links.PAIRS[group]
    require(set(keys) == set(results) and results[keys[0]][3:8] == results[keys[1]][3:8], "different endpoints")
    require(all(verify(k, results[k]) == "PASS" for k in keys), "incomplete pair")


def reject(test, *args):
    try:
        test(*args)
    except ValueError:
        return 1
    raise AssertionError("invalid evidence accepted")


def simulate(tmp, opt):
    ok = {}
    negatives = 0
    failures = {1: (13, 15), 2: (13, 15), 3: (24, 25), 4: (27, 29),
                5: (34, 32), 6: (34, 32), 7: (43, 42)}
    for key, (role, _, ctrl, *_) in links.PLAN.items():
        d = tmp / key
        links.make(d, key)
        links.write(d / "ss_config.h", f"#define SS_DEVICE_{ctrl} 9u\n")
        exe = d / "run.exe"
        subprocess.run(["gcc", "-std=c11", opt, "-Wall", "-Wextra", "-Werror", "-Wconversion", "-Wpedantic",
                        "-I", d, "-I", c.ROOT / "sdk/c/include", c.HERE / "links/mock.c", "-o", exe],
                       check=True, timeout=30)
        normal, corrupt, missing = [list(map(int, subprocess.check_output(
            [exe, str(i)], timeout=5).split())) for i in range(3)]
        require((corrupt[2], missing[2]) == failures[role], "wrong fault cause")
        expected = {5: SIM_SPI, 6: SIM_I2C, 7: fnv([*range(256), *range(256)])}.get(role)
        require(verify(key, normal, expected) == "PASS", "wrong endpoint")
        if expected is not None:
            require(verify(key, normal) == "UNKNOWN", "missing independent peer reference")
            negatives += reject(verify, key, normal, expected ^ 1)
        ok[key] = normal
        negatives += reject(verify, key, corrupt, expected) + reject(verify, key, missing, expected)
        for i in (0, 1, 2, 3, 4, 5, 6, 7, 10):
            sample = normal[:]
            sample[i] ^= 1
            negatives += reject(verify, key, sample, expected)
        negatives += reject(verify, key, [*normal[:9], normal[8], normal[-1]], expected)
    for which, keys in links.PAIRS.items():
        pair(which, {k: ok[k] for k in keys})
        negatives += reject(pair, which, {keys[0]: ok[keys[0]]})
    return dict(controls=negatives, reports=ok)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    links.check(c.read(links.SAVED))
    runs = []
    for opt in ("-O0", "-O2"):
        with tempfile.TemporaryDirectory() as scratch:
            runs.append(simulate(Path(scratch), opt))
    require(runs[0] == runs[1], "different host optimizations")
    data = dict(scope="host substitutes only", endpoints=c.digest(links.SAVED), runs=["O0", "O2"],
                sources={p.name: c.digest(p) for p in (Path(__file__), c.HERE / "links/mock.c", links.SOURCE)},
                **runs[0])
    if args.save:
        c.write_new(SAVED, data)
    else:
        require(data == c.read(SAVED), "changed host results")
    print("PASS simulated 7 endpoints, controls per profile", data["controls"], "NO hardware")


if __name__ == "__main__":
    main()
