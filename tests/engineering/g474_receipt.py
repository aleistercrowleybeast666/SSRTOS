"""Bind public application records to their sanitized sample pairs."""
import hashlib
import json
from pathlib import Path

import g474_telemetry as telemetry

BASE = Path(__file__).resolve().parent


def sha(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def verify(record, offline, profile):
    samples = record["samples"]
    # Keep original key order. The acquisition journal uses compact LF JSON.
    body = b"".join((json.dumps(group, separators=(",", ":"))+"\n").encode() for group in samples)
    app = record["application"]
    receipt = record["observation"]
    assert app["source_binary"] == receipt["firmware"] == offline["binary"]
    assert app["updater"] == "acknowledged" and app["start"] < app["completed"] <= receipt["start_utc"]
    assert receipt["start_utc"] < receipt["end_utc"]
    assert receipt["script"] == sha(BASE/"g474_telemetry.py")
    assert receipt["event_sha256"] == hashlib.sha256(body).hexdigest()
    result = telemetry.analyze(samples, profile)
    assert set(receipt) == set(result) | {"event_sha256", "start_utc", "end_utc", "script", "firmware"}
    assert all(receipt[k] == value for k, value in result.items())
    print("Replayed", profile, receipt["status"], receipt["paired_groups"], "pairs")


def main():
    if not __debug__:
        raise SystemExit("enable assertions")
    offline = json.loads((BASE/"g474-application.json").read_bytes())
    assert offline["guard"] == sha(BASE/"g474_application.py")
    assert offline["mode"] == "Protected" and offline["mcu"] == "STM32G474RET6"
    assert offline["application_start"] == 0x08008000 and offline["slot_end"] == 0x08040000
    assert offline["offline"] == "PASS" and offline["physical"] == "NOT RUN"
    assert offline["rejected_mutations"] == 6
    previous = None
    for p in ("short", "night"):
        path = BASE/("g474-application-"+p+".json")
        if p == "night" and not path.exists():
            print("No published night record")
            continue
        record = json.loads(path.read_bytes())
        verify(record, offline, p)
        if previous is not None:
            assert record["application"] == previous["application"]
            assert record["observation"]["start_utc"] >= previous["observation"]["end_utc"]
        previous = record


if __name__ == "__main__":
    main()
