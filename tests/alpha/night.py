"""Explicit 3-board diagnostic trial. Dry run by default. No external device is accessed.

The CLI checks artifacts and targets before programming. One SWD session at a time,
independent loads on the three MCUs. A failed checkpoint cannot extend a session.
"""
import argparse
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import time
import alpha_support as c
from alpha_support import swd, require
import capture
import diagnostic as diag
import mix

FIELDS = ('magic commit failure rounds tick restarts faults budgets pulses log_overwrites worker_free '
          'supervisor_free start_late job_peak first_recovery last_recovery max_recovery finished '
          'count_hz counts_low counts_high syscall_peak missed generation kind app thread fault_generation '
          'fault_tick pc sp status address exception_return checksum end_commit').split()
BOARDS = ('h743zi', 'g474rc', 'f407ve')


def parse(words, hz):
    require(len(words) == len(FIELDS) and all(type(n) == int and 0 <= n < 1 << 32 for n in words), "width")
    r = dict(zip(FIELDS, words, strict=True))
    n = r["rounds"]
    require(r["magic"] == 0x53534d58 and r["failure"] == 0 and n >= 9 and
            n == r["commit"] == r["end_commit"], "open, failed or early publication")
    h = 2166136261
    for b in struct.pack("<32I", *words[2:-2]):
        h = ((h ^ b) * 16777619) & 0xffffffff
    require(h == r["checksum"], "checksum mismatch")
    require(r["restarts"] == n // 2 and r["faults"] == (n+2)//4 and r["budgets"] == n//4
            and r["pulses"] == r["generation"] == (n+1)//2 and r["log_overwrites"] == 10*n - 8
            and r["missed"] == 0, "lost recovery, log or heartbeat")
    frame = 40 * (n - 1)
    require(frame+20 <= r["tick"] <= r["finished"] < frame+40
            and r["tick"] - frame - 20 <= r["start_late"] < 20
            and r["finished"] - r["tick"] <= r["job_peak"] < 20 and r["count_hz"] == hz
            and r["counts_high"] * (1 << 32) + r["counts_low"] > 0,
            "window, budget or clock")
    require(min(r["worker_free"], r["supervisor_free"]) >= 512
            and max(r["worker_free"], r["supervisor_free"]) <= 8160
            and 0 < r["first_recovery"] <= r["max_recovery"] < 80
            and 0 < r["last_recovery"] <= r["max_recovery"], "stack or recovery")
    fault = n // 2
    require(r["fault_generation"] == fault and r["app"] == r["thread"] == 0 and
            r["fault_tick"] // 40 == 2 * fault - 1 and r["fault_tick"] % 40 < 20,
            "fault history is stale")
    if fault % 2:
        require(r["kind"] == 6 and r["status"] == 0x10000 and 0x08000000 <= r["pc"] < 0x08020000
                and r["exception_return"] == 0xfffffffd, "unexpected fault site")
    else:
        require(r["kind"] == 128 and r["status"] == 0, "missing budget stop")
    return r


def boot(board, words):
    p = diag.plan(board)
    require(len(words) == 42 and words[0] == p["magic"] and 1 <= words[1] <= 0xffffffff
            and words[2] == (words[1] ^ 0xffffffff) and words[1] == min(0xffffffff, words[5]+1)
            and not words[4] & (p["software"] | p["power"])
            and (not words[3] & p["power"] or words[1] == 1), "invalid reset record")
    if words[1] == 1:
        require(not any(words[6:]), "new epoch with stale data")
    return dict(number=words[1], flags=hex(words[3]), cleared=hex(words[4]), previous=words[6:])


def preflight(board, parent, serial, *, edges=False):
    path = parent / ("diag_" + board)
    sdk = path / "sdk"
    hw, system = c.config(path / "project")
    out, image, segments = diag.checked(path, board, edges=edges)
    for py in (c.ROOT / 'tests/hardware').glob('*.py'):
        require(c.digest(sdk / 'tests/hardware' / py.name) == c.digest(py), "different bench runner")
    require(set(p.name for p in (sdk / "tests/hardware").iterdir() if p.is_file()) ==
            {p.name for p in (c.ROOT / 'tests/hardware').glob('*.py')}, "unexpected bench code")
    model = c.prepare.BOARDS[board][0]
    require(serial and hw["mcu"] == model and hw["board"] == "SWD-PLL", "unapproved board")
    return dict(board=board, edges=edges, project=path / "project", sdk=sdk, probe=serial,
                test=system["name"], model=model, confirm=model + '@SWD-PLL', ranges=segments,
                code=image["elf_sha256"], config=image["configuration_sha256"], hz=mix.profile(board).counter,
                binding=diag.binding(out))


