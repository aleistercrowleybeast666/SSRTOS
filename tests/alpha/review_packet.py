"""Emit a reproducible set of blank review forms. Never sign off code or auto-close issues."""
import argparse
import csv
import hashlib
import io
from pathlib import Path
import tempfile

import alpha_support as c
from alpha_support import require
import origins
import screen
import source_inventory as inventory


def sheet(fields, rows, extra=True):
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    blank = ["reviewer", "date_utc", "disposition", "finding", "recheck_evidence"] if extra else []
    writer.writerow(fields + blank)
    for row in rows:
        writer.writerow(list(row) + [""] * len(blank))
    return buf.getvalue().encode("utf8")


def packet():
    evidence = c.read(screen.SAVED)
    rows = screen.review(evidence)
    origins.current()
    forms, review = inventory.scan()
    profiles = evidence["rows"]
    require(forms[inventory.SUMMARY] == (c.RECORDS / "review.json").read_bytes(), "source drift")
    sites = list(csv.reader(io.StringIO(forms["unsafe_asm.csv"].decode("utf8"))))
    functions = list(csv.reader(io.StringIO(forms["functions.csv"].decode("utf8"))))
    require("above15" in functions[0] and len(sites) == 267, "revisit site review scope")
    high = [x for x in functions[1:] if x[functions[0].index("above15")] == "1"]
    forms["review-sites.csv"] = sheet(sites[0], sites[1:])
    forms["review-functions.csv"] = sheet(functions[0], high)
    by_name = {screen.name(row): row for row in rows}
    hits = []
    for k, v in sorted(profiles.items()):
        for fn, n in sorted(v["scores"].items()):
            src = by_name[fn]
            hits.append([k, src["source"], src["line"], fn, src["estimate"], n,
                         " ".join(f"0x{a:x}+{s}" for a, s in v["symbols"].get(fn, []))])
    forms["projections.csv"] = sheet(["image", "source", "line", "name", "union", "estimate", "symbols"], hits, False)
    controls = [
        ("B13h", "arch/arm/driver/media.rs", "Stack range, ownership, 32/512-byte PIO copy, SVC 155"),
        ("B13h", "driver/src/media.rs", "Cancellation, timeout, isolated state and no unverified re-grant"),
        ("B13h", "platform/stm32/src/sd.rs", "Timeout, data path, write completion, host IRQ and hardware scope"),
        ("B13h", "platform/stm32/src/nor.rs", "Device geometry, write and erase command state after reset"),
        ("B13h", "tools/config/src/storage.rs", "Exclusivity, static allocation, authority and binding"),
        ("B13h", "sdk/c/src/ss_media.c", "Eight independent SVCs at most per SD poll, cancellation before programming"),
        ("B13h", "tests/alpha/field30.py", "Card readback, early abort versus in-flight fault and other owner progress"),
        ("B13h", "tests/alpha/withdraw.py", "Check CMD17 marker lifetime, active reception and read restart limits"),
        ("A22c", "tests/alpha/relay.py", "Separate OLED writes and initialization failure from generic combined reads"),
        ("A28", "tests/alpha/mailboxes.py", "Compare mailbox acceptance, arbitration and the two peer RX bitmaps"),
        ("A30", "tests/alpha/endpoint_scope.py", "Check external card reference, read-only scope and Protected dependencies"),
        ("A28", "platform/stm32/src/f407.rs", "Reviewed APB1 rates, CAN layout change, register values and external limits"),
        ("C06", "tests/alpha/soak_results.py", "Check progress, reset history and observation gaps for each independent interval"),
        ("C09", "tests/alpha/adc_contrast.py", "Check live RAM and Flash counts against the fixed frame and stopped copies"),
        ("C09", "tests/alpha/lab_vcp.py", "Independent UART snapshot and rejected online references"),
        ("C03", "tests/alpha/timing.py", "Event boundaries and omitted interference"),
        ("C12", "tests/alpha/supply.py", "Conditional assumptions, blocking, phase and integration obligations"),
        ("D08", "tests/alpha/origins.py", "Tool provenance, library scope and residual uncertainty"),
        ("D08", "tests/alpha/objects.py", "Layout, call gates, selected instructions and uncovered paths"),
        ("D08", "tests/alpha/delta31.py", "Classify all changed payloads and review actual rechecks separately"),
        ("D08", "tests/acceptance/coverage_c.py", "Masks, pairs, folded and unexecuted code"),
    ]
    require({k for k, _, _ in controls} == set("A22c A28 A30 B13h C03 C06 C09 C12 D08".split())
            and len(set(controls)) == len(controls), "missing or duplicated field review questions")
    forms["review-claims.csv"] = sheet(["claim", "source", "review_focus"], controls)
    roots = set(review["sources"]) | set(c.lineage.current()) | {p for _, p, _ in controls}
    roots.update(p.relative_to(c.ROOT).as_posix() for p in c.RECORDS.glob("*.json"))
    roots.update(["tests/alpha/relay/bridge.c", "tests/alpha/withdraw/card.c", "tests/alpha/after_night.py",
                  "tests/alpha/CLOSEOUT.md", "tests/alpha/NIGHT.md", "docs/acceptance/ALPHA_SUPPLY.md",
                  "docs/acceptance/QUALITY.md", "docs/acceptance/ALPHA_TIMING.md", "docs/STORAGE.md",
                  "tests/alpha/review_packet.py", "tests/alpha/screen.py", "tests/acceptance/source_inventory.py",
                  "tests/acceptance/config_complexity.py", "tests/assurance/review.py"])
    forms["inputs.sha256"] = "".join(f"{c.digest(c.ROOT / p)}  {p}\n" for p in sorted(roots)).encode()
    forms["README.txt"] = (
        "Open review packet. No approval, independent review or qualification is claimed.\n"
        "From the matching checkout, verify inputs.sha256 before reviewing. Compare the generated CSVs.\n"
        "Keep the originals immutable. Fill copies of review-*.csv in a separate review record.\n"
        "Record reviewer identity and independence, scope, UTC, decision, issue link and retest evidence.\n"
        "A blank symbol is inconclusive (inlining, optimization, link removal, symbol spelling).\n"
        "Review target configuration before drawing conclusions. See docs/ALPHA_REVIEW.md.\n"
    ).encode()
    forms["forms.sha256"] = "".join(f"{hashlib.sha256(v).hexdigest()}  {k}\n"
                                    for k, v in sorted(forms.items())).encode()
    return forms, (len(high), len(sites)-1, len(hits), len(controls))


def check(folder):
    data, counts = packet()
    if folder:
        folder.mkdir(parents=True)
        for name, content in data.items():
            with (folder / name).open("xb") as f:
                f.write(content)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            for name, content in data.items():
                (Path(tmp) / name).write_bytes(content)
            for name in ("inputs", "forms"):
                base = Path(tmp) if name == "forms" else c.ROOT
                for line in data[name + ".sha256"].decode().splitlines():
                    digest, path = line.split("  ")
                    require(c.digest(base / path) == digest, "unverifiable file " + path)
    print("PASS %d high functions, %d sites, %d projections, %d open questions" % counts)


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--output", type=Path, help="new directory for a reviewer")
    check(args.parse_args().output)
