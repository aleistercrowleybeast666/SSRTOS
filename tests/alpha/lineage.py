"""Versioned input sets. A historical snapshot never authorizes a new flash."""
import argparse
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "tests" / name) for name in ("hardware", "acceptance")]
import baseline
import revision
from baseline import identity, replay, require

DATA = HERE / "results"


def historical():
    old, correction = replay.read(revision.bd.BUILDS), replay.read(revision.SDK)
    require(identity(old) == revision.OLD and correction["reference"] == revision.OLD
            and correction["revision"] == revision.PIN, "historical baseline changed")
    sdk = {**old["sdk"], **correction["changes"]}
    require(identity(sdk) == correction["sdk"] == revision.CURRENT, "old SDK hash mismatch")
    return sdk


def snapshots():
    base = historical()
    yield base
    for file in sorted(DATA.glob("sdk-*.json")):
        patch = replay.read(file)
        require(identity(base) == patch["previous"] and patch["changes"]
                and all(base.get(k) != v for k, v in patch["changes"].items())
                and all(not k.startswith(("/", "\\")) and ":" not in k and ".." not in Path(k).parts
                        and replay.digest(v) for k, v in patch["changes"].items()),
                "invalid SDK delta " + file.name)
        base = {**base, **patch["changes"]}
        require(identity(base) == patch["sdk"], "incorrect snapshot " + file.name)
        yield base


CAMPAIGN = "7d259cd3d916d9d0c539aa3e011eecdcbe491df5733d5b695aa69ec3f999ea76"
PIO = "905a253249b08746e4186ff58a37d25b673ea4e14429008a50d82fc81238f78d"

CAN_PLL = "eb7e4912f71e1e4472d9df591da6e2d5da504ec8f0d7c64310fe88fd822cfcbe"


def campaign():
    """Offline replay of the Alpha 1–28 corpus. Never an input to programming."""
    current()
    return exact(CAMPAIGN)


def current():
    sdk = list(snapshots())[-1]
    require(identity(sdk) == CAN_PLL,
            "unreviewed SDK snapshot")
    baseline.file_map(ROOT, sdk, "Alpha build inputs")
    return sdk


def exact(digest):
    for sdk in snapshots():
        if identity(sdk) == digest:
            return sdk
    raise ValueError("unknown SDK revision")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--review", type=Path, help="show changed files of a verified build")
    args = parser.parse_args()
    if args.review:
        row, extra, tools, sdk = revision.bd.inspect(args.review.resolve(), verify=True)
        before = list(snapshots())[-1]
        require(set(before) <= set(sdk), "removed inputs need manual impact analysis")
        changed = {k: v for k, v in sdk.items() if before.get(k) != v}
        baseline.file_map(ROOT, changed, "changed inputs")
        print("previous", identity(before), "new", identity(sdk))
        print("\n".join(sorted(changed)))
    else:
        print("PASS", identity(current()), "revision count", len(list(snapshots())))
