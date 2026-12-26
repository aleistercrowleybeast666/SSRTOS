"""Per-instance diagnostics. Dry run by default. External CAN requires --can-pair.

A failed site never changes the time base or verdict of another instance.
"""
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
import bench_sites as sites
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
import port_inputs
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


def preflight(board, parent, serial, *, edges=False, duplex=None, ports=False):
    path = parent / ("diag_" + (duplex or board))
    sdk = path / "sdk"
    hw, system = c.config(path / "project")
    out, image, segments = diag.checked(path, board, edges=edges, duplex=duplex, ports=ports)
    for py in (c.ROOT / 'tests/hardware').glob('*.py'):
        require(c.digest(sdk / 'tests/hardware' / py.name) == c.digest(py), "different bench runner")
    require(set(p.name for p in (sdk / "tests/hardware").iterdir() if p.is_file()) ==
            {p.name for p in (c.ROOT / 'tests/hardware').glob('*.py')}, "unexpected bench code")
    model = c.prepare.BOARDS[board][0]
    require(serial and hw["mcu"] == model and hw["board"] == "SWD-PLL", "unapproved board")
    return dict(board=board, edges=edges, duplex=duplex, ports=ports, project=path / "project", sdk=sdk, probe=serial,
                test=system["name"], model=model, confirm=model + '@SWD-PLL', ranges=segments,
                code=image["elf_sha256"], config=image["configuration_sha256"], hz=mix.profile(board).counter,
                binding=diag.binding(out))


def command(ctx, execute=False):
    if ctx.get("ports"):
        port_inputs.check_host()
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
    core = sites.confirm_core(ctx) if "uid" in ctx else swd.confirm_core(serial, model)
    require(all(flash[k] == v for k, v in core.items()), "different CPU")
    p = diag.plan(board)
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        guard = sites.guards(ctx) if "uid" in ctx else []
        lines = [*swd.identity(model), *guard, *c.dump_segments(ctx["ranges"], "part")]
        for i in (0, 1):
            lines += [f'dump_image job{i}.bin {p["supervisor"]:#x} 144',
                      f'dump_image reset{i}.bin {p["address"]:#x} 168']
        if ctx.get("duplex"):
            for i in (0, 1):
                lines += [f'dump_image bus{i}.bin {p["supervisor"] + 144:#x} 72']
            lines += ['echo [format "SS_BXCAN %08x %08x" [ss_read 0x4000641c 32] [ss_read 0x40006418 32]]']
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
            # Compare the just-read images inside the host debugger. A target
            # checksum routine can otherwise stall while a protected app is
            # halted. Python rechecks these same bytes after the session.
            lines.append("proc ss_same {a b n} {set f [open $a rb]; set x [read $f]; close $f; "
                         "set f [open $b rb]; set y [read $f]; close $f; "
                         "return [expr {[string length $x] == $n && [string equal $x $y]}]}")
            verify = []
            for i, (_, expected) in enumerate(ctx["ranges"]):
                (t / f"expected{i}.bin").write_bytes(expected)
                verify.append(swd.require(f"[ss_same part{i}.bin expected{i}.bin {len(expected)}]",
                                          "firmware readback mismatch"))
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
        output = sites.connection(ctx, t, commands) if "uid" in ctx else c.connection(serial, model, t, commands)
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
        if ctx.get("duplex"):
            raw = (t / "bus0.bin").read_bytes()
            require(len(raw) == 72 and raw == (t / "bus1.bin").read_bytes(), "different CAN counters")
            more["duplex"] = capture.words(raw)
            (timing, errors), = re.findall(r"(?m)^SS_BXCAN (\w+) (\w+)\s*$", output)
            more.update(can_btr=int(timing, 16), can_esr=int(errors, 16))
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
               'echo "SS_CHECK ' + number + " " + job + '"', "sleep 13", "}", "shutdown"]
    with tempfile.TemporaryDirectory() as tmp:
        if ctx.get("duplex"):
            command.insert(-3, f'echo "CAN_CHECK [read_memory {p["supervisor"]+144:#x} 32 18]"')
        if "uid" in ctx:
            base = sites.UID_BASE[ctx["board"]]
            command.insert(-4, f'echo "UNIT [read_memory {base:#x} 32 3]"')
            output = sites.connection(ctx, Path(tmp), command, timeout=20)
            ids = [tuple(int(x, 0) for x in line.split()) for line in
                   re.findall(r"(?m)^UNIT ([0-9a-fA-Fx ]+)\s*$", output)]
            require(len(ids) == 64 and ids.count(ctx["uid"]) >= 2, "probe binding unavailable")
        else:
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
    if "uid" in ctx:
        row["unit_matches"] = ids.count(ctx["uid"])
    if ctx.get("duplex"):
        import duplex_can
        bus = [[int(n, 0) for n in line.split()] for line in
               re.findall(r"(?m)^CAN_CHECK ([0-9a-fA-Fx ]+)\s*$", output)]
        row["can"] = duplex_can.group(bus)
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


