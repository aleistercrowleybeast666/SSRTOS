"""Source metrics for the firmware baseline. Independent of the immutable A26 reports."""
import argparse
from collections import Counter
import csv
from hashlib import sha256
from importlib.metadata import version
import io
import json
from pathlib import Path
import sys

import baseline
from baseline import ROOT, replay, require

sys.path.insert(0, str(ROOT / "tests/assurance"))
import review

BASE = baseline.DEFAULT.parent
SCOPE = ("core/", "kernel/", "comm/", "app/", "dynamic/", "driver/", "service/", "arch/arm/",
         "platform/stm32/", "sdk/", "tools/cli/", "tools/config/", "tools/verify/")
SUMMARY = "source_review.json"
LIMIT = 15


def sha(blob):
    return sha256(blob).hexdigest()


def relevant(name):
    return (name.startswith(SCOPE) and name.endswith((".rs", ".c", ".s", ".S"))
            and "/tests/" not in name and not name.endswith(("/tests.rs", "_tests.rs", "/model.rs")))


def table(header, rows):
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(sorted(rows))
    return output.getvalue().encode()


def examine(paths):
    functions, sites = [], []
    totals = Counter()
    for path in paths:
        layer = next(k.rstrip("/") for k in SCOPE if path.startswith(k))
        totals[layer] += 1
        if path.endswith((".s", ".S")):
            sites.append((layer, path, 1, "assembly-file"))
            continue
        for node in review.nodes(review.parse(path)):
            line = node.start_point.row + 1
            if node.type in review.FUNCTIONS:
                score = review.complexity(node)
                functions.append((layer, path, line, review.function_name(node), score, int(score > LIMIT)))
            if path.endswith(".rs") and (kind := review.rust_review(node)):
                sites.append((layer, path, line, kind))
    return functions, sites, totals


def scan():
    review.self_test()
    source = replay.read(baseline.DEFAULT)["sdk"]
    paths = sorted(name for name in source if relevant(name))
    records = {k: source[k] for k in paths}
    for k in ("tests/acceptance/source_inventory.py", "tests/assurance/review.py", "tests/assurance/common.py"):
        records[k] = sha((ROOT / k).read_bytes())
    baseline.file_map(ROOT, records, "source inventory")
    functions, sites, totals = examine(paths)
    layers = {}
    for name, count in sorted(totals.items()):
        scores = [row for row in functions if row[0] == name]
        top = sorted(scores, key=lambda row: (-row[4], *row[:4]))[0]
        tags = Counter(row[3] for row in sites if row[0] == name)
        layers[name] = dict(files=count, functions=len(scores), sites=sum(tags.values()), tags=tags,
                            above=sum(r[5] for r in scores), maximum=top[4], example=list(top[1:4]))
    files = {"functions.csv": table(("layer", "source", "line", "function", "estimate", "above15"), functions),
             "unsafe_asm.csv": table(("layer", "source", "line", "kind"), sites)}
    summary = dict(schema="ssrtos-source-review-v1", sources=records, layers=layers, threshold=LIMIT,
                   tools={n: version(n) for n in ("tree-sitter", "tree-sitter-c", "tree-sitter-rust")},
                   reports={k: sha(v) for k, v in files.items()}, hardware="N/A", complete_review="UNKNOWN")
    files[SUMMARY] = (json.dumps(summary, indent=2, sort_keys=True) + "\n").encode()
    return files, summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", type=Path, help="write new files in this directory, default checks saved tables")
    opts = parser.parse_args()
    files, summary = scan()
    if opts.write:
        opts.write.mkdir(exist_ok=True, parents=True)
        require(all(not (opts.write / k).exists() for k in files), "use a fresh output directory")
    for name, blob in files.items():
        if opts.write:
            with (opts.write / name).open("xb") as file:
                file.write(blob)
        else:
            require((BASE / name).read_bytes() == blob, "different source inventory " + name)
    for name, record in summary["layers"].items():
        print(name, record["functions"], "functions,", record["above"], "over 15,", record["sites"],
              "manual review sites, peak", record["maximum"], record["example"][-1])


if __name__ == "__main__":
    main()