def command(ctx, execute=False):
    env = dict(os.environ, SSRTOS_SDK=str(ctx["sdk"]), SSRTOS_BENCH_ELF=ctx["code"])
    cmd = [env.get("SSRTOS_CLI", "ss"), "flash", str(ctx["project"]), "--adapter", "cmsis-dap",
           "--probe", ctx["probe"], "--confirm", ctx["confirm"], "--json"]
    if execute:
        cmd.append("--execute")
    p = subprocess.run(cmd, capture_output=True, env=env, timeout=245)
    if p.returncode:
        raise RuntimeError("firmware check or programming failed " +
                           (p.stdout+p.stderr).decode("utf8", "replace").replace(ctx["probe"], "<probe>")[:350])
    return json.loads(p.stdout)["data"]


def program(ctx):
    board, serial, model = ctx["board"], ctx["probe"], ctx["model"]
    plan = command(ctx)
    require(plan["dry_run"] and plan["board"] == ctx["confirm"] and
            plan["command"] == swd.program_command(serial, model), "unexpected flash plan")
    core = swd.confirm_core(serial, model)
    raw = command(ctx, True)
    require(not raw["dry_run"] and raw["status"] == 0, "no verified flash")
    p = json.loads(raw["output"])
    require(p.pop("probe") == serial and all(p[k] == v for k, v in core.items())
            and p["verified"] and p["rdp"] == "aa" and p["write_protection"] is False
            and p["board"] == ctx["confirm"] and p["model"] == model and p["elf"] == ctx["code"]
            and p["artifact"] == "PASS" and p["config"] == ctx["config"]
            and p["segments"] == [[hex(a), len(x)] for a, x in ctx["ranges"]], "flash mismatch " + board)
    return p


def stopped(ctx, flash, *, reset=False):
    """Stop once, read two copies, compare the image, then resume or explicitly reboot."""
    board, model, serial = ctx["board"], ctx["model"], ctx["probe"]
    core = swd.confirm_core(serial, model)
    require(all(flash[k] == v for k, v in core.items()), "different CPU")
    p = diag.plan(board)
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        lines = [*swd.identity(model), *c.dump_segments(ctx["ranges"], "part")]
        for i in (0, 1):
            lines += [f'dump_image job{i}.bin {p["supervisor"]:#x} 144',
                      f'dump_image reset{i}.bin {p["address"]:#x} 168']
        if ctx.get("edges"):
            import edges
            require(not reset, "edge capture never resets")
            for i in (0, 1):
                lines += [f"dump_image edge{i}.bin {edges.address(board):#x} {edges.SIZE}"]
        regs = (0xe000ed08, 0xe000ed28, 0xe000e014, 0xe000ed14, 0xe000ed2c, 0xe000ed34, 0xe000ed38)
        lines += ['echo [format "SS_REG %08x %08x %08x %08x %08x %08x %08x" ' +
                  " ".join(f"[ss_read {a:#x} 32]" for a in regs) + "]"]
        regs_pll = [a for a, _, _ in mix.profile(board).registers]
        lines += ['echo "SS_CLOCK ' + " ".join(f"[ss_read {a:#x} 32]" for a in regs_pll) + '"']
        if reset:
            # Never run an on-target checksum and then continue a sampled interval.
            # Only use this on a previously matched image immediately before reboot.
            verify = []
            for i, (a, _) in enumerate(ctx["ranges"]):
                (t / f"expected{i}.bin").write_bytes(ctx["ranges"][i][1])
                verify.append(f"verify_image expected{i}.bin {a:#x} bin")
            address = p["supervisor"]
            lines += [f"set commit [ss_read {address+4:#x} 32]",
                      f"set fault [ss_read {address+8:#x} 32]",
                      f"set end [ss_read {address+140:#x} 32]"]
            lines += ["if {$commit != 0 && $fault == 0 && $commit == $end} {" + "; ".join(verify) + "}"]
        commands = ["init", *swd.identity(model, core_only=True), "halt 3000",
                    "set err [catch {" + "\n".join(lines) + "} details]",
                    "if {$err} {resume; echo $details; shutdown error}",
                    ('if {$commit != 0 && $fault == 0 && $commit == $end} '
                     '{echo SS_RESET_SENT; reset run} else {resume}') if reset else "resume", "shutdown"]
        output = c.connection(serial, model, t, commands)
        c.verify_segments(t, ctx["ranges"], "part")
        live, = re.findall(r"(?m)^SS_LIVE (\w+) (\w+) (\d+)\s*$", output)
        require(live == (flash["cpuid"], flash["idcode"], str(flash["flash_kib_observed"])), "wrong board")
        reg, = re.findall(r"(?m)^SS_REG ([0-9a-fA-F ]+)\s*$", output)
        vtor, cfsr, load, ccr, hfsr, mmfar, bfar = [int(k, 16) for k in reg.split()]
        rates, = re.findall(r"(?m)^SS_CLOCK ([0-9a-fA-Fx ]+)\s*$", output)
        clocks = {hex(a): hex(int(v, 0)) for a, v in zip(regs_pll, rates.split(), strict=True)}
        for name in ("job", "reset"):
            require((t / (name+"0.bin")).read_bytes() == (t / (name+"1.bin")).read_bytes(), "halted copies")
        more = {}
        if ctx.get("edges"):
            raw = (t / "edge0.bin").read_bytes()
            require(len(raw) == edges.SIZE and raw == (t / "edge1.bin").read_bytes(), "different timing records")
            more["edge"] = capture.words(raw)
        return dict(**more, utc=c.now(), job=capture.words((t / 'job0.bin').read_bytes()),
                    ledger=capture.words((t / 'reset0.bin').read_bytes()),
                    matched_elf=True, clocks=clocks, cfsr=cfsr, hfsr=hfsr, mmfar=mmfar, bfar=bfar,
                    systick_load=load, vtor=hex(vtor), ccr=hex(ccr), copies=2, commanded_reset=bool(re.search(r"(?m)^SS_RESET_SENT\s*$", output)))


