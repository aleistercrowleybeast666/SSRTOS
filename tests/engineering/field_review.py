"""Re-examine archived observations. Never contact the target or rewrite its verdicts."""
from pathlib import Path
from fractions import Fraction
import argparse
import json
import sys
import io
import subprocess
import tempfile
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "tests" / p) for p in ("alpha", "performance")]
import adc_path
import adc_contrast
import mailboxes
import soak_results
import soak_report
from alpha_support import require

RECORD = HERE / "observations.json"
ARCHIVE = ROOT / "tests/alpha/results"
SOURCE = "bad8383e13a02f99119fa3c6dbece77a8adab20a"
# Relative comparison screens. No direct measurement of voltage, oscillator or die temperature.
# DS8626 Table 34, DS12110 Table 37. A host interval is not a crystal calibration.
LIMIT = {"f407ve": Fraction(1, 100), "h743zi": Fraction(3, 640)}


def read(key):
    return json.loads((ARCHIVE / (key + ".json")).read_bytes())


def close_to_nominal(profile, rounds, elapsed):
    require(type(rounds) is int and rounds > 0 and type(elapsed) is int and elapsed > 0,
            "invalid elapsed time or round count")
    relative = Fraction(rounds * 80 - elapsed, elapsed)
    return round(relative * 1_000_000), abs(relative) <= LIMIT[profile]


def classify(row):
    require(row["nominal_frame_ms"] == 80 and row["host_ms"] == 43_200_000 and
            row["group_count"] == 144 and len(row["gaps"]) == 144 - row["usable"], "unexpected interval")
    n = row["final_round"] - row["first_round"]
    require(n == row["delta"]["rounds"] and n > 0 and row["profile"] in LIMIT, "invalid delta")
    profile = row["profile"]
    delta, fits = close_to_nominal(profile, n, row["host_ms"])
    observed = row["relative_ppm"]
    observed_fits = abs(observed) <= LIMIT[profile] * 1_000_000
    progress = "PASS" if fits and observed_fits else "UNKNOWN"
    checked = (row["start_boot"] == row["final_boot"] == row["boot"] and
               row["missed"] == row["lifetime_ticks"]["start_late"] == 0 and
               min(row["stack_free_bytes"].values()) >= 512 and
               row["delta"]["restarts"] == row["delta"]["faults"] + row["delta"]["budgets"])
    capture = "PASS" if row["usable"] == row["group_count"] else "UNKNOWN"
    return dict(elf=row["elf"], legacy=row["status"], original_reason=row["reason"],
                source="PLL_HSI", cpu_hz=96_000_000 if profile == "f407ve" else 128_000_000,
                nominal=540000, rounds=n, round_ppm=delta, online_ppm=observed,
                comparison_ppm=float(LIMIT[profile]*1_000_000), progress=progress,
                sampled_scheduler="PASS" if checked else "FAIL", acquisition=capture, missed=row["missed"],
                usable=row["usable"], missing=[x["index"] for x in row["gaps"]], boot=row["boot"],
                continuity="FAIL" if not checked else "PASS" if progress == capture == "PASS" else "UNKNOWN")


def evaluate_interval():
    data = read("soak-night")
    require(data["schema"] == "ssrtos-overnight-1" and data["sdk"] == soak_results.c.lineage.CAN_PLL,
            "not the reviewed campaign")
    # Full journal replay retains every accepted and rejected group, RCC fields, boot checks,
    # ELF binding, stacks and the legacy status. Only the separate progress policy changes.
    calculated = soak_results.summarize(data["intervals"])
    require(data["summary"] == calculated, "stale summary")
    boards = {name: classify(row) for name, row in calculated["cpu"].items()}
    require(boards.keys() == set(soak_results.ORDER), "missing site")
    return boards, calculated


def bus_report(full):
    actual = read("mailboxes-live")["records"]
    words = {k: v["sample"]["words"] for k, v in actual.items()}
    pair = mailboxes.pair(words)
    for i, name in enumerate(("F4-A", "F4-B"), 1):
        head, _, _ = mailboxes.unpack(words[name], i)
        require(head["mcr"] & (1 << 4) and head["attempts"] == 8192 and
                head["accepted"] == head["sent"] + head["lost"] + head["errors"], "unexpected mode")
    invalid = {name: [p["index"] for p in entries] for name, entries in full["can_audit"]["invalid"].items()}
    return dict(short=pair, short_outcome="PASS", no_auto_retry=True, rejected_groups=invalid,
                long_outcome="UNKNOWN", long_counters={k: v["full"] for k, v in full["can"].items()})


def adc_report():
    data = read("adc-path")
    require(data == adc_path.assess(data["tool_identity"]), "bad ADC replay")
    a = read("field30")["records"]["vcp"]
    b = read("rerun-a")
    adc_contrast.review(b["contrast"], b["runs"]["vcp"], b["runs"]["vcp"]["program"]["elf"])
    counts = {"vectors": [0, 0], "sram": [0, 0]}
    for row in b["contrast"]["runs"]:
        for key, stat in row["summary"].items():
            group = "vectors" if key.endswith("vectors") else "sram"
            for j, k in enumerate(("wrong", "words")):
                counts[group][j] += stat[k]
    require(read("adc-witness")["observation"]["halted_and_internal"] == "PASS"
            and counts == {"vectors": [0, 920], "sram": [1090, 1840]}, "different ADC controls")
    return dict(verified_copies=a["sample"]["witness"][1], serial_bytes=4 * len(a["vcp"]),
                internal_serial_halted="PASS", function="PASS", debug_read="UNRELIABLE",
                contrast=counts, patched_bytes=read("adc-idle")["delta"], cause=None,
                errors={k: sum(v["substitutions"].values()) for k, v in data["populations"].items()})


