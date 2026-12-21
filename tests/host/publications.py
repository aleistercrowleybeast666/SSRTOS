"""SWD publication checks using the retained cross-round ADC sample. No probe."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/hardware"))
import adc_window
import guard
import records
import swd


def rejected(action, reason):
    try:
        action()
    except ValueError as ex:
        assert reason in str(ex), (ex, reason)
        return
    raise AssertionError("invalid snapshot accepted")


def main():
    if not __debug__:
        raise RuntimeError("assertions required")
    data = json.loads((ROOT / "tests/acceptance/checkpoints/D11tr.json").read_bytes())
    rejected_row = data["acquisition_issues"][1]["rejected_row"]
    old, new = rejected_row[3], rejected_row[7]
    assert (old, new) == (1705, 1706)
    model = "STM32H743ZIT6"
    def validate(row):
        adc_window.validate_snapshot(dict(zip(adc_window.FIELDS, row, strict=True)), model)

    def decode(*packets):
        return swd.stable_publications(packets, adc_window.WORDS)

    rejected(lambda: validate(rejected_row), "unexpected job")
    crossed = [old, *rejected_row, new]
    rejected(lambda: decode(crossed), "no complete")
    rejected(lambda: decode([new, *rejected_row, new]), "inconsistent report")
    # Controlled synthetic positive. Never used as a hardware observation.
    ok = rejected_row.copy()
    ok[3] = new
    validate(ok)
    packet = [new, *ok, new]
    assert decode(crossed, packet, [0, *ok, new], [new, *ok, 0]) == [ok]
    for i in (3, 7, len(ok)-1):
        damaged = packet.copy()
        damaged[i+1] = old
        rejected(lambda: decode(packet, damaged), "inconsistent report")
    for edge in (0, old, new):
        damaged = [edge, *ok, new]
        damaged[3] = 42
        rejected(lambda: decode(packet, damaged), "failure during")
    for value in (True, -1, 1 << 32, "4"):
        rejected(lambda: decode([value, *ok, new]), "malformed")
    rejected(lambda: decode(packet[:-1]), "malformed")
    rejected(lambda: decode(), "missing publication")
    # The error text remains stable for the original D17 reader. Live
    # diagnostics add context while still rejecting the *entire* group.
    corrupt = [0x080001d1] * (adc_window.WORDS + 2)
    corrupt[12:16] = [0] * 4
    try:
        decode(packet, corrupt)
    except ValueError as exc:
        assert str(exc) == "failure during SWD publication 0x80001d1"
        assert "same_word=19/23" in exc.__notes__[0] and "magic=0x80001d1" in exc.__notes__[0]
    else:
        raise AssertionError("repeated SWD word was accepted")
    # A consistent commit cannot waive the original functional checks.
    damaged = ok.copy()
    damaged[9] = 0
    validated, = decode([new, *damaged, new])
    rejected(lambda: validate(validated), "unexpected job")
    # Also exercise the four supervisor report widths and header layouts.
    for words, scenario in ((guard.ACCESS_WORDS, 5), (guard.LIFECYCLE_WORDS, 6),
                            (records.WORDS, 7), (guard.LIFECYCLE_WORDS + len(guard.DMA_FIELDS), 9)):
        row = [0] * words
        row[3] = row[7] = row[-1] = 25
        row[6] = scenario
        full = [25, *row, 25]
        assert swd.stable_publications([[24, *row, 25], full], words) == [row]
        row[-1] = 24
        rejected(lambda: swd.stable_publications([[25, *row, 25]], words), "inconsistent report")
        row[2] = 0x80000001
        rejected(lambda: swd.stable_publications([[0, *row, 0]], words), "failure during")
    print("PASS retained split ADC record, four supervisor layouts, 24 rejection controls and repeated-word diagnosis")


if __name__ == "__main__":
    main()