def live(ctx):
    """Read-only heartbeats. No periodic stops, device resets or memory writes."""
    model = ctx["model"]
    p = diag.plan(ctx["board"])
    number = f'[read_memory {p["address"]:#x} 32 3]'
    job = f'[read_memory {p["supervisor"]:#x} 32 36]'
    command = ["init", *swd.identity(model, core_only=True),
               "for {set i 0} {$i < 64} {incr i} {",
               'echo "SS_CHECK ' + number + " " + job + '"', "sleep 5", "}", "shutdown"]
    with tempfile.TemporaryDirectory() as tmp:
        output = c.connection(ctx["probe"], model, Path(tmp), command, timeout=20)
    packets = [[int(n, 0) for n in text.split()] for text in
               re.findall(r"(?m)^SS_CHECK ([0-9a-fA-Fx ]+)\s*$", output)]
    require(len(packets) == 64, "raw group size")
    good, bad = [], []
    for packet in packets:
        try:
            require(len(packet) == 39 and packet[0] == p["magic"] and packet[1] > 0 and
                    packet[2] == packet[1] ^ 0xffffffff, "count or count complement")
            parse(packet[3:], ctx["hz"])
            good.append(packet)
        except ValueError:
            bad.append(packet)
    # Do not count one decodable frame as continuity. Preserve the first
    # rejected sample, counts and a digest of the entire ordered group.
    row = dict(utc=c.now(), valid=len(good), rejected=len(bad), digest=c.identity(packets))
    if bad:
        row["example_rejected"] = bad[0]
    if good:
        row.update(first=good[0], last=good[-1])
        row["regression"] = any(a[1] != b[1] or a[6] > b[6] or (a[6] == b[6] and a != b)
                                for a, b in zip(good, good[1:]))
    return row


def validate_stop(board, state):
    hz = mix.profile(board).counter
    mix.profile(board).check(state['clocks'])
    require(state["matched_elf"] and state["copies"] == 2 and state["systick_load"] == mix.profile(board).cpu//500-1
            and state["vtor"] == "0x8000000" and not state["cfsr"] and not state["hfsr"]
            and int(state["ccr"], 16) & 0x30000 == 0, "diagnostic CPU state")
    boot(board, state["ledger"])
    return parse(state["job"], hz)


