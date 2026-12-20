"""Check compact MSP fallback, dispatch flags and live-measurement parser."""
from pathlib import Path
import json
import struct
import tempfile

from bench import latency, prepare, rejects
from editor import run


def check(path, requested, active, direct, mpu=False, sim=False):
    data = run("test" if sim else "build", path)
    assert data["status"] == "STANDARD"
    result = run("verify", path, *(["--simulation"] if sim else []))
    out = path / ".ss" / ("simulation" if sim else "build")
    image = json.loads((out/"image.json").read_bytes())
    assert result["elf_sha256"] == image["elf_sha256"]
    ram = image["ram"]
    assert ram["compact_stack_requested"] is requested and ram["compact_stack_active"] is active
    assert ram["msp"] == (16384 if mpu else 1536 if active else 4096)
    assert ram["proven_stack_upper_bound"] is None and ram["measured_peak"] is None
    commands = json.loads((out/"commands.json").read_bytes())
    for flag, enabled in (("SS_COMPACT_STACK", active), ("SS_DIRECT_TICK", direct)):
        assert any("-D"+flag in c for c in commands) == enabled
        assert any(flag.lower() in c for c in commands) == enabled
    print("PASS", path.name, out.name, ram["msp"], "B MSP, direct tick", direct, flush=True)


def command_matrix(base):
    path = prepare.prepare("f407ve", "compact", base)
    check(path, True, True, True)
    check(path, True, True, True, sim=True)
    source = path/"system.toml"
    sample = source.read_text(encoding="utf-8")
    for variant, direct in [(sample.replace("lto = true", "lto = false"), True),
                            (sample+"\n[services]\nlog = true\n", False),
                            (sample.replace("tick_hz = 1000", "tick_hz = 1000\ntickless = true"), False),
                            (sample+"\nipc = [{name='start',kind='Semaphore',capacity=1}]\n", False)]:
        source.write_text(variant, encoding="utf-8")
        check(path, True, False, direct)
    source.write_text(sample.replace("compact_stack = true", "compact_stack = 1"), encoding="utf-8")
    run("validate", path, error="SS101")
    for template in ("minimal", "f103"):
        minimal = base/template
        run("new", minimal, template)
        check(minimal, True, True, False, sim=True)
    project = base/"full"
    run("new", project, "realtime")
    system = project/"system.toml"
    system.write_text(system.read_text(encoding="utf-8").replace("[kernel]", "[kernel]\ncompact_stack=true"),
                      encoding="utf-8")
    check(project, True, False, False, mpu=True)


def watermark():
    painted = struct.pack("<I", 0xa55a3cc3) * 384
    for used in (4, 40, 104, 1280):
        raw = painted[:-used] + bytes(used)
        result = latency.stack_usage(raw)
        assert result["changed_suffix"] == used
        assert result["pattern_prefix"] == 1536 - used
    for raw in (painted, painted[:-1], bytes(1536), painted[:-1284]+bytes(1284)):
        rejects(lambda: latency.stack_usage(raw))
    for bits in ("f"*96, "z"*96, "f"*95, "0"*96):
        rejects(lambda: latency.bitmap_usage(bits))
    print("PASS 4 watermark offsets and 8 invalid captures")


if __name__ == "__main__":
    watermark()
    with tempfile.TemporaryDirectory(prefix="ss-compact-") as tmp:
        command_matrix(Path(tmp))
