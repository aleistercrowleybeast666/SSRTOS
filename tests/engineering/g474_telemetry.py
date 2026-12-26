"""Replay the private G474 application fixture's sanitized bridge samples.

No device IO. The normal status channel exposes one 32-bit diagnostic tag in
this fixture. Keep that evidence separate from a full SWD snapshot.
"""
import argparse
import hashlib
import json
from pathlib import Path

PROFILES = {"short": (120, 30), "night": (43200, 300)}
FLAGS = {0xDA: "valid", 0xDB: "supervisor_failure", 0xDC: "unpublished",
         0xDD: "maintenance", 0xDE: "starting", 0xDF: "invalid_report"}
SCOPE = ("Application status only. The local bridge checked a published report. "
         "No SWD identity, byte readback, hard timing bound or general platform verdict.")


def decode(tag):
    if type(tag) is not int or not 0 <= tag < 2**32:
        raise ValueError("expected one unsigned word")
    return FLAGS.get(tag >> 24, "other_image"), tag & 0xFFFFFF


def counter_delta(start, end):
    # The reporting firmware validates these identities at both endpoints.
    return dict(rounds=end-start, restarts=end//2-start//2,
                faults=(end+2)//4-(start+2)//4, budget_stops=end//4-start//4,
                log_overwrites=10*(end-start))


def analyze(groups, profile):
    seconds, period = PROFILES[profile]
    expected = seconds//period+1
    issues = []
    faults = []
    valid = []
    attempts = 0
    previous = None
    for i, g in enumerate(groups):
        if set(g) != {"slot", "samples", "misses"} or type(g["slot"]) is not int or g["slot"] != i:
            raise ValueError("event shape or slot order")
        if type(g["misses"]) is not int or g["misses"] < 0 or not isinstance(g["samples"], list):
            raise ValueError("attempt count or sample sequence")
        attempts += g["misses"]
        pair = []
        if len(g["samples"]) != 2:
            issues.append([i, "incomplete_pair"])
        for m in g["samples"]:
            if (set(m) != {"at_ms", "tag", "same_session", "fresh"} or
                    type(m["at_ms"]) is not int or type(m["fresh"]) is not bool or
                    type(m["same_session"]) is not bool):
                raise ValueError("sample shape")
            if not m["same_session"] or not m["fresh"]:
                issues.append([i, "session_or_freshness"])
                continue
            kind, value = decode(m["tag"])
            if kind in ("supervisor_failure", "invalid_report"):
                faults.append([i, kind, value])
                continue
            if kind != "valid" or value < 9:
                issues.append([i, kind if kind != "valid" else "early"])
                continue
            t = m["at_ms"]
            if not 0 <= t-i*period*1000 <= 15000:
                issues.append([i, "late_or_early"])
            if previous:
                delta_ms = t-previous[0]
                dr = value-previous[1]
                if delta_ms <= 0 or dr <= 0:
                    issues.append([i, "progress_or_time_regression"])
                if delta_ms > 15000 and abs(80*dr-delta_ms) > delta_ms*0.02+2000:
                    issues.append([i, "progress_discontinuity"])
            previous = t, value
            pair.append(previous)
        if len(pair) == 2:
            dt = pair[1][0]-pair[0][0]
            if not 1000 <= dt <= 12000:
                issues.append([i, "pair_interval"])
            valid.extend(pair)
    if len(groups) != expected:
        issues.append([len(groups), "group_count"])
    summary = dict(schema=1, profile=profile, scope=SCOPE, expected_groups=expected,
                   observed_groups=len(groups), paired_groups=len(valid)//2, missed_queries=attempts,
                   issues=issues, failures=faults)
    if len(valid) >= 2:
        first_ms, start = valid[0]
        final_ms, end = valid[-1]
        duration = final_ms-first_ms
        if duration < seconds*1000:
            issues.append([len(groups)-1, "too_short"])
        summary.update(first=start, last=end, elapsed_ms=duration)
        if duration > 0 and end > start:
            summary["observed_rate_delta_percent"] = round(100*((end-start)*80/duration-1), 6)
            if not (faults or issues):
                summary["from_validated_rounds"] = counter_delta(start, end)
    summary["status"] = "FAIL" if faults else ("UNKNOWN" if issues else "PASS")
    return summary


def review(path, profile):
    source = path.read_bytes()
    rows = [json.loads(line) for line in source.splitlines()]
    result = analyze(rows, profile)
    result["event_sha256"] = hashlib.sha256(source).hexdigest()
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("log", type=Path)
    cli.add_argument("profile", choices=PROFILES)
    args = cli.parse_args()
    record = review(args.log, args.profile)
    print(json.dumps(record, indent=2))
    raise SystemExit(0 if record["status"] == "PASS" else 1)
