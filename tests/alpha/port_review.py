"""Review closed port diagnostics with historical and field criteria kept distinct.

The compact receipts omit probe data and raw rejected bus reads. Retain the full
source interval and the ordered journal privately to reproduce the review.
"""
import argparse
import json
from pathlib import Path
import alpha_support as c
from alpha_support import require
import diagnostic
from four_soak import attach
import night
import port_inputs as ports


def verdict(record, field):
    try:
        night.validate(record, field_clock=field)
    except ValueError as error:
        return {"status": "UNKNOWN", "reason": str(error)}
    return {"status": "PASS"}


def review(directory):
    attached = attach(directory)
    record = attached["interval"]
    label, board = record["instance"], record["profile"]
    require(record["schema"] == ports.SCHEMA and record["source"] == ports.PIN and
            label in ("F4-A", "F4-B", "F4-C", "H7") and
            board == ("h743zi" if label == "H7" else "f407ve"), "unmatched test site")
    program = record["programs"][board]
    require(program["instance"] == label, "ambiguous site")
    diagnostic.check_binding(board, record["bindings"][board], program, duplex=record.get("duplex"), ports=True)
    a, b = record["start"][board], record["finish"][board]
    first, last = night.validate_stop(board, a), night.validate_stop(board, b)
    original = verdict(record, False)
    terminal = attached["terminal"]
    if original["status"] == "PASS":
        require(terminal.get("result") == "PASS" and terminal["phase"] == "complete", "missing success")
    else:
        require(terminal.get("error") == original["reason"] and terminal["phase"] == "replay",
                "different failure at replay")
    points = record["samples"][board]
    seconds, period = record["seconds"], record["period"]
    reviewed = verdict(record, True) if (seconds, period) == (43200, 300) else {"status": "N/A"}
    usable = [p for p in points if p.get("valid", 0) >= 2 and not p.get("regression", True) and
              p.get("unit_matches", 0) >= 2 and p["first"][6] < p["last"][6]]
    late = [i for i, p in enumerate(points) if not 0 <= p["elapsed_ms"] - i*period*1000 < period*1000]
    rounds = last["rounds"] - first["rounds"]
    delta = {k: last[k] - first[k] for k in
             ("rounds", "restarts", "faults", "budgets", "pulses", "log_overwrites", "missed")}
    endpoints = {"rounds": [first["rounds"], last["rounds"]], "boots": [a["ledger"][1], b["ledger"][1]],
                 "unchanged_boot_record": a["ledger"] == b["ledger"],
                 "software_reset_before_start": bool(record["before"]),
                 "start_utc": a["utc"], "finish_utc": b["utc"]}
    water = {k: last[k] for k in ("worker_free", "supervisor_free", "start_late", "job_peak",
                                   "first_recovery", "last_recovery", "max_recovery", "syscall_peak")}
    comparison = None
    if reviewed["status"] != "N/A":
        comparison = dict(net_ppm=round(1e6*(rounds*80/(1000*seconds)-1), 2))
        if len(usable) > 1:
            elapsed = usable[-1]["elapsed_ms"] - usable[0]["elapsed_ms"]
            advance = (usable[-1]["last"][6] - usable[0]["last"][6])*80
            comparison["observed_ppm"] = round(1e6*(advance/elapsed-1), 2)
    result = dict(site=label, model=program["model"], elf=program["elf"], sdk=ports.SDK,
                  inputs=record["bindings"][board]["inputs"], toolchain=record["bindings"][board]["toolchain"],
                  elapsed_ms=record["elapsed_ms"], seconds=seconds, period=period, endpoints=endpoints,
                  delta=delta, since_boot=water, planned=(seconds + period - 1)//period,
                  groups=len(points), usable=len(usable), late=late,
                  accepted_frames=sum(p.get("valid", 0) for p in points),
                  rejected_frames=sum(p.get("rejected", 0) for p in points),
                  gaps=[p["index"] for p in points if p not in usable], clock=comparison,
                  original=original, field_review=reviewed, journal=attached["journal"],
                  source=c.digest(directory / "interval.json"))
    if record.get("duplex"):
        result["can"] = "Separate bus assessment required"
    print(label, original, reviewed, len(usable), "groups", rounds, "rounds", delta["missed"], "missed")
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("stations", type=Path, nargs="+")
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    reports = [review(t.resolve(strict=True)) for t in args.stations]
    require(len({row["site"] for row in reports}) == len(reports), "duplicate observations")
    if args.out:
        c.write_new(args.out, dict(schema=1, test=c.digest(Path(__file__)), version=ports.PIN,
                    monitor_at_review=c.digest(Path(night.__file__)), results=reports,
                    scope="Separate physical intervals, no aggregation. Watermarks and peaks include warm-up."))


if __name__ == "__main__":
    main()
