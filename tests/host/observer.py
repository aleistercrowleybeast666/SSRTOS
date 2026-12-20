"""SSD1 console, evidence replay, field validation and torn-read handling. No probe."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile

from bench import ROOT, prepare, rejects
from editor import run
import inspection

VERIFIER = Path(os.environ.get("SSRTOS_VERIFIER", ROOT / "target/debug/ss-verify"))
BOARDS = ("f407ve", "g474rc", "h743zi")


def decode(project, path, good=True, sim=True):
    result = subprocess.run([VERIFIER, project, "simulation" if sim else "build", "--snapshot", path],
                            capture_output=True, timeout=10)
    if not good:
        assert result.returncode == 4 and b"SS430" in result.stderr, result
        return None
    assert result.returncode == 0, result.stderr
    reply = json.loads(result.stdout)
    assert reply["offline"] and "hardware_verified" not in reply
    return reply["inspection"]


def configuration(tmp):
    project = prepare.prepare("f407ve", "observer", tmp)
    path = project / "system.toml"
    original = path.read_text()
    for before, after in [('shell = "console"', ""), ("mpu = true", "mpu = false"),
                          ('mode = "Standard"', 'mode = "Protected"'),
                          ('name = "load"', 'name = "load"\ndynamic = {total_bytes=1024,heap_bytes=512,threads=0,stack_bytes=0,objects=1}')]:
        path.write_text(original.replace(before, after))
        run("validate", project, error="SS335")
    path.write_text(original)
    run("inspect", project, error="SS726")
    run("inspect", project, "--adapter", "cmsis-dap", "--halt-check", error="SS003")
    run("inspect", ROOT / "examples/minimal", "--adapter", "cmsis-dap", error="SS732")
    alt = prepare.prepare("h743zi", "observer", tmp)
    with (alt / "hardware.toml").open("a") as fp:
        fp.write("dcache = true\n")
    run("validate", alt, error="SS335")
    print("PASS SSD1 configuration and adapter checks", flush=True)


def transport(tmp, data):
    commands = inspection.commands(0x20000100, len(data), [(0x08000000, b"test")])
    trace = "\n".join(commands)
    assert not any(op in trace for op in ("halt", "reset", "write", "resume", "program"))
    assert trace.count("dump_image snapshot") == 4 and "dump_image part0" in trace
    (tmp / "part0.bin").write_bytes(b"test")
    seq = int.from_bytes(data[:4], "little")
    prefix = "SS_VTOR 08000000\nSS_CFSR 00000000\n"
    log = prefix
    for i in range(4):
        (tmp / f"snapshot{i}.bin").write_bytes(data)
        after = seq if i == 1 else seq+2
        log += f"SS_SEQ {i} {seq:08x} {after:08x}\n"

    def read(txt=log):
        return inspection.collect(tmp, txt, len(data), [(0x08000000, b"test")])
    assert read()["raw"] == list(data)
    for bad in [log.replace("08000000", "08000004"), log.replace("SS_SEQ 1", "SS_SEQ 3"),
                log.replace("SS_CFSR", "NONE"), log+log, log.replace(f"{seq:08x} {seq:08x}", "00000001 00000001")]:
        rejects(lambda: read(bad))
    (tmp / "part0.bin").write_bytes(b"wrong")
    rejects(read)
    (tmp / "part0.bin").write_bytes(b"test")
    for bad in [bytes(len(data)), data[:-1], data[:-4]+bytes(4)]:
        (tmp / "snapshot1.bin").write_bytes(bad)
        rejects(read)
    print("PASS bracketed SSD1 acquisition, unstable generations and mismatched Flash rejected", flush=True)


def controls(tmp, path, data):
    sample = tmp / "bad.bin"
    assert len(data) == 692
    words = list(struct.unpack("<173I", data))
    faults = 16 + 12 + 4 * 16
    thread = 16 + 12
    invalid = {0:1, 1:0, 2:1, 3:2, 4:0, 5:1, 6:3, 7:0, 8:0, 10:5000, 12:0, 13:0, 14:0, 15:256,
               16:9, 19:1, thread:1, thread+1:9, thread+2:32, thread+3:0, thread+4:99999, thread+6:888,
               thread+7:0, thread+8:3, thread+9:1, thread+10:1, thread+11:1, thread+12:1, thread+13:1,
               thread+14:1, thread+15:1, thread+16+9:3, faults:1, faults+11:2, faults+12:2,
               faults+14:99999, 172:3}
    for idx, value in invalid.items():
        bad = words[:]
        assert bad[idx] != value
        bad[idx] = value
        sample.write_bytes(struct.pack("<173I", *bad))
        decode(path, sample, False)
    for bad in (data[:-4], data+b"x"):
        sample.write_bytes(bad)
        decode(path, sample, False)
    sample.write_bytes(bytes(len(data)))
    assert not decode(path, sample)["available"]
    sample.write_bytes(data)
    decode(path, sample, False, sim=False)
    print("PASS", len(invalid)+3, "invalid SSD1 inputs rejected, empty simulation distinguished", flush=True)


def verify_files(project):
    output = project / ".ss/simulation"
    report = json.loads((output / "report.json").read_bytes())
    raw = (output / "inspection.bin").read_bytes()
    view = decode(project, output / "inspection.bin")
    assert view == report["inspection"] and view["available"] and view["simulation"]
    assert view["generation"] == 4 and view["sha256"] == hashlib.sha256(raw).hexdigest()
    assert int(view["ticks"]) == int(view["idle_ticks"]) + sum(t["cpu_ticks"] for t in view["threads"])
    assert [f["age"] for f in view["faults"]] == [1, 3, 5, 7]
    assert all(f["entry"] == "Load_Run" and f["kind"] == 128 for f in view["faults"])
    assert [t["exhaustions"] for t in view["threads"]] == [0, 6, 6, 0]
    assert all(0 < t["observed_bytes"] <= t["stack_bytes"] for t in view["threads"])
    assert report["image"]["debug_snapshot"]["bytes"] == len(raw)
    plan = run("inspect", project, "--adapter", "cmsis-dap")
    assert plan["format"] == "SSD1" and plan["dry_run"] and not plan["writes"]
    assert not plan["halted_for_sampling"] and plan["bytes"] == 692
    print("PASS", report["mcu"], "threads and permitted faults", view["ticks"], "ticks", flush=True)
    return raw


def changed_report(project):
    out = project / ".ss/simulation"
    # Only mutate temporary test projects. Keep source workspaces untouched.
    files = [out / name for name in ("report.json", "evidence.json", ".complete")]
    bad = json.loads(files[0].read_bytes())
    bad["inspection"]["faults"].clear()
    files[0].write_text(json.dumps(bad), encoding="utf-8")
    evidence = json.loads(files[1].read_bytes())
    evidence["files"]["report.json"] = hashlib.sha256(files[0].read_bytes()).hexdigest()
    files[1].write_text(json.dumps(evidence), encoding="utf-8")
    files[2].write_text(hashlib.sha256(files[1].read_bytes()).hexdigest())
    run("verify", project, "--simulation", error="SS456")
    print("PASS summary mismatch rejected after independently checking the raw publication", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--built", action="store_true", help="use current verified target/boards builds")
    parser.add_argument("--matrix", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="ss-inspection-") as folder:
        tmp = Path(folder)
        configuration(tmp / "options")
        for board in BOARDS if args.matrix else BOARDS[:1]:
            if args.built:
                project = ROOT / "target/boards" / (board+"-observer")
            else:
                project = prepare.prepare(board, "observer", tmp)
                run("build", project)
                run("test", project)
            assert run("verify", project, "--simulation")["simulation"]
            raw = verify_files(project)
            if board == "f407ve":
                controls(tmp, project, raw)
                transport(tmp, raw)
                if not args.built:
                    changed_report(project)


if __name__ == "__main__":
    main()
