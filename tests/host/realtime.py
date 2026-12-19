"""Replay Lean timing certificates and independently enumerate small windows."""
import json
from pathlib import Path
import subprocess
import tempfile

from editor import run

ROOT = Path(__file__).resolve().parents[2]
BASE = """version = 1
mode = "Standard"
name = "bounded"
[kernel]
frame_ticks = 40
tick_hz = 1000
irq_bound_ticks = 1
overhead_ticks = 1
[build]
opt = "s"
lto = false
[[apps]]
name = "control"
sources = ["control.c"]
budget_ticks = 16
replenish_ticks = 40
max_block_ticks = 1
threads = [
 {entry="Sample",priority=2,stack_bytes=1024,budget_ticks=6,replenish_ticks=40,period_ticks=40,deadline_ticks=30,wcet_ticks=3},
 {entry="Adjust",priority=4,stack_bytes=1024,budget_ticks=8,replenish_ticks=40,period_ticks=40,deadline_ticks=32,wcet_ticks=6}
]
[[windows]]
app = "control"
start_ticks = 0
length_ticks = 8
[[windows]]
app = "control"
start_ticks = 18
length_ticks = 10
[[windows]]
app = "control"
start_ticks = 35
length_ticks = 4
"""


def exercise(path):
    system = path / "system.toml"
    board = path / "hardware.toml"
    board.write_bytes((ROOT / "examples/incremental/hardware.toml").read_bytes())
    (path / "control.c").write_text("void Sample(void){} void Adjust(void){}\n")
    system.write_text(BASE)
    out = path / ".ss/realtime"
    run("realtime", path, "--check", error="SS426")
    result = run("realtime", path, "--strict")
    assert result == run("realtime", path, "--check", "--strict")
    assert result["status"] == "conditional" and result["cpu"] == "cortex-m4"
    assert result["deadline_certificates"] == result["minimum_certificates"] == 2
    assert not (result["verified_protected"] or result["implementation_proven"] or result["hardware_time_proven"])
    assert "SS.rtAllPhases" in result["transitive_axioms"] and "SS.cfgDeadline0_1" in result["transitive_axioms"]
    slots = set(range(8)) | set(range(18, 28)) | set(range(35, 39))
    for row in result["timing"]["rows"]:
        counts = [sum(t % 40 in slots for t in range(p, p + row["deadline_ticks"])) for p in range(40)]
        assert min(counts) == row["gross_supply_ticks"] == counts[row["minimum_phase_ticks"]]
    assert result["timing"]["rows"][1]["known_demand_ticks"] == 10
    print("PASS all phases, competing jobs and exact slack, M4", flush=True)

    # A changed file never becomes an input to an execution on replay.
    for filename in ("Realtime.lean", "lean.log", "report.json"):
        file = out / filename
        data = file.read_bytes()
        if filename == "report.json":
            changed = json.loads(data)
            changed["deadline_certificates"] += 1
            file.write_text(json.dumps(changed))
        else:
            file.write_bytes(data + b"\n")
        run("realtime", path, "--check", error="SS426")
        file.write_bytes(data)
    system.write_text(BASE + "\n# revised input\n")
    run("realtime", path, "--check", error="SS426")
    for hz in (16000000, 0, 3100):
        system.write_text(BASE.replace("tick_hz = 1000", f"tick_hz = {hz}"))
        run("validate", path, error="SS303")
    print("PASS replay rejects altered files and invalid or zero-effect reload", flush=True)

    board.write_bytes((ROOT / "examples/h743/hardware.toml").read_bytes())
    system.write_text(BASE.replace("wcet_ticks=6", "wcet_ticks=7"))
    result = run("realtime", path)
    assert result["cpu"] == "cortex-m7" and result["status"] == "insufficient"
    assert result["gross_shortfall_witnesses"] == 0 and result["deadline_certificates"] == 1
    run("realtime", path, "--strict", "--check", error="SS427")
    system.write_text(BASE.replace("deadline_ticks=32", "deadline_ticks=7"))
    result = run("realtime", path)
    assert result["status"] == "insufficient" and result["gross_shortfall_witnesses"] == 1
    assert "SS.cfgShortfall0_1" in result["transitive_axioms"]
    system.write_text(BASE.replace(",wcet_ticks=3", ""))
    result = run("realtime", path)
    assert result["status"] == "unknown" and result["deadline_certificates"] == 0
    assert result["minimum_certificates"] == 2
    print("PASS M7 insufficient reserve, gross shortfall witness, unknown WCET", flush=True)

    # Reject an exaggerated supply even when feeding the altered proposition
    # directly to Lean without comparing the surrounding report.
    source = (out / "Realtime.lean").read_text(encoding="utf-8")
    assert "rtExactMinimum 40 30 12 " in source
    negative = path / "Wrong.lean"
    false_claim = "\nexample : SS.rtFloor 40 30 13 SS.rtWindows0 = true := by decide\n"
    negative.write_text(source + false_claim, encoding="utf-8")
    lean = subprocess.run(["lean", "-t0", "-DwarningAsError=true", "-j2", negative.name],
                          capture_output=True, cwd=path, timeout=90)
    assert lean.returncode and b"error:" in lean.stdout and b"decide" in lean.stdout, lean.stdout
    run("clean", path)
    assert not out.exists()
    print("PASS Lean itself rejected a false minimum and SDK outputs were cleanable")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="SSRTOS timing ") as d:
        exercise(Path(d))