def check_interval(board, start, samples, finish, seconds, *, field_clock=False):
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
    if field_clock:
        # Only the separately reported 12 h port replay uses the dual-ended
        # HSI screening bands from docs/acceptance/FIELD_REVIEW.md.
        require(seconds == 43200 and not start["commanded_reset"], "wrong field interval")
        review_clock(board, (b["rounds"] - base)*80, seconds*1000)
        first, last = samples[0], samples[-1]
        review_clock(board, (last["last"][6] - first["last"][6])*80,
                     last["elapsed_ms"] - first["elapsed_ms"])
    else:
        require((b["rounds"] - base)*40 >= (seconds - 1)*500, "insufficient progress")
    return b


def review_clock(board, rendered_ms, observed_ms):
    # Relative deviation at most 1/100 (F407) or 3/640 (H743).
    require(board in ("f407ve", "h743zi") and observed_ms > 0 and rendered_ms > 0,
            "unsupported elapsed time")
    numerator, denominator = (1, 100) if board == "f407ve" else (3, 640)
    require(abs(rendered_ms - observed_ms)*denominator <= observed_ms*numerator,
            "outside field comparison band")


def write_event(path, event):
    with path.open("a", encoding="utf8", newline="\n") as f:
        f.write(json.dumps(event, separators=(',', ':'), sort_keys=True) + "\n")
        f.flush()
        os.fsync(f.fileno())


def take_checkpoint(ctx, flash, path, reset=False):
    # Do not repeat a commanded reset. Retain any open publication first.
    for attempt in range(6):
        state = stopped(ctx, flash, reset=reset)
        write_event(path, dict(phase="halt", board=ctx.get("instance", ctx["board"]), sample=state))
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


def select_instances(mapping, select=None):
    checked = sites.validate(mapping)
    labels = list(checked) if select is None else select
    require(labels and len(set(labels)) == len(labels) and all(k in checked for k in labels),
            "unknown or repeated board instance")
    require(not any(re.fullmatch(r"(?:con|prn|aux|nul|com\d|lpt\d)", k, re.I) for k in labels),
            "reserved directory")
    return {k: checked[k] for k in labels}


def installed(ctx, receipt):
    """Check an earlier verified program operation; never write in this mode.

    The first halt must still read back every ELF segment and the bound UID.
    Only accept public program fields; the private mapping stays out of logs.
    """
    fields = ("board", "model", "cpuid", "idcode", "flash_kib_observed", "rdp",
              "write_protection", "elf", "verified", "status", "lean_theorems",
              "artifact", "mode", "config", "segments", "observed_utc")
    flash = {k: receipt[k] for k in fields}
    diag.check_binding(ctx["board"], ctx["binding"], flash, duplex=ctx.get("duplex"), ports=ctx.get("ports", False))
    require(receipt.get("instance") == ctx["instance"] and
            c.replay.utc(flash["observed_utc"]) <= c.replay.utc(c.now()), "different earlier program")
    return dict(flash, checked_in_place=True)