def check_interval(board, start, samples, finish, seconds):
    a, b = validate_stop(board, start), validate_stop(board, finish)
    prior, later = boot(board, start["ledger"]), boot(board, finish["ledger"])
    require(not finish["commanded_reset"] and (start["commanded_reset"] or b["rounds"] > a["rounds"]), "bounds")
    if start["commanded_reset"]:
        require(prior["number"] != 0xffffffff and prior["number"] + 1 == later["number"]
                and start["job"] == later["previous"]
                and int(later["flags"], 16) & diag.plan(board)["software"],
                "unconfirmed reset or lost previous report")
        n, count = 0, 0
    else:
        require(start["ledger"] == finish["ledger"], "reset detected")
        n, count = a["rounds"], a["counts_low"] + (a["counts_high"] << 32)
    require(samples and seconds >= 30, "empty monitoring interval")
    hz = mix.profile(board).counter
    for row in samples:
        require("error" not in row and row["valid"] >= 2 and row["valid"] + row["rejected"] == 64
                and not row["regression"] and c.replay.digest(row["digest"]), "telemetry gap")
        for k in ("first", "last"):
            packet = row[k]
            require(packet[:3] == finish["ledger"][:3], "unplanned restart")
            r = parse(packet[3:], hz)
            billing = r["counts_low"] + (r["counts_high"] << 32)
            require(r["rounds"] >= n and billing >= count, "regression")
            n, count = r["rounds"], billing
    require(b["rounds"] >= n and b["counts_low"] + (b["counts_high"] << 32) >= count, "final regression")
    base = 0 if start["commanded_reset"] else a["rounds"]
    require((b["rounds"] - base)*40 >= (seconds - 1)*500, "insufficient progress")
    return b


def write_event(path, event):
    with path.open("a", encoding="utf8", newline="\n") as f:
        f.write(json.dumps(event, separators=(',', ':'), sort_keys=True) + "\n")
        f.flush()
        os.fsync(f.fileno())


def take_checkpoint(ctx, flash, path, reset=False):
    # Do not repeat a commanded reset. Retain any open publication first.
    for attempt in range(6):
        state = stopped(ctx, flash, reset=reset)
        write_event(path, dict(phase="halt", board=ctx["board"], sample=state))
        if state["commanded_reset"]:
            validate_stop(ctx["board"], state)
            return state
        if state["job"][2]:
            raise ValueError("firmware failure " + str(state["job"][2]))
        if state["job"][1] != 0 and state["job"][1] == state["job"][-1]:
            require(not reset, "unconfirmed reset command")
            validate_stop(ctx["board"], state)
            return state
        time.sleep(.013 + .007*attempt)
    raise ValueError("no complete halted publication")


