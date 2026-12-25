"""Run offline acceptance replays. Optional host regressions. Never access a probe or publish."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
RECORDED = (
    "lineage", "alpha_delta", "retest --negative", "objects", "delta31", "retest31 --negative",
    "templates", "host", "desktop", "studio_storage", "installed --candidate", "development", "store_board",
    "nor_revoke --negative", "sector7", "pll --negative", "adc", "adc_idle", "adc_path", "adc_contrast", "followup --replay", "edge_check --negative",
    "mixed --negative", "night --replay tests/alpha/results/mixed-pll.json",
    "timing", "supply --negative", "origins", "applicability --check", "boundary --check",
    "links", "link_run tf_read --negative", "tf_owner", "files --records-only", "mixstore",
    "performance", "four_results", "field30 --negative", "endpoints --negative", "endpoint_scope",
    "media32", "four_soak --negative", "monitor_book", "audit_can", "soak_results --replay", "withdraw", "mailboxes",
    "after_night withdraw", "after_night can", "relay_display", "relay --replay",
)
HOST = ("storage", "sector7 --host", "media_check", "pair", "files", "link_check", "boundary", "applicability", "review_packet")


def commands(host=False, matrix=True):
    for job in RECORDED + (HOST if host else ()):
        name, *args = job.split()
        if host and name in ("four_results", "field30"):
            args.append("--rebuild-reference" if name == "four_results" else "--rebuild-control")
        yield ["tests/alpha/" + name + ".py", *args]
    yield ["scripts/alpha_rights.py"]
    if matrix:
        yield ["tests/alpha/impact.py", "--negative"]
        yield ["tests/acceptance/scope.py", "--check", "--negative"]
        yield ["tests/acceptance/engineering.py", "--check"]


def check(host=False, matrix=True):
    if not __debug__:
        raise RuntimeError("assertions must be enabled")
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    env.pop("PYTHONOPTIMIZE", None)
    count = 0
    for command in commands(host, matrix):
        start = time.monotonic()
        result = subprocess.run([sys.executable, *command], cwd=ROOT, env=env, timeout=480,
                                stdin=subprocess.DEVNULL, capture_output=True)
        if result.returncode:
            raise RuntimeError(f"{' '.join(command)} exited {result.returncode}\n" +
                               (result.stdout + result.stderr).decode("utf8", "replace")[-2000:])
        print("PASS", *command, f"{time.monotonic()-start:.1f}s", flush=True)
        count += 1
    print("PASS", count, "offline checks" if not host else "offline and host checks", "no board access")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", action="store_true", help="also run compiler, coverage inventory and CLI controls")
    args = parser.parse_args()
    check(args.host)
