"""Run the real OpenOCD identity expressions on a Tcl register model, no probe."""
import sys
from pathlib import Path
from tkinter import Tcl, TclError
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hardware"))
import swd

CPU, ID = 0x411FC271, 0x20036450


def exercise(seq, fault=None, writing=False, after=(CPU, ID), opt=0xaa00, size=2048):
    tcl = Tcl()
    sequence = list(seq)
    halted = False

    def read(addr, bits, n):
        a = int(addr, 0)
        if a in (0xe000ed00, 0x5c001000):
            return after[a == 0x5c001000] if halted else sequence.pop(0)
        return {0x1ff1e880: size, 0x5200201c: opt, 0x52002038: 255, 0x52002138: 255}[a]

    def reset(how):
        nonlocal halted
        assert how == "halt"
        halted = True

    tcl.createcommand("read_memory", read)
    tcl.createcommand("echo", lambda text: text)
    tcl.createcommand("reset", reset)
    script = "; ".join(swd.identity("STM32H743ZIT6", writing=writing, core_only=not writing))
    try:
        tcl.eval(script)
    except TclError as exc:
        assert fault is not None and fault in str(exc), (fault, str(exc))
        if fault.startswith(("incoherent", "identity", "CPU", "device")):
            assert not halted
    else:
        assert fault is None and halted == writing
        assert (int(tcl.eval("set part")), int(tcl.eval("set device"))) == (CPU, ID)


def transient():
    log = ("Error: [stm32h7x.cpu0] Cortex-M CPUID: 0x20036450 is unrecognized\n"
           "Error: [stm32h7x.cpu0] Examination failed\nError: Target not examined yet\n"
           "failed to read memory\n")
    assert swd.examination_alias(log)
    for other in [log.replace("450", "469"), log.replace("h7x", "f4x"),
                  "Error: reset failed\n" + log, "SSRTOS CPU mismatch\n" + log,
                  "SS_BEFORE_RESET\n" + log, "SS_CORE\n" + log, log + "SS_ID"]:
        assert not swd.examination_alias(other)
    bad = SimpleNamespace(returncode=1, stdout=b"", stderr=log.encode())
    good = SimpleNamespace(returncode=0, stdout=b"SS_ID valid", stderr=b"")
    with patch.object(swd.time, "sleep"), patch.object(swd.subprocess, "run", side_effect=[bad, bad, good]):
        assert swd.invoke([], retry_examine=True) == "SS_EXAMINE_ALIAS\n" * 2 + "SS_ID valid"
    for active, count in [(True, 5), (False, 1)]:
        with patch.object(swd.time, "sleep"), patch.object(swd.subprocess, "run", return_value=bad) as run:
            try:
                swd.invoke([], retry_examine=active)
            except RuntimeError:
                assert run.call_count == count
            else:
                raise AssertionError("must refuse")
    print("PASS pre-examination failure only, bounded retries, 7 non-retry cases")


def main():
    transient()
    ok = [CPU, ID]
    exercise([ID, ID] * 22 + ok * 2)
    exercise([CPU, CPU, *ok, ID, ID, *ok], writing=True)
    exercise([CPU, CPU] * 24, "incoherent", True)
    exercise(ok + [ID, ID] * 23, "incoherent", True)
    exercise([0x410fc241, ID] + ok * 2, "CPU mismatch", True)
    exercise([CPU, 0x10076413] + ok * 2, "device family", True)
    exercise(ok + [CPU, ID ^ 0x10000], "identity changed", True)
    exercise(ok * 2, "halted CPU", True, after=(CPU ^ 1, ID))
    exercise(ok * 2, "halted device", True, after=(CPU, ID ^ 0x10000))
    exercise(ok * 2, "density", True, size=1024)
    exercise(ok * 2, "protection", True, opt=0)
    exercise(ok * 2, "swap", True, opt=0x8000aa00)
    print("PASS two independent H743 ID pairs and ten refusal cases including post-reset changes")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("assertions required")
    main()
