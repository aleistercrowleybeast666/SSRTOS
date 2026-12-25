"""Recheck native storage projects without programming or accessing a device."""
import argparse
from pathlib import Path
import tempfile

import alpha_support as c
from alpha_support import require
import media
import media_check
import pair
import dual_media

RECORD = c.RECORDS / "media32.json"
PIN = "4738f9cfb6fb1482c19a1e7d67c937b631baf9786cbd8fbe64ed59d66ab46a49"
CASES = media.CASES + media.PAIRS


def run(root):
    root.mkdir(parents=True, exist_ok=False)
    for case in CASES:
        dest = root / case
        media.make(dest, case)
        media.run("build", dest)
        media.run("verify", dest)
        media.discriminate(dest)
        record = media_check.linked(dest, case)
        _, ext, _, _ = c.board_delta.inspect(dest)
        record.update(controls=6, checked=c.now(), extra=ext)
        c.write_new(root / (case + ".json"), record)
        print(case, record["row"]["elf"][:12], "physical UNKNOWN", flush=True)


def capture(root):
    return dict(scenario="build-only and independent table checks", previous=c.digest(pair.RECORD),
                sources=pair.inputs(), builds={k: c.read(root / (k + ".json")) for k in CASES})


def check(data):
    earlier = pair.active()
    sdk = c.lineage.current()
    require(data["previous"] == pair.GUARD and data["sources"] == pair.inputs()
            and data["builds"].keys() == set(CASES), "outdated inputs")
    for key, item in data["builds"].items():
        row = item["row"]
        prev = earlier["builds"][key]["row"]
        require(c.replay.utc(item["checked"]) >= c.replay.utc("2026-12-22T00:00:00Z") and
                item["sdk"] == c.identity(sdk) and item["proofs"] == item["extra"]["theorems"]
                and item["controls"] == 6 and item["case"] == key, "different scenario")
        c.board_delta.verify_extra(row, item["extra"])
        project, hw, cfg = c.describe(media.make, key)
        project.pop("README.md", None)
        require(row["mode"] == "Protected" and row["project"] == project and
                row["source"]["inputs"] == c.identity(dict(project=project, sdk=sdk))
                and prev["source"]["toolchain"] == row["source"]["toolchain"]
                and row["image"]["flash"] <= hw["flash_bytes"] and row["image"]["ram"] <= hw["ram_bytes"]
                and item["sectors"] == earlier["builds"][key]["sectors"] ==
                [app.get("permissions", []) for app in cfg["apps"]], "changed permissions or sources")
        changes = {name for name, value in project.items() if prev["project"].get(name) != value}
        expected = {"system.toml", "card.c"} if key in media.PAIRS else set()
        if key == media.PAIRS[0]:
            expected.add("audit.c")
        require(changes == expected and prev["project"].keys() == project.keys(), "out-of-scope change")
        if key in media.PAIRS:
            check_loops(key)


def check_loops(key):
    two = key == media.PAIRS[0]
    with tempfile.TemporaryDirectory() as td:
        dest = Path(td) / "test"
        media.make(dest, key)
        dual_media.check_timing((dest / "system.toml").read_text("utf8"), two_devices=two)
        card = (dest / "card.c").read_text("ascii")
        control = (dest / "control.c").read_text("ascii")
        audit = (dest / "audit.c").read_text("ascii")
        require("n < 16384u" in card and f"start < {330 if two else 385}u" in card
                and "&& *errors == 0u && *success < 2u" in control and
                (not two or ("Audit_Append, &volume" in audit and "start < 46u" in audit)),
                "service loop or submit guard changed")


def load():
    require(c.digest(RECORD) == PIN, "unreviewed native storage build")
    data = c.read(RECORD)
    check(data)
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--build", type=Path, help="new local folder, no hardware")
    opts = parser.parse_args()
    if opts.build:
        run(opts.build.resolve())
        check(capture(opts.build.resolve()))
    else:
        load()
    print("PASS five native storage builds and 30 verifier controls. No physical verdict.")