def previous():
    result = {}
    for board in ("f407ve", "g474rc", "h743zi"):
        trials = ("soak", "endurance") if board == "h743zi" else ("soak",)
        for trial in trials:
            entries = soak_report.records(board, trial)
            known = soak_report.gaps(board) if trial == "soak" else None
            require(len(entries) >= 2, "missing archived trial")
            samples = soak_report.validate(board, entries, known, campaign=trial)
            result[board+"-"+trial] = dict(records=len(samples), segments=samples[-1][3],
                                                breaks=sorted(known or {}))
    return result


def generate():
    boards, full = evaluate_interval()
    return dict(schema="ssrtos-field-reassessment-v1", base=SOURCE, boards=boards, can=bus_report(full),
                adc=adc_report(), historical=previous())


def controls():
    _, full = evaluate_interval()
    a = full["cpu"]["F4-A"]
    ok = classify(a)
    require(ok["legacy"] == "UNKNOWN" and ok["continuity"] == "PASS", "A retest")
    c = classify(full["cpu"]["F4-C"])
    require(c["progress"] == "PASS" and c["continuity"] == c["acquisition"] == "UNKNOWN" and
            len(c["missing"]) == 10, "gap lost")
    for field in ("missed", "final_boot"):
        require(classify({**a, field: a[field]+1})["continuity"] == "FAIL", "timing hid " + field)
    for k, bound in LIMIT.items():
        for sign in (-1, 1):
            for extra in (0, 1):
                # Pick an integral boundary. One more frame in either direction must be rejected.
                count = bound.denominator + sign * (bound.numerator + extra)
                require(close_to_nominal(k, count, bound.denominator*80)[1] == (extra == 0), "boundary")
    require(classify({**a, "relative_ppm": -10001})["progress"] == "UNKNOWN", "cross check")
    bad = {k: v["sample"]["words"] for k, v in read("mailboxes-live")["records"].items()}
    bad["F4-B"][-1] ^= 1
    try:
        mailboxes.pair(bad)
    except ValueError:
        return
    raise ValueError("corrupt receiver bitmap accepted")


def historical_replay(negative):
    # No live check is replaced. The original checks see ONLY their version of the firmware.
    # Git is a source of bytes, never used to change the current worktree.
    import history_check
    history_check.audit()
    if not (ROOT / ".git").exists():
        raise SystemExit("Full replay requires a checkout with the archived Git revision. Use --observations for the recorded summaries.")
    data = subprocess.check_output(["git", "archive", "--format=zip", SOURCE], cwd=ROOT)
    with tempfile.TemporaryDirectory(prefix="ss-original-") as temporary, ZipFile(io.BytesIO(data)) as archive:
        work = Path(temporary)
        for entry in archive.infolist():
            name = entry.filename
            if name.startswith(("community/tmp102/", "examples/driver/")) or name in (
                    "tests/host/max6675.c", "tests/host/tmp102.py", "tests/host/tmp102.c"):
                continue
            if not entry.is_dir():
                archive.extract(entry, work)
        mirror = work / "tests/engineering"
        mirror.mkdir(exist_ok=True)
        for path in (RECORD, Path(__file__)):
            (mirror / path.name).write_bytes(path.read_bytes())
        cmd = [sys.executable, "-B", "-I", str(mirror / "field_review.py"), "--original-inputs"]
        subprocess.run(cmd + (["--negative"] if negative else []), cwd=work, check=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--record", action="store_true")
    ap.add_argument("--negative", action="store_true")
    ap.add_argument("--original-inputs", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--observations", action="store_true", help="check published observations, no source-replay claim")
    args = ap.parse_args()
    if args.observations:
        require(not (args.record or args.negative or args.original_inputs), "choose one mode")
        import history_check
        history_check.audit()
        snapshot = json.loads(RECORD.read_bytes())
        raw = read("soak-night")
        require(raw["sdk"] == soak_results.c.lineage.CAN_PLL and snapshot["base"] == SOURCE and
                snapshot["boards"] == {k: classify(row) for k, row in raw["summary"]["cpu"].items()}
                and snapshot["can"] == bus_report(raw["summary"]) and snapshot["adc"] == adc_report(),
                "changed observations")
        print("PASS saved observations only, firmware inputs not re-executed")
        raise SystemExit(0)
    if not args.original_inputs and not args.record:
        historical_replay(args.negative)
        raise SystemExit(0)
    result = generate()
    if args.negative:
        controls()
    if args.record:
        with RECORD.open("x", encoding="utf8", newline="\n") as f:
            json.dump(result, f, ensure_ascii=False, sort_keys=True, indent=2)
            f.write("\n")
    else:
        require(result == json.loads(RECORD.read_bytes()), "engineering review changed")
    for name, v in result["boards"].items():
        print(name, v["rounds"], v["round_ppm"], v["progress"], v["sampled_scheduler"], v["acquisition"])
    print("PASS historical clocks, ordered acquisition, bxCAN, ADC witnesses and discontinuities")
