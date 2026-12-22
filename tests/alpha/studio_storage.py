"""Bind the tested editor bundle to its sources and bounded storage deadline hints."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re

import alpha_support as c
from alpha_support import require

RECORD = c.RECORDS / "studio-storage.json"
KEY = "dist/web/studio.js"
BUNDLE = c.ROOT / "tools/studio/out/web/studio.js"
STORAGE = "PASS bilingual storage, private queues, timeout, missing adapters and grants, add, route, save and reopen"


def sources():
    paths = ["scripts/build-studio.ps1", "scripts/check-studio.ps1", "scripts/ui-tools.ps1",
             "tools/frontend/package-lock.json", "tests/host/review.cjs",
             "tests/host/studio.cjs", "tests/host/studio_storage.cjs"]
    for folder in ("src", "Host"):
        paths.extend(p.relative_to(c.ROOT).as_posix() for p in (c.ROOT / "tools/studio" / folder).glob("*")
                     if p.is_file())
    return {p: c.digest(c.ROOT / p) for p in sorted(paths)}


def capture(log):
    lines = log.read_text("utf-8-sig").splitlines()
    require(BUNDLE.stat().st_mtime_ns <= log.stat().st_mtime_ns and
            any("SSStudio ready in " in s for s in lines) and lines[-1].startswith("Capture directory "),
            "expected a completed build-studio.ps1 + check-studio.ps1 transcript")
    native = json.loads(lines[-2])
    require(Path(native["cli"]).samefile(c.ROOT / "target/debug/ss.exe"), "unexpected CLI")
    return dict(previous=c.read(c.RECORDS / "desktop.json")["assets"][KEY],
                current=dict(bytes=BUNDLE.stat().st_size, sha256=c.digest(BUNDLE)),
                captured=datetime.fromtimestamp(log.stat().st_mtime, timezone.utc).isoformat(timespec="seconds"),
                sources=sources(), cli=c.digest(Path(native["cli"])),
                frontend=[s for s in lines if s.startswith("PASS ")],
                native={key: native[key] for key in ("ok", "version", "checked")})


def check(row):
    previous = c.read(c.RECORDS / "desktop.json")
    require(row["sources"] == sources() and row["previous"] == previous["assets"][KEY],
            "editor input or preflight changed")
    require(row["current"] == dict(bytes=318595,
                                   sha256="4978dfa0920aebde7d8e4faf84ab9a8ec19bfc7a5f67f75d26ca02035e128ebc")
            and row["current"] != row["previous"], "unexpected editor bundle")
    results = row["frontend"]
    require(len(results) == len(set(results)) == 33 and results[-1] == STORAGE and
            all(s.startswith("PASS ") and not re.search(r"[:\\]", s) for s in results),
            "frontend coverage or private path")
    require(row["native"]["ok"] is True and row["native"]["checked"] == previous["native"]["checked"]
            and len(set(row["native"]["checked"])) == 15 and re.fullmatch("[0-9a-f]{64}", row["cli"]),
            "native regression")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", type=Path, help="local successful transcript with build followed by regression")
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    require(not args.save or args.log, "regression log required")
    data = capture(args.log) if args.log else c.read(RECORD)
    check(data)
    if args.save:
        c.write_new(RECORD, data)
    print("PASS Studio deadline hints, 33 frontend checks and 15 native actions", data["current"]["sha256"])
