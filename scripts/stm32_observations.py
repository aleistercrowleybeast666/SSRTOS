"""Join only the measured assemblies to their own STM32 catalog entries.

Read sanitized receipts. The private SWD journal remains necessary to repeat the
full station review. A bridge report is replayed from its published sample pairs.
"""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
ALPHA = ROOT/"tests/alpha"
LAB = ROOT/"tests/engineering"
sys.path.insert(0, str(LAB))
import g474_receipt
import g474_telemetry


def require(ok, why):
    if not ok:
        raise ValueError(why)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(name):
    return json.loads((LAB/(name+".json")).read_bytes())


def delta(lo, hi):
    counts = g474_telemetry.counter_delta(lo, hi)
    counts["budgets"] = counts.pop("budget_stops")
    counts.update(pulses=(hi+1)//2-(lo+1)//2, missed=0)
    return counts


def wired(receipt, plan, profile, seconds, period, pack):
    pins = json.loads((ALPHA/"port-night-sdk.json").read_bytes())
    require(receipt["schema"] == 1 and receipt["version"] == sha(ALPHA/"port-night-sdk.json") and
            receipt["test"] == sha(ALPHA/"port_review.py") and
            receipt["monitor_at_review"] == sha(ALPHA/"night.py") and
            plan["current"] == pins["id"] and plan["physical"] == "NOT RUN", "station context changed")
    course = plan["results"][profile]
    ref = course["binding"]
    mcu = {"f407ve": "STM32F407VET6", "h743zi": "STM32H743ZIT6"}[profile]
    slots = ["F4-A", "F4-B", "F4-C"] if profile == "f407ve" else ["H7"]
    require(course["status"] == ref["verified"] == "PASS" and course["board"] == mcu and
            pins["toolchains"][profile] == ref["toolchain"], "unbound image")
    stations = receipt["results"]
    require(sorted(s["site"] for s in stations) == slots, "missing or duplicate station")
    require(len({s["journal"] for s in stations}) == len(stations), "shared station journal")
    result = []
    for row in sorted(stations, key=lambda r: r["site"]):
        require(row["model"] == mcu and row["sdk"] == pins["id"] and
                all(row[k] == ref[k] for k in ("elf", "toolchain", "inputs")) and
                (row["seconds"], row["period"]) == (seconds, period), "wrong board, period or SDK")
        start = datetime.fromisoformat(row["endpoints"]["start_utc"])
        end = datetime.fromisoformat(row["endpoints"]["finish_utc"])
        require(start.tzinfo and end.tzinfo and end > start, "station time")
        a, b = row["endpoints"]["rounds"]
        observed = row["delta"]
        initial = row["original"]["status"]
        review = row["field_review"]["status"]
        chosen = initial if review == "N/A" else review
        require(chosen in ("PASS", "UNKNOWN", "FAIL") and initial in ("PASS", "UNKNOWN", "FAIL")
                and (review == "N/A") == (seconds != 43200), "unexpected criterion")
        require(initial != "FAIL" or chosen != "PASS", "failure cannot be superseded by clock review")
        if chosen == "PASS" or initial == "PASS":
            require((end-start).total_seconds() >= seconds-1, "truncated station interval")
            require(row["planned"] == row["groups"] == row["usable"] == seconds//period
                    and not row["late"] and not row["gaps"] and
                    row["accepted_frames"] + row["rejected_frames"] == row["groups"]*64 and
                    row["accepted_frames"] >= 2*row["groups"] and
                    seconds*1000 <= row["elapsed_ms"] < 1000*(seconds+period), "incomplete coverage")
            lo, hi = row["endpoints"]["boots"]
            require(lo == hi and lo > 0 and row["endpoints"]["unchanged_boot_record"] and
                    9 <= a < b and delta(a, b) == observed, "mismatched application progress")
        if review == "PASS":
            limit = 10000 if profile == "f407ve" else 4687.5
            expected = round(1e6*((b-a)*80/(1000*seconds)-1), 2)
            require(row["clock"]["net_ppm"] == expected and abs(expected) <= limit
                    and abs(row["clock"]["observed_ppm"]) <= limit, "clock review mismatch")
        result.append(dict(site=row["site"], seconds=seconds, status=chosen, original=initial,
                           groups=row["usable"], planned=row["planned"], milliseconds=row["elapsed_ms"],
                           rounds=observed["rounds"], restarts=observed["restarts"], source=pack))
    return mcu, dict(method="SWD", cpu=course["cpu_hz"], elf=ref["elf"], runs=result)


def radio(receipt, fixture, profile, pack):
    require(__debug__, "enable receipt assertions")
    require(fixture["mcu"] == "STM32G474RET6" and fixture["mode"] == "Protected" and
            fixture["application_start"] == 0x08008000 and fixture["slot_end"] == 0x08040000 and
            fixture["guard"] == sha(LAB/"g474_application.py") and fixture["offline"] == "PASS"
            and fixture["physical"] == "NOT RUN", "wrong fixture")
    try:
        g474_receipt.verify(receipt, fixture, profile)
    except AssertionError as exc:
        raise ValueError("unreplayable status receipt") from exc
    s = receipt["observation"]
    counts = s.get("from_validated_rounds", {})
    return dict(site="G474", seconds=g474_telemetry.PROFILES[profile][0], status=s["status"],
                original=s["status"], groups=s["paired_groups"], planned=s["expected_groups"],
                milliseconds=s.get("elapsed_ms"), rounds=counts.get("rounds"),
                restarts=counts.get("restarts"), source=pack)


def measured():
    plan = read("port-night-preflight")
    result = {}
    for prefix, target, duration, period in (
            ("port-short-first", "f407ve", 120, 24), ("port-short-repeat", "f407ve", 150, 30),
            ("port-night-f4", "f407ve", 43200, 300), ("port-short-h7", "h743zi", 120, 24),
            ("port-night-h7", "h743zi", 43200, 300)):
        if (prefix.startswith("port-night-") or target == "h743zi") and not (LAB/(prefix+".json")).exists():
            continue
        mcu, record = wired(read(prefix), plan, target, duration, period, prefix)
        entry = result.setdefault(mcu, dict(method="SWD", cpu=record["cpu"], elf=record["elf"], runs=[]))
        entry["runs"].extend(record["runs"])
    fixture = read("g474-application")
    rows = []
    for profile in ("short", "night"):
        prefix = "g474-application-"+profile
        if profile == "night" and not (LAB/(prefix+".json")).exists():
            continue
        rows.append(radio(read(prefix), fixture, profile, prefix))
    result[fixture["mcu"]] = dict(method="UART", cpu=80000000, elf=fixture["elf"], runs=rows)
    # Keep distinct HSI device tests out of the PLL endurance runs and their ELF identities.
    import board_device_receipts
    observations = read("board-devices")
    deltas = board_device_receipts.verify(observations)
    for name, sample in observations["results"].items():
        model = sample["record"]["program"]["model"]
        require(model in result and result[model]["method"] == "SWD", "unexpected hardware test")
        projection = result[model].setdefault("devices", dict(site=sample["site"], rounds={}))
        require(projection["site"] == sample["site"], "mixed device station")
        projection["rounds"][sample["case"]] = deltas[name]["rounds"]
    return result
