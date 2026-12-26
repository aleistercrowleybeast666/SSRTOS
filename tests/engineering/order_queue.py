"""Optional two-process budget for the long Windows port regression.

Drives protected_orders.build unchanged. Reserve memory for the operator and
data collection. A 'pause' file stops admission after current builds finish.
Use protected_orders.py --out to independently validate the archive set.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
import ctypes
import os
import shutil
import time
import traceback

import protected_orders as orders


def free_mib():
    # MEMORYSTATUSEX begins with two DWORDs, followed by seven DWORDLONGs.
    stats = (ctypes.c_uint64 * 8)()
    stats[0] = ctypes.sizeof(stats)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stats)):
        raise OSError("memory status unavailable")
    return stats[2] >> 20, stats[4] >> 20


def admit(free, committed, busy):
    if busy == 0:
        # With over two GiB resident headroom a single build on our host
        # left over one GiB of commit available throughout the pilot.
        return (free >= 1024 and committed >= 1800) or (free >= 2048 and committed >= 1472)
    return busy == 1 and free >= 1984 and committed >= 3072


def priority(row):
    # Preserve the original round-robin order within each tier. Priorities
    # affect scheduling only. Archive replay always uses the full catalog.
    part = row["part"]
    focus = part.startswith(("STM32F4", "STM32G4", "STM32H7"))
    if not focus:
        return 3
    if row["native"] and part.startswith(("STM32F407", "STM32G474", "STM32H743")):
        return 0
    return 1 if row["native"] else 2


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", required=True)
    p.add_argument("--reference-first", action="store_true",
                   help="build the native F407, G474, H743 orders, then F4, G4 and H7 before other families")
    p.add_argument("--reference-only", action="store_true",
                   help="stop after F4/G4/H7 entries; full archive reports will remain partial")
    args = p.parse_args()
    if os.name != "nt":
        p.error("use the serial protected_orders.py on other hosts")
    root = orders.cache_path(args.cache)
    pin = orders.inputs()
    refs = orders.plan()
    old = {f.stem for f in root.glob("*.zip")}
    assert old <= refs.keys() and not any(root.glob("*-failure-*.txt"))
    pending = [v for k, v in refs.items() if k not in old]
    if args.reference_only:
        pending = [r for r in pending if priority(r) < 3]
    expected = len(old) + len(pending)
    if args.reference_first or args.reference_only:
        pending.sort(key=priority)
        print("pending by priority", [sum(priority(r) == i for r in pending) for i in range(4)], flush=True)
    pending.reverse()
    print(orders.stamp(), "cached", len(old), "new", len(pending), flush=True)
    active = {}
    failures = 0
    completed = len(old)
    issued = 0
    with ThreadPoolExecutor(max_workers=2) as pool:
        while active or pending:
            if failures >= 3 or (root/"pause").exists():
                pending.clear()
            if pending and len(active) < 2:
                if shutil.disk_usage(root).free < 5 * 1024**3:
                    raise OSError("disk reserve")
                free, committed = free_mib()
                if admit(free, committed, len(active)):
                    if issued % 20 == 0:
                        assert orders.inputs() == pin
                    ref = pending.pop()
                    job = pool.submit(orders.build, root, ref, pin)
                    active[job] = ref["part"], time.perf_counter()
                    issued += 1
            if not active:
                if pending:
                    print(orders.stamp(), "memory reserve", free_mib(), flush=True)
                    time.sleep(15)
                continue
            done, _ = wait(active, timeout=3, return_when=FIRST_COMPLETED)
            for job in done:
                name, started = active.pop(job)
                try:
                    result = job.result()
                except Exception as exc:
                    failures += 1
                    report = root/(name+"-failure-"+str(time.time_ns())+".txt")
                    with report.open("x", encoding="utf8") as stream:
                        traceback.print_exc(file=stream)
                    print("ERROR", orders.stamp(), name, type(exc).__name__, flush=True)
                    continue
                completed += 1
                print("PASS", orders.stamp(), completed, name, result["flash"], result["ram"],
                      round(time.perf_counter()-started, 2), len(active), free_mib(), flush=True)
    assert orders.inputs() == pin
    print("archive count", completed, "of", len(refs), "requested endpoint", expected, flush=True)
    return 1 if failures or completed < expected else 0


if __name__ == "__main__":
    raise SystemExit(main())
