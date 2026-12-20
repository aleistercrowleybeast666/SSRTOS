"""Compare complete CLI-built MPU guests with the independent Lean oracle."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import tempfile

from bench import ROOT, prepare, rejects
from editor import run
import schedule_trace as log

BOARDS = {"f407ve": 16_000_000, "g474rc": 16_000_000, "h743zi": 64_000_000}
RESULTS = ROOT / "tests/performance/results"
MODEL = ["SSPartition", "SSDispatch"]


def contract(tmp):
    sources = [(ROOT / f"proof/{name}.lean").read_text(encoding="utf-8") for name in MODEL]
    assert sources[1].startswith("import SSPartition\n")
    combined = sources[0] + "\n" + sources[1].removeprefix("import SSPartition\n")
    assert not re.search(r"\b(sorry|axiom|unsafe|admit|native_decide|run_tac)\b", combined)
    evaluation = tmp / "DispatchEvidence.lean"
    evaluation.write_text(combined + "\n#eval SS.probeTrace 8 SS.probeInitial\n", encoding="utf-8", newline="\n")
    pin = (ROOT / "proof/lean-toolchain").read_text().strip().split(":v")[1]
    version = subprocess.check_output(["lean", "--version"], encoding="utf-8").strip()
    assert version.startswith(f"Lean (version {pin},")
    lines = subprocess.check_output(["lean", "-t0", "-DwarningAsError=true", "-j2", evaluation],
                                    encoding="utf-8", timeout=90).strip().splitlines()
    oracle = bytes(json.loads(lines.pop()))
    assert oracle == log.PARTITION
    audited = set()
    for line in lines:
        m = re.fullmatch(r"'SS\.(\w+)' (?:depends on axioms: \[([^\]]+)\]|does not depend on any axioms)", line)
        assert m and m[1] not in audited, line
        if m[2]:
            assert set(m[2].split(", ")) <= {"propext", "Classical.choice", "Quot.sound"}
        audited.add(m[1])
    assert set(re.findall(r"^theorem (\w+)", combined, re.M)) == audited
    assert {"dispatchEvidence", "dispatchQuotas", "dispatchCounts1024", "dispatchDelta"} <= audited
    print("PASS", len(audited), "Lean declarations and 8-tick oracle", oracle.hex(), flush=True)
    return {"theorems": len(audited), "oracle": oracle.hex(), "lean": pin,
            "contract_sha256": hashlib.sha256(combined.encode()).hexdigest()}


def controls(data, hz):
    def decode(d):
        return log.decode(d, hz, 500, 3, simulated=True, partition=True)
    tests = [(0, 0), (4, 2), (8, 1), (12, 1), (16, 1), (20, 2), (25, 3), (28, 2)]
    # Independently perturb running, billed and next; the latter can be wrong
    # even when aggregate CPU charging is unchanged.
    for i in (0, 1, 2, 3, 7, 511, 1023):
        p = log.HEAD.size + i * log.ROW.size
        tests.extend((p + k, data[p+k] ^ 1) for k in (0, 4, 5, 6, 7, 8, 12, 16, 20))
        tests.append((p+27, 255))
    for index, wrong in tests:
        altered = bytearray(data)
        assert altered[index] != wrong
        altered[index] = wrong
        rejects(lambda: decode(altered))
    rejects(lambda: decode(data[:-1]))
    rejects(lambda: decode(data + b"\0"))
    rejects(lambda: log.decode(data, hz, 500, 3, partition=True))
    raw = bytearray(data)
    raw[8] = 1
    for i in range(log.CAPACITY):
        start = (0xfffffff0 + i*32000) & 0xffffffff
        struct.pack_into("<II", raw, log.HEAD.size + i*log.ROW.size + 16, start, (start+83) & 0xffffffff)
    # Synthetic timestamps are never stored in the evidence directory.
    wrap = log.decode(raw, hz, 500, 3, partition=True)
    assert wrap["entry_to_dispatch"]["maximum"] == 83
    assert wrap["entry_to_dispatch"]["minimum"] == 83
    assert wrap["limit_entry_to_dispatch"]["count"] == 384
    assert wrap["active_tick_intervals"]["minimum"] == 32000
    raw[24:28] = (3).to_bytes(4, "little")
    raw[28] = 1
    end = log.HEAD.size + 4 * log.ROW.size
    raw[end:] = bytes(len(raw)-end)
    assert log.decode(raw, hz, 500, 3)["pending"]
    rejects(lambda: log.decode(raw, hz, 500, 3, partition=True))
    raw[end] = 1
    rejects(lambda: log.decode(raw, hz, 500, 3))
    print(f"PASS {len(tests)+5} record rejections, prefix handling and counter wrap", flush=True)


def policy(tmp):
    test = prepare.prepare("f407ve", "partition", tmp)
    system = test / "system.toml"
    src = system.read_text()
    for replace, value in [('mode = "Standard"', 'mode = "Protected"'),
                          ("mpu = true", "mpu = false"), ("frame_ticks = 8", "frame_ticks = 0"),
                          ("[kernel]", "[kernel]\ntickless = true"),
                          ("[kernel]", "[kernel]\ncycle_trace = true")]:
        assert replace in src
        system.write_text(src.replace(replace, value))
        run("validate", test, error="SS334")
    system.write_text(src)
    run("cycles", test, "--adapter", "stlink", error="SS725")
    alt = prepare.prepare("h743zi", "partition", tmp)
    hw = alt / "hardware.toml"
    raw = hw.read_text()
    for value in ('ram_bank = "DTCM"', 'dcache = true'):
        hw.write_text(raw + value + "\n")
        run("validate", alt, error="SS334")
    print("PASS seven trace configuration rejections and unsupported adapter", flush=True)


def disabled(tmp, trace_image):
    path = prepare.prepare("f407ve", "partition", tmp)
    system = path / "system.toml"
    system.write_text(system.read_text().replace("schedule_trace = true", "schedule_trace = false")
                      .replace("lean = true", "lean = false"))
    run("cycles", path, "--adapter", "cmsis-dap", error="SS725")
    run("build", path)
    out = path / ".ss/build"
    off = json.loads((out / "image.json").read_bytes())
    assert off["schedule_trace"] is None
    symbols = subprocess.check_output(["arm-none-eabi-nm", out / "firmware.elf"])
    assert b"ss_arch_schedule_samples" not in symbols
    # Compare with a build that has the same Lean option, since the
    # configuration hash is part of the ELF.
    system.write_text(system.read_text().replace("schedule_trace = false", "schedule_trace = true"))
    run("build", path)
    on = json.loads((out / "image.json").read_bytes())
    assert on["schedule_trace"]["bytes"] == trace_image["schedule_trace"]["bytes"] == log.LENGTH
    ram = on["ram"]["loaded_or_reserved"] - off["ram"]["loaded_or_reserved"]
    flash = on["flash"]["programmed_bytes"] - off["flash"]["programmed_bytes"]
    assert log.LENGTH <= ram <= log.LENGTH + 32
    print("PASS trace feature disabled, no sampler symbol; delta", ram, "RAM,", flash, "flash", flush=True)
    return dict(ram_bytes=ram, flash_bytes=flash)


def cross_check(data, report, hz):
    checked = log.decode(data, hz, 500, 3, simulated=True, partition=True)
    assert checked["event_hex"] == log.PARTITION.hex() * 128
    assert checked["charges"] == {"0":256,"1":128,"2":512,"idle_or_uncharged":128}
    assert checked["tick_switches"] == 512 and checked["complete"]
    assert checked["deadline_events"] == checked["exhaustion_events"] == checked["released_jobs"] == 384
    assert checked["entry_to_dispatch"] is None
    independent = report["schedule_capture"]
    for field in ("raw_sha256","deadline_events","exhaustion_events","released_jobs","tick_switches",
                  "count","capacity","complete","pending","proves_wcet"):
        assert checked[field] == independent[field], field
    assert independent["thread_charges"] == [256,128,512] and independent["idle_or_uncharged"] == 128
    assert independent["simulation"] and report["verification"]["status"] == "PASS"
    assert len(independent["timeline"]) == 1024
    for index, row in enumerate(independent["timeline"]):
        assert tuple(row) == log.ROW.unpack_from(data, log.HEAD.size + index*log.ROW.size)[1:7]
    return checked


def build_one(tmp, board, hz, model, output):
    project = prepare.prepare(board, "partition", tmp)
    out = project / ".ss"
    result = run("build", project)
    assert result["image"] == "IMAGE_CONSISTENT"
    verify = run("verify", project)
    assert verify["lean_theorems"] >= 98 and verify["verification"]["status"] == "PASS"
    plan = run("cycles", project, "--adapter", "cmsis-dap")
    assert plan["dry_run"] and plan["halts_temporarily"]
    script = "\n".join(plan["capture"])
    assert "dump_image capture.bin" in script and "28704" in script and "resume" in script
    assert "flash write_image" not in script and "reset halt" not in script
    target = json.loads((out / "build/report.json").read_bytes())
    assert target["schedule_capture"] is None and target["lean"]["theorems"] == verify["lean_theorems"]
    assert target["image"]["schedule_trace"]["samples_cycles"]
    assert target["image"]["schedule_trace"]["bytes"] == log.LENGTH
    assert target["image"]["cycle_trace"] is None
    run("test", project)
    sim = out / "simulation"
    checked = run("verify", project, "--simulation")
    report = json.loads((sim / "report.json").read_bytes())
    assert not report["image"]["schedule_trace"]["samples_cycles"]
    assert checked["image"] == "IMAGE_CONSISTENT" and checked["simulation"]
    assert all(f"THREAD {i} pc=" in report["simulation_log"] for i in range(3))
    path = sim / "schedule.bin"
    data = path.read_bytes()
    capture = cross_check(data, report, hz)
    controls(data, hz)
    assert "仿真提交 1024 条" in (sim / "report.md").read_text(encoding="utf-8")
    path.write_bytes(data[:32])
    run("verify", project, "--simulation", error="SS452")
    path.write_bytes(data)
    if board == "f407ve":
        # A changed summary must also fail after updating its manifest
        # checksum. The checker independently re-decodes the recorded events.
        files = [sim / name for name in ("report.json", "evidence.json", ".complete")]
        original = [p.read_bytes() for p in files]
        try:
            bad = json.loads(original[0])
            bad["schedule_capture"]["deadline_events"] = 0
            files[0].write_text(json.dumps(bad), encoding="utf-8")
            record = json.loads(original[1])
            record["files"]["report.json"] = hashlib.sha256(files[0].read_bytes()).hexdigest()
            files[1].write_text(json.dumps(record), encoding="utf-8")
            files[2].write_text(hashlib.sha256(files[1].read_bytes()).hexdigest())
            run("verify", project, "--simulation", error="SS456")
        finally:
            for p, src in zip(files, original, strict=True):
                p.write_bytes(src)
    print("PASS", board, "1024 recorded ticks, 512 switches, 384 intentional deadlines", flush=True)
    artifact = dict(board=board, model=model, mcu=report["mcu"], hardware_verified=False,
                    target_bin=verify["bin_sha256"], simulator_bin=checked["bin_sha256"],
                    build_theorems=verify["lean_theorems"], observation=capture)
    if board == "f407ve":
        artifact["enabled_cost"] = disabled(tmp / "off", target["image"])
    if output:
        output.mkdir(parents=True, exist_ok=True)
        (output / f"dispatch-{board}.json").write_text(json.dumps(artifact, indent=2) + "\n",
                                                       encoding="utf-8", newline="\n")


def archive(model):
    for board, hz in BOARDS.items():
        evidence = json.loads((RESULTS / f"dispatch-{board}.json").read_bytes())
        assert evidence["board"] == board and not evidence["hardware_verified"]
        assert evidence["model"] == model
        assert evidence["mcu"] == prepare.BOARDS[board][0]
        assert evidence["build_theorems"] >= 98
        assert all(re.fullmatch("[a-f0-9]{64}", evidence[k]) for k in ("target_bin","simulator_bin"))
        item = log.replay(evidence["observation"], hz, simulated=True)
        assert item["event_hex"] == 128 * model["oracle"]
        assert item["tick_switches"] == 512 and item["deadline_events"] == 384
        assert item["released_jobs"] == 384 and item["exhaustion_events"] == 384
        if board == "f407ve":
            assert evidence["enabled_cost"]["ram_bytes"] >= log.LENGTH
    print("PASS 3072 committed rows in archived QEMU schedule captures", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--matrix", action="store_true")
    mode.add_argument("--check", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not __debug__ or (args.output and not args.matrix):
        raise SystemExit("enable assertions and use --matrix to write archives")
    with tempfile.TemporaryDirectory(prefix="ss-ssp1-") as home:
        tmp = Path(home)
        model = contract(tmp)
        if args.check:
            archive(model)
            return
        policy(tmp / "policy")
        for board, hz in BOARDS.items():
            if args.matrix or board == "f407ve":
                build_one(tmp, board, hz, model, args.output)


if __name__ == "__main__":
    main()
