"""SSJ1 controls, image trimming and the paired periodic workload. Offline only."""
import argparse
from pathlib import Path
import json
import subprocess
import tempfile

from bench import prepare, rejects
from editor import run
import job_trace as trace


def synthetic():
    header = [b"SSJ1", 1, 1, 16_000_000, 32000, 2, 64, 0]
    rows = []
    for i in range(64):
        tick = i // 2 * 40
        stamp = (0xffffffdd + tick * 32000 + (i % 2) * 1000) % trace.MOD
        rows.append([i % 2, tick, tick, stamp, (stamp+510) % trace.MOD,
                     (stamp+560) % trace.MOD, 1, 2 + i % 2, 130 + 10*(i % 2), 80,
                     0x4041 if not i % 2 else 0x404101])
    return header, rows


def check_decode():
    header, rows = synthetic()

    def read():
        blob = trace.HEAD.pack(*header) + b"".join(trace.ROW.pack(*row) for row in rows)
        return trace.decode(blob, 16_000_000, 500, 2, demo=True)

    expected = read()
    trace.replay(expected, 16_000_000)
    # SSJ1 carries two Boolean measurements. The four-state label belongs to reporting.
    assert expected["physical_wcet_proven"] is False and expected["frequency_measured"] is False
    for i, summary in enumerate(expected["grouped"]):
        assert summary["thread"] == i and summary["elapsed_cycles"]["count"] == 32
        assert summary["one_dispatch_same_tick"]["maximum"] == 560
        assert summary["first_elapsed"] == summary["later_elapsed"]["minimum"] == 560
        assert summary["completion_body"]["median_low"] == 50
        assert summary["syscall_bodies"]["maximum"] == 130 + i*10
    checks = 0
    for i in range(8):
        saved = header[i]
        header[i] = b"SSJ2" if not i else saved ^ 1
        rejects(read)
        header[i] = saved
        checks += 1
    for row in rows:
        for pos, bad in enumerate([2, 0xffffffff, 0, row[4], row[5], row[3], 0, 0, 0, 0, 1]):
            saved = row[pos]
            row[pos] = 90000 if pos == 2 else bad
            rejects(read)
            row[pos] = saved
            checks += 1
    for bad in [dict(raw_sha256="0"*64), dict(physical_wcet_proven=True), dict(frequency_measured=True),
                dict(physical_wcet_status="PASS"), dict(physical_wcet_proven=0), dict(frequency_measured=0),
                dict(header_hex="00"), dict(rows_hex=expected["rows_hex"][:-1]),
                dict(grouped=[]), dict(result="PARTIAL"), dict(count=63)]:
        rejects(lambda: trace.replay(expected | bad, 16_000_000))
        checks += 1
    rows[1][6] += 1
    rows[1][2] += 1
    summary = read()["grouped"][1]
    assert summary["redispatched"] == summary["crossed_tick"] == 1
    assert summary["one_dispatch_same_tick"]["count"] == 31
    print(f"PASS SSJ1 DWT wrap, dispatch distinction and {checks} rejections", flush=True)


def configuration(tmp):
    project = prepare.prepare("f407ve", "jobs", tmp)
    sysfile = project / "system.toml"
    base = sysfile.read_text()
    run("validate", project)
    # Isolate the sampler gate from the independent periodic-latency contract.
    config = base[:base.index("[kernel.latency]")] + base[base.index("[build]"):]
    changes = [
        ('mode = "Standard"', 'mode = "Protected"'),
        ("mpu = true", "mpu = false"), ("frame_ticks = 40", "frame_ticks = 0"),
        ("period_ticks = 40", "period_ticks = 0"),
        *[("[kernel]", "[kernel]\n" + key + " = true")
          for key in ("cycle_trace", "schedule_trace", "recovery", "tickless")]]
    for old, new in changes:
        assert old in config
        sysfile.write_text(config.replace(old, new, 1))
        run("validate", project, error="SS340")
    sysfile.write_text(base)
    run("cycles", project, "--adapter", "stlink", error="SS725")
    project = prepare.prepare("h743zi", "jobs", tmp)
    hw = project / "hardware.toml"
    base = hw.read_text()
    for option in ('ram_bank = "DTCM"', 'dcache = true'):
        hw.write_text(base + option + "\n")
        run("validate", project, error="SS340")
    hw.write_text(base)
    print("PASS 10 job trace configuration gates and adapter choice", flush=True)


def paired(tmp):
    board = "f407ve"
    projects = [prepare.prepare(board, name, tmp) for name in ("realtime", "jobs")]
    images = []
    for traced, project in enumerate(projects):
        result = run("build", project)
        assert result["image"] == "IMAGE_CONSISTENT"
        assert run("verify", project)["lean_theorems"] > 0
        folder = project / ".ss/build"
        image = json.loads((folder / "image.json").read_bytes())
        images.append(image)
        symbols = subprocess.check_output(["arm-none-eabi-nm", folder / "firmware.elf"])
        for s in (b"ss_arch_job_samples", b"ss_arch_job_pending"):
            assert (s in symbols) == bool(traced)
        if traced:
            area = image["job_trace"]
            assert area["format"] == "SSJ1" and area["bytes"] == trace.LENGTH
            assert area["pending_bytes"] == 88 and area["hardware_status"] == "UNKNOWN"
            plan = run("cycles", project, "--adapter", "cmsis-dap")
            assert plan["dry_run"] and plan["halts_temporarily"] and plan["elf"] == image["elf_sha256"]
            result = run("test", project)
            assert "RESULT 0 FAULTS 0" in result["simulation"]
            report = run("verify", project, "--simulation")
            assert report["simulation"]
            assert json.loads((project / ".ss/simulation/image.json").read_bytes())["job_trace"] is None
        else:
            assert image["job_trace"] is None
            run("cycles", project, "--adapter", "cmsis-dap", error="SS725")
    off, on = images
    assert off["applications"][0]["bin_sha256"] == on["applications"][0]["bin_sha256"]
    delta = on["ram"]["loaded_or_reserved"] - off["ram"]["loaded_or_reserved"]
    assert delta == trace.LENGTH + 88
    print(f"PASS same F407 user binary, {delta} B kernel RAM delta and simulation trim", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--matrix", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="ss-jobs-") as temp:
        check_decode()
        configuration(Path(temp))
        if args.matrix:
            paired(Path(temp))
