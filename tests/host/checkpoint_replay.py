"""Reject independent mutations before the external file ledger is checked."""
from copy import deepcopy
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "acceptance"))
import replay


def reject(callback, *args):
    try:
        callback(*args)
    except (KeyError, ValueError, TypeError, IndexError):
        return
    raise RuntimeError("mutated checkpoint was accepted")


def main():
    records = replay.review()
    replay.check_supplements(records, replay.CHECKPOINTS)
    total = 0
    original = replay.read(replay.CHECKPOINTS / "D15.json")
    for change in (
        lambda a: a["acquisition_issues"].pop(),
        lambda a: a["acquisition_issues"][0].update(result="PASS"),
        lambda a: a["acquisition_issues"][1].update(rejected_header=[0]*8),
        lambda a: a["retry_capture"].update(elf="0"*64),
        lambda a: a["retry_capture"]["samples"][0].pop(),
        lambda a: a["runs"]["f407ve-lifecycle"]["observation"]["events"][0].update(tick=0),
    ):
        altered = deepcopy(original)
        change(altered)
        reject(replay.check_retry, altered)
        total += 1

    original = replay.read(replay.CHECKPOINTS / "D17.json")
    key = "f407ve-adc_trace"
    for change in (
        lambda a: a["acquisition_issues"].pop(),
        lambda a: a["acquisition_issues"][-1].update(result="PASS"),
        lambda a: a["acquisition_issues"][-1]["packet"].update(width=0),
        lambda a: a["acquisition_issues"][-1]["packet"]["rows"][0].__setitem__(3, 42),
        lambda a: a["retry_readbacks"][key]["packets"][0]["rows"][0].__setitem__(0, 0),
        lambda a: a["retry_readbacks"][key]["packets"][0].update(elf="0"*64),
        lambda a: a["retry_readbacks"][key]["capture"].update(raw_hash="0"*64),
        lambda a: a["retry_readbacks"][key]["capture"].update(observed_utc="2020-02-01T12:01:03Z"),
        lambda a: a["runs"][key]["observation"]["snapshots"][1].update(ticks=0),
    ):
        altered = deepcopy(original)
        change(altered)
        reject(replay.check_adc_retries, altered)
        total += 1

    def test(label, name, *edits):
        nonlocal total
        for operation in edits:
            row = deepcopy(records[label, name])
            operation(row, row["program"], row["observation"])
            reject(replay.verify, label, name, row)
            total += 1

    test("B3", "f407ve-quota",
         lambda r, p, o: p.update(config=""),
         lambda r, p, o: p.update(model="STM32H743ZIT6"),
         lambda r, p, o: p.update(artifact="UNKNOWN"),
         lambda r, p, o: p.update(rdp="bb"),
         lambda r, p, o: p.update(write_protection=True),
         lambda r, p, o: p.update(probe="private"),
         lambda r, p, o: p.update(lean_theorems=0),
         lambda r, p, o: p.update(mode="Standard"),
         lambda r, p, o: p["segments"][1].__setitem__(0, "0x8000000"),
         lambda r, p, o: o.update(elf="0" * 64),
         lambda r, p, o: o.update(matched_elf=False),
         lambda r, p, o: o.update(observed_utc="2020-01-01T01:02:03Z"),
         lambda r, p, o: o.update(cfsr=1),
         lambda r, p, o: o["trace"]["rows"].pop(),
         lambda r, p, o: r["wrap"].update(halted_for_wrap=True),
         lambda r, p, o: r["wrap"]["after"].update(count=4294967295),
         lambda r, p, o: r["image"]["timer"].update(proven_stop_bound=1),
         lambda r, p, o: r["image"]["timer"].update(forced_compare_vector=False),
         lambda r, p, o: r["image"].update(ram=999999),
         lambda r, p, o: r["source"].pop("kernel"))
    test("B2", "g474rc-core",
         lambda r, p, o: p.update(cpuid="411fc271"),
         lambda r, p, o: p.update(idcode="20036450"),
         # Even a part reporting 512 KiB cannot exceed the RC rating.
         lambda r, p, o: p["segments"].append(["0x8040000", 8]),
         lambda r, p, o: o["delta"].update(ticks=1))
    test("D7", "g474rc-jobs",
         lambda r, p, o: r["image"].update(timer=None),
         lambda r, p, o: r["image"]["timer"].update(forced_compare_vector=True),
         lambda r, p, o: r["image"]["timer"].update(proven_stop_bound=0))
    test("D4", "h743zi-dma",
         lambda r, p, o: o.update(checked_cache_lines=0),
         lambda r, p, o: o.update(timeout_then_completion=False),
         lambda r, p, o: o.update(pads=True))
    test("D6", "f407ve-lock_recovery",
         lambda r, p, o: o["snapshots"][1].update(wait_ticks=6),
         lambda r, p, o: o["fault_site"].update(opcode_le="00bf"))
    test("D2b", "h743zi-dma_recovery",
         lambda r, p, o: o.update(result="PASS"),
         lambda r, p, o: o["words"].__setitem__(2, 0))
    test("D9a", "f407ve-service_load",
         lambda r, p, o: o["unexpected"].clear(),
         lambda r, p, o: o["summary"].update(missed=1))
    test("B5", "f407ve-lock_recovery", lambda r, p, o: r["worker"]["words"].__setitem__(5, 0))
    with tempfile.TemporaryDirectory(prefix="ss-ledger-") as tmp:
        ledger = Path(tmp) / "ledger.json"
        folder = Path(tmp) / "checkpoints"
        folder.mkdir()
        sample = folder / "test.json"
        sample.write_text('{"v":1}')
        replay.check_ledger(folder, ledger, True)
        sample.write_text('{\r\n  "v": 1\r\n}\r\n')
        replay.check_ledger(folder, ledger)
        sample.write_text('{"v":1,"v":2}')
        reject(replay.read, sample)
        sample.write_text('{"v":NaN}')
        reject(replay.read, sample)
        sample.write_text('{"v":2}')
        reject(replay.check_ledger, folder, ledger, True)
        sample.unlink()
        reject(replay.check_ledger, folder, ledger, True)
    print(f"PASS {total} observation mutations and four JSON/ledger controls")


if __name__ == "__main__":
    main()