def run(parent, probes, output, seconds, period, reset):
    require(set(probes) == set(BOARDS) and len(set(probes.values())) == len(BOARDS),
            "three distinct CMSIS-DAP serials required")
    require(30 <= seconds <= 43200 and 5 <= period <= min(300, seconds//2), "trial duration")
    output.mkdir(parents=True, exist_ok=False)
    events = output / "events.jsonl"
    jobs = {b: preflight(b, parent, probes[b]) for b in BOARDS}
    for b, ctx in jobs.items():
        expected = swd.DEVICES[ctx["model"]]
        core = swd.confirm_core(ctx["probe"], ctx["model"])
        require(int(core["cpuid"], 16) >> 4 & 0xfff == expected.part and
                int(core["idcode"], 16) & 0xfff == expected.device, "probe mapping")
    programs, start, samples, finish, previous = {}, {}, {}, {}, {}
    for b, ctx in jobs.items():
        programs[b] = program(ctx)
        diag.check_binding(b, ctx["binding"], programs[b])
        write_event(events, dict(phase="program", board=b, sample=programs[b]))
        print("verified", b, ctx["code"][:12], flush=True)
    time.sleep(2.2)
    for b, ctx in jobs.items():
        # The diagnostic restart is separate from the timed interval.
        if reset:
            take_checkpoint(ctx, programs[b], events)
            before = take_checkpoint(ctx, programs[b], events, True)
            time.sleep(2.1)
        start[b] = take_checkpoint(ctx, programs[b], events)
        if reset:
            later = boot(b, start[b]["ledger"])
            require(before["ledger"][1] + 1 == later["number"] and before["job"] == later["previous"]
                    and start[b]["ledger"][3] & diag.plan(b)["software"], "reset demonstration")
            previous[b] = before
            c.write_new(output / (b + "-before.json"), before)
        samples[b] = []
        print("started", b, start[b]["job"][3], start[b]["ledger"][:6], flush=True)
    begin = time.monotonic()
    deadline = begin + seconds
    seq = 0
    while time.monotonic() < deadline:
        for b, ctx in jobs.items():
            try:
                point = live(ctx)
            except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as err:
                point = dict(error=type(err).__name__, utc=c.now())
            point.update(elapsed_ms=round((time.monotonic()-begin)*1000), index=seq)
            samples[b].append(point)
            write_event(events, dict(phase="live", board=b, sample=point))
            print("sample", b, seq, point.get("valid",0), point.get("last",[None]*7)[6], flush=True)
        seq += 1
        time.sleep(max(0, min(begin+seq*period, deadline) - time.monotonic()))
    elapsed = time.monotonic() - begin
    for b, ctx in jobs.items():
        try:
            finish[b] = take_checkpoint(ctx, programs[b], events)
            r = check_interval(b, start[b], samples[b], finish[b], seconds)
            print("PASS", b, r["rounds"], r["restarts"], flush=True)
        except Exception as err:
            print("UNKNOWN", b, str(err).replace(ctx["probe"], "<probe>")[:180], flush=True)
    data = dict(schema="ssrtos-monitor-1", before=previous,
                bindings={k: ctx["binding"] for k, ctx in jobs.items()},
                seconds=seconds, elapsed_ms=int(elapsed*1000), period=period,
                programs=programs, start=start, samples=samples, finish=finish)
    c.write_new(output / "interval.json", data)
    validate(data)


def validate(data):
    seconds, period = data["seconds"], data["period"]
    require(type(seconds) is int and type(period) is int and
            30 <= seconds <= 43200 and 5 <= period <= min(300, seconds//2), "invalid interval")
    require(data["schema"] == "ssrtos-monitor-1" and
            all(set(data[k]) == set(BOARDS) for k in ("programs", "bindings", "finish", "samples", "start"))
            and set(data["before"]) in (set(), set(BOARDS))
            and 1000 * seconds <= data["elapsed_ms"] < 1000 * (seconds + period), "not a whole interval")
    n = (seconds + period - 1) // period
    for board in BOARDS:
        program = data["programs"][board]
        diag.check_binding(board, data["bindings"][board], program)
        start, final = data["start"][board], data["finish"][board]
        require(not start["commanded_reset"], "restart inside interval")
        if data["before"]:
            before = data["before"][board]
            validate_stop(board, before)
            require(before["commanded_reset"] and before["ledger"][1] + 1 == start["ledger"][1]
                    and before["job"] == boot(board, start["ledger"])["previous"]
                    and start["ledger"][3] & diag.plan(board)["software"]
                    and c.replay.utc(program["observed_utc"]) <= c.replay.utc(before["utc"])
                    < c.replay.utc(start["utc"]), "lost reset or retained context")
        points = data["samples"][board]
        require(len(points) == n and all(row["index"] == i and
                0 <= row["elapsed_ms"] - i * period * 1000 < period * 1000
                for i, row in enumerate(points)), "missing or late checkpoint")
        check_interval(board, start, points, final, seconds)
        times = [c.replay.utc(item["utc"]) for item in [start, *points, final]]
        require(c.replay.utc(program["observed_utc"]) <= times[0] and
                all(a < b for a, b in zip(times, times[1:])) and
                (times[-1] - times[0]).total_seconds() >= seconds-1, "inconsistent time order")
        require(all(0 <= r["rejected"] <= 62 and r["first"][6] < r["last"][6] and
                    (r["rejected"] > 0) == ("example_rejected" in r) for r in points),
                "single publication or missing rejection")
        for prev, now in zip(points, points[1:]):
            delta = now["elapsed_ms"] - prev["elapsed_ms"]
            advance = 80 * (now["last"][6] - prev["last"][6])
            # A trial criterion for this 80 ms frame, not an oscillator bound.
            require(delta > 0 and advance > 0 and abs(advance - delta) <= 1500 + delta // 20,
                    "insufficient progress between valid packets")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--parent", type=Path, default=Path("target/alpha"))
    parser.add_argument("--targets", type=Path, help="private JSON mapping each board to its CMSIS-DAP serial")
    parser.add_argument("--output", type=Path, help="new diagnostic results directory")
    parser.add_argument("--seconds", type=int, default=120)
    parser.add_argument("--period", type=int, default=20)
    parser.add_argument("--prove-reboot", action="store_true", help="one commanded soft reset per target BEFORE the trial")
    parser.add_argument("--program-and-run", action="store_true", help="overwrite verified internal test ranges only")
    parser.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.replay:
        require(not args.program_and_run, "replay is offline")
        validate(c.read(args.replay))
        print("PASS recorded interval")
    elif args.program_and_run:
        require(args.targets and args.output, "need private board mapping and new output directory")
        run(args.parent.resolve(), c.read(args.targets), args.output.resolve(), args.seconds,
            args.period, args.prove_reboot)
    else:
        print("Plan only", BOARDS, args.seconds, "s every", args.period,
              "s. Prepare diag_BOARD using diagnostic.py. No probe accessed.")