def run_instance(parent, label, item, output, seconds, period, reset, lock, duplex=None, receipt=None, ports=False):
    """One ledger, monotonic clock, append-only journal and terminal verdict per MCU."""
    output.mkdir(exist_ok=False)
    events = output / "events.jsonl"
    b = item["profile"]
    phase = "verify"
    try:
        # Verification may touch the build directory. Only serialize users of the
        # same image, not live capture, time bases or the other MCU families.
        with lock:
            ctx = sites.bind(preflight(b, parent, item["probe"], duplex=duplex, ports=ports), label, item)
            sites.check_live(ctx)
            phase = "program" if receipt is None else "installed"
            flash = sites.program(ctx) if receipt is None else installed(ctx, receipt)
            diag.check_binding(b, ctx["binding"], flash, duplex=duplex, ports=ports)
            flash["instance"] = label
            write_event(events, dict(phase=phase, board=label, sample=flash))
        print("verified", label, ctx["code"][:12], flush=True)
        time.sleep(2.2)
        previous = {}
        phase = "baseline"
        if reset:
            take_checkpoint(ctx, flash, events)
            phase = "reset"
            previous[b] = take_checkpoint(ctx, flash, events, True)
            time.sleep(2.1)
        phase = "start"
        start = take_checkpoint(ctx, flash, events)
        if reset:
            later = boot(b, start["ledger"])
            before = previous[b]
            require(before["ledger"][1] + 1 == later["number"] and before["job"] == later["previous"]
                    and start["ledger"][3] & diag.plan(b)["software"], "reset demonstration")
        print("started", label, start["utc"], start["job"][3], start["ledger"][:6], flush=True)
        phase = "observe"
        begin = time.monotonic()
        samples = []
        for seq in range((seconds + period - 1) // period):
            due = begin + seq * period
            time.sleep(max(0, due - time.monotonic()))
            try:
                point = live(ctx)
            except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as err:
                point = dict(error=type(err).__name__, utc=c.now())
            point.update(elapsed_ms=round((time.monotonic()-begin)*1000), index=seq)
            samples.append(point)
            write_event(events, dict(phase="live", board=label, sample=point))
            print("sample", label, seq, point.get("valid", 0), point.get("last", [None]*7)[6], flush=True)
        time.sleep(max(0, begin + seconds - time.monotonic()))
        elapsed_ms = int((time.monotonic() - begin)*1000)
        phase = "finish"
        finish = take_checkpoint(ctx, flash, events)
        data = dict(schema="ssrtos-monitor-2", profile=b, instance=label, before=previous,
                    bindings={b: ctx["binding"]}, seconds=seconds, elapsed_ms=elapsed_ms, period=period,
                    programs={b: flash}, start={b: start}, samples={b: samples}, finish={b: finish})
        if ports:
            data.update(schema=port_inputs.SCHEMA, source=port_inputs.PIN)
        if duplex:
            data["duplex"] = duplex
        c.write_new(output / "interval.json", data)
        phase = "replay"
        validate(data)
        job = validate_stop(b, finish)
        print("PASS", label, job["rounds"], job["restarts"], flush=True)
        write_event(events, dict(phase="complete", board=label, result="PASS", utc=c.now()))
        return True
    except Exception as err:
        # No raw transport output (probe identifiers). A halted failure is kept
        # in its own event; an absent observation is never called a CPU fault.
        reason = type(err).__name__
        if isinstance(err, RuntimeError) and str(err) in (
                "check interrupted program before retry", "identity, probe or programming check failed",
                "live identification unavailable", "capture failed, inspect probe and resume state"):
            reason = str(err)
        if isinstance(err, RuntimeError) and str(err).startswith("firmware check or programming failed"):
            reason = "CLI dry run refused"
        if isinstance(err, ValueError) and re.fullmatch(r"[a-zA-Z ]{3,65}|firmware failure \d+", str(err)):
            reason = str(err)
        write_event(events, dict(phase=phase, board=label, error=reason, utc=c.now()))
        print("UNKNOWN", label, phase, reason, flush=True)
        return False


def run(parent, probes, output, seconds, period, reset, select=None, can_pair=False, receipt=None, ports=False,
        prior_sites=None):
    jobs = select_instances(probes, select)
    require(receipt is None or (len(jobs) == 1 and not reset and not can_pair),
            "monitor one installed CPU diagnostic without commanded reset")
    if prior_sites is not None:
        require(ports and not reset and not can_pair and receipt is None
                and set(prior_sites) == set(jobs) and all(isinstance(prior_sites[k], dict)
                    and prior_sites[k].get("instance") == k for k in jobs),
                "missing or mismatched installation for observation")
    external = set()
    if can_pair:
        import duplex_can
        external = set(duplex_can.ROLES)
        require(external <= set(jobs) and all(jobs[k]["profile"] == "f407ve" for k in external),
                "CAN requires F4-A and F4-B")
    require(30 <= seconds <= 43200 and 5 <= period <= min(300, seconds//2), "trial duration")
    output.mkdir(parents=True, exist_ok=False)
    locks = {b: Lock() for b in BOARDS}
    awake = None
    if os.name == "nt":
        import ctypes
        awake = ctypes.windll.kernel32.SetThreadExecutionState
        require(awake(0x80000001), "unable to keep monitoring host awake")
    try:
        with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
            tasks = {label: pool.submit(run_instance, parent, label, item, output / label,
                                         seconds, period, reset, locks[item["profile"]],
                                         label if label in external else None,
                                          prior_sites[label] if prior_sites is not None else receipt, ports)
                     for label, item in jobs.items()}
            passed = {label: task.result() for label, task in tasks.items()}
        require(all(passed.values()), "one or more intervals incomplete, inspect per-board journals")
    finally:
        if awake:
            awake(0x80000000)


def validate(data, *, field_clock=False):
    seconds, period = data["seconds"], data["period"]
    require(type(seconds) is int and type(period) is int and
            30 <= seconds <= 43200 and 5 <= period <= min(300, seconds//2), "invalid interval")
    duplex = data.get("duplex")
    ports = data["schema"] == port_inputs.SCHEMA
    require(not field_clock or (ports and seconds == 43200 and period == 300),
            "field review requires the complete port run")
    if ports:
        require(data.get("source") == port_inputs.PIN, "wrong port diagnostic inputs")
    if ports or data["schema"] == "ssrtos-monitor-2":
        require(duplex is None or duplex == data["instance"], "wrong CAN role")
        require(data["profile"] in sites.UID_BASE and sites.LABEL.fullmatch(data["instance"]),
                "unknown monitor profile or instance")
        boards = (data["profile"],)
    else:
        require(data["schema"] == "ssrtos-monitor-1" and duplex is None, "unknown schema")
        boards = BOARDS
    require(all(set(data[k]) == set(boards) for k in ("programs", "bindings", "finish", "samples", "start"))
            and set(data["before"]) in (set(), set(boards))
            and 1000 * seconds <= data["elapsed_ms"] < 1000 * (seconds + period), "not a whole interval")
    n = (seconds + period - 1) // period
    for board in boards:
        program = data["programs"][board]
        diag.check_binding(board, data["bindings"][board], program, duplex=duplex,
                           archived=data["schema"] == "ssrtos-monitor-1", ports=ports)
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
        if ports or data["schema"] == "ssrtos-monitor-2":
            require(program["instance"] == data["instance"], "wrong site")
            require(all(2 <= row.get("unit_matches", 0) <= 64 for row in points), "identity observation gap")
        require(len(points) == n and all(row["index"] == i and
                0 <= row["elapsed_ms"] - i * period * 1000 < period * 1000
                for i, row in enumerate(points)), "missing or late checkpoint")
        check_interval(board, start, points, final, seconds, field_clock=field_clock)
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
    parser.add_argument("--port-sdk", action="store_true", help="use the separately pinned post-Alpha diagnostic build")
    parser.add_argument("--parent", type=Path, default=Path("target/alpha"))
    parser.add_argument("--targets", type=Path, help="private JSON mapping names to profile, probe and uid")
    parser.add_argument("--select", nargs="+", help="only the named instances (default all declared)")
    parser.add_argument("--can-pair", action="store_true", help="use isolated external CAN on F4-A/B PB8/PB9")
    parser.add_argument("--output", type=Path, help="new diagnostic results directory")
    parser.add_argument("--seconds", type=int, default=120)
    parser.add_argument("--period", type=int, default=20)
    parser.add_argument("--prove-reboot", action="store_true", help="one commanded soft reset per target BEFORE the trial")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--program-and-run", action="store_true", help="overwrite verified internal test ranges only")
    action.add_argument("--observe-installed", type=Path, help="verify one previously programmed diagnostic in place using its program receipt")
    action.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.replay:
        require(not args.program_and_run, "replay is offline")
        data = c.read(args.replay)
        require(not args.port_sdk or data.get("schema") == port_inputs.SCHEMA, "not a port interval")
        validate(data)
        print("PASS recorded interval")
    elif args.program_and_run or args.observe_installed:
        require(args.targets and args.output, "need private board mapping and new output directory")
        run(args.parent.resolve(), c.read(args.targets), args.output.resolve(), args.seconds,
            args.period, args.prove_reboot, args.select, args.can_pair,
            c.read(args.observe_installed) if args.observe_installed else None, ports=args.port_sdk)
    else:
        print("Plan only", args.select or tuple(sites.UID_BASE), args.seconds, "s every", args.period,
              "s. Prepare diag_BOARD using diagnostic.py. No probe accessed.")
