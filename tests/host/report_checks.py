"""Offline self-check for the shipped R1 claims, input selection and local links."""
from collections import Counter
from copy import deepcopy
from functools import lru_cache
from itertools import product
from pathlib import Path
import re
import sys
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/acceptance"))
import baseline
from boards_report import BOARDS, SCENARIOS
import matrices
from replay import require
import report


@lru_cache(maxsize=80)
def content(path):
    return path.read_text(encoding="utf8")


def check_links():
    # Link targets are relative to the document, including when unpacked in a new SDK.
    pages = [ROOT / "README.md", ROOT / "tests/acceptance/README.md", *(ROOT / "docs").rglob("*.md")]
    urls = anchors = 0
    for page in sorted(pages):
        for target in re.findall(r"\]\(([^) ]+)\)", content(page)):
            if target.startswith(("https:", "http:", "mailto:")):
                continue
            part, _, anchor = unquote(target).partition("#")
            base = (page.parent / part).resolve() if part else page
            why = f"{page.relative_to(ROOT)} -> {target}"
            require(not Path(part).is_absolute() and base.is_relative_to(ROOT) and base.exists(), why)
            urls += 1
            if not anchor or page.parent != report.DEST:
                continue
            if re.fullmatch(r"L[1-9][0-9]*", anchor):
                require(int(anchor[1:]) <= len(content(base).splitlines()), why)
            else:
                require(content(base).count(f'id="{anchor}"') == 1, why)
            anchors += 1
    return urls, anchors


def rejects(action):
    try:
        action()
    except ValueError:
        return
    raise ValueError("invalid evidence accepted")


def check_decisions():
    priority = {"N/A": 0, "PASS": 1, "UNKNOWN": 2, "FAIL": 3}
    count = 0
    for width in range(1, 5):
        for values in product(priority, repeat=width):
            require(matrices.group_status(values) == max(values, key=priority.get), values)
            count += 1
    for bad in ([], ["PASS", ""], ["N/A", "SKIP"], ["FAIL", None]):
        rejects(lambda: matrices.group_status(bad))
    return count


def check_host():
    host = report.read("host")["sessions"]
    newest = report.host.check_checks(host)
    first = next(iter(newest.values()))
    require(first["status"] == "PASS", "regression fixture requires a known passing command")
    rejects(lambda: report.host.check_checks([*host, host[-1]]))
    broken = dict(first, status="FAIL", exit_code=0)
    batch = next(record for record in host if any(row is first for row in record["checks"]))
    altered = dict(batch, checks=[broken if row is first else row for row in batch["checks"]])
    rejects(lambda: report.host.check_checks([altered if row is batch else row for row in host]))
    broken["exit_code"] = 1
    for status in ("FAIL", "UNKNOWN"):
        broken["status"] = status
        checks = report.host.check_checks([altered if row is batch else row for row in reversed(host)])
        require(checks[first["command"]]["status"] == status, "attempt hidden by ordering")
    rejects(lambda: report.host.check_checks([dict(s, checks=[r for r in s["checks"]
                   if r["command"] != first["command"]]) for s in host]))
    return len(newest)


def check_selection(board):
    key = "f407ve-quota"
    data = {"runs": {key: board.data["runs"][key]}}
    label = board.matches[key][1]
    current = board.records[label, key]

    def outcome(record, k=key, others=None):
        return baseline.classify(data, {("fixture", k): record, **(others or {})})[key][0]

    require(outcome(current) == "same_inputs", "reference sample")
    require(outcome(current, k="g474rc-quota") == "UNKNOWN", "cross-board evidence")
    require(outcome(current, k="f407ve-lock_trace") == "UNKNOWN", "cross-scenario evidence")
    require(baseline.classify(data, {})[key] == ("UNKNOWN", None), "absent evidence")
    for field, name, value in (("program", "config", "f" * 64), ("program", "elf", "e" * 64),
                               ("program", "mode", "Standard"), ("program", "verified", False),
                               ("image", "flash", 0), ("image", "ram", 0),
                               ("source", "toolchain", None), ("observation", "result", "UNKNOWN")):
        modified = deepcopy(current)
        modified[field][name] = value
        require(outcome(modified) == "UNKNOWN", (field, name))
    old = deepcopy(current)
    old["source"]["test_only"] = "different"
    require(outcome(old) == "same_artifact", "binary-only reuse classified as identical inputs")
    old["program"]["observed_utc"] = "2000-01-01T00:00:00Z"
    old["observation"]["result"] = "FAIL"
    require(outcome(old, others={(label, key): current}) == "FAIL", "earlier matching failure hidden")
    return len(board.matches)


def check_summary(functions, protection, board):
    page = content(report.DEST / "README.md")
    for rows, name in ((functions, "FUNCTIONS"), (protection, "PROTECTION")):
        counts = Counter(r["status"] for r in rows)
        numbers = [len(rows), *(counts[v] for v in ("PASS", "FAIL", "UNKNOWN", "N/A"))]
        require(f"]({name}.md) | " + " | ".join(map(str, numbers)) + " |" in page, name)
        require(len({r["key"] for r in rows}) == len(rows), name)
        require(all("#" + r["key"].lower() + ")" in page for r in rows
                    if r["status"] in ("FAIL", "UNKNOWN")), "unlisted gap")
    paired = set()
    for code, (short, _, _, mhz, _) in BOARDS.items():
        cases = list(board.selected(code))
        modes = Counter(build["mode"] for _, build, *_ in cases)
        kinds = Counter(k for _, _, k, *_ in cases)
        require(all(board.status(code, c) == "PASS" for c, *_ in cases), "refresh landing page")
        peak = board.sample(code, "quota")["trace"]["summary"]["observed_peak_excess"]
        require(f"]({short}.md) | {modes['Standard']} | {modes['Protected']} | {kinds['same_inputs']} | "
                f"{kinds['same_artifact']} | {peak / mhz:.5f} µs |" in page, code)
        paired.update(f"{code}-{case}" for case in SCENARIOS if board.status(code, case) != "N/A")
    require(paired == set(board.matches), "board set changed")


def main():
    checks = check_decisions()
    host_count = check_host()
    pages, functions, protection, board = report.collect()
    total = check_selection(board)
    check_summary(functions, protection, board)
    for name, text in pages.items():
        require((report.DEST / name).read_bytes() == text.encode(), "stale report " + name)
    urls, anchors = check_links()
    print("PASS", checks, "grade combinations,", host_count, "host commands,", total, "firmware cases,",
          urls, "local references,", anchors, "report anchors")


if __name__ == "__main__":
    main()
