"""Run the one-tick deadline regression on an isolated, pin-free M4 proxy."""
import json
import tempfile
from pathlib import Path

from bench import prepare, rejects, schedule_trace, service_load
from editor import run
from flash_layout import check_flash


def exercise(folder):
    project = prepare.prepare("f407ve", "service_load", folder)
    ordinary = run("build", project)
    assert ordinary["status"] == "STANDARD"
    run("verify", project)
    out = project / ".ss/build"
    flash = json.loads((out / "image.json").read_bytes())["flash"]
    check_flash(out, flash)
    assert flash["bin_gap_bytes"] > 0
    preview = run("cycles", project, "--adapter", "cmsis-dap")
    script = "\n".join(preview["capture"])
    assert preview["dry_run"] and "dump_image capture.bin" in script
    assert "dump_image control.bin" in script and "dump_image updater.bin" in script
    assert "resume" in script and "reset halt" not in script and "flash write_image" not in script

    result = run("test", project)
    log = result["simulation"]
    assert all(text in log for text in ("ICOUNT shift=0,align=off,sleep=off", "ENTRY QEMU exec,nochain",
                                       "THREAD 0 pc=", "THREAD 1 pc=", "RESULT 0 FAULTS 0"))
    run("verify", project, "--simulation")
    data = (project / ".ss/simulation/schedule.bin").read_bytes()
    captured = schedule_trace.decode(data, 16_000_000, 1000, 2, simulated=True)
    rows = captured["rows_hex"]
    stats = service_load.classify(rows, simulated=True)
    assert stats["releases"] > 0 and not captured["deadline_events"]
    assert not captured["exhaustion_events"] and not stats["while_checking"]
    for i, column in ((0, 4), (0, 8), (3, 12), (3, 6)):
        bad = bytearray.fromhex(rows[i])
        bad[column] ^= 1
        altered = rows.copy()
        altered[i] = bad.hex()
        rejects(lambda: service_load.classify(altered, simulated=True))
    print(f"PASS loaded control and one-tick deadlines, {len(rows)} simulated ticks, four rejections")


def control_sums():
    samples = [0] * 8
    total = running = 0
    for i in range(1, 12346):
        k = (i - 1) % 8
        running -= samples[k]
        samples[k] = (101 * i + 17) & 4095
        running += samples[k]
        total += (running + 4) // 8
        if i in (1, 7, 8, 256, 4096, 4103, 4104, 12345):
            assert total == service_load.expected_sum(i)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable Python assertions")
    control_sums()
    with tempfile.TemporaryDirectory(prefix="ss-loaded-check-") as home:
        exercise(Path(home).resolve())
