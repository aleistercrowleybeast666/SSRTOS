"""Bind each isolated bench instance to a private probe + silicon UID pair.

This adapter narrows the CLI dry run with a second, in-session UID check
immediately before erase. Never save OpenOCD output, UID, card bytes or probe
identifiers in an evidence record. Only preflighted ELF bytes are staged.
"""
from pathlib import Path
import re
import subprocess
import tempfile
from threading import Lock

import alpha_support as c
from alpha_support import require, swd

# The Windows CMSIS-DAP backend may enumerate other probes while opening
# one handle. Serialize transport calls, not builds or monitoring intervals.
TRANSPORT = Lock()

UID_BASE = {"f407ve": 0x1fff7a10, "h743zi": 0x1ff1e800}
LABEL = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,15}\Z")


def validate(mapping):
    require(isinstance(mapping, dict) and 1 <= len(mapping) <= 16, "empty or oversized board selection")
    ids, probes, labels = set(), set(), set()
    for label, row in mapping.items():
        require(isinstance(label, str) and LABEL.fullmatch(label) and label.lower() not in labels
                and isinstance(row, dict) and set(row) in ({"probe", "uid", "profile"}, {"probe", "uid", "profile", "khz"})
                and type(row.get("khz", 200)) is int and row.get("khz", 200) in (100, 200, 500)
                and row["profile"] in UID_BASE, "unsupported instance")
        p, chips = row["probe"], row["uid"]
        require(isinstance(p, str) and re.fullmatch("[A-Za-z0-9_-]{3,64}", p) and p.casefold() not in probes
                and type(chips) is list and len(chips) == 3 and all(type(v) == int and 0 <= v < 2**32 for v in chips)
                and len(set(chips)) > 1 and tuple(chips) not in ids, "missing or reused probe or UID")
        ids.add(tuple(chips))
        probes.add(p.casefold())
        labels.add(label.lower())
    return mapping


def bind(ctx, label, item):
    validate({label: item})
    require(ctx["board"] == item["profile"] and ctx["model"] == c.prepare.BOARDS[item["profile"]][0],
            "image and board declarations differ")
    return dict(ctx, probe=item["probe"], uid=tuple(item["uid"]), instance=label, khz=item.get("khz"))


def transport(ctx, command):
    """Only reduce an explicitly selected adapter rate. Never alter a target command."""
    speed = ctx.get("khz")
    if speed is None:
        return command
    require(type(speed) is int and speed in (100, 200, 500), "unreviewed SWD rate")
    return [f"adapter speed {speed}" if v in ("adapter speed 500", "adapter speed 1000") else v for v in command]


def connection(ctx, folder, lines, *, timeout=90):
    (folder / "read.cfg").write_text("\n".join(lines)+"\n", "ascii", newline="\n")
    cmd = swd.interface(ctx["probe"]) + ["-f", f"target/{swd.DEVICES[ctx['model']].target}.cfg",
               "-c", "reset_config none", "-c", "adapter speed 1000", "-f", "read.cfg"]
    with TRANSPORT:
        return swd.invoke(transport(ctx, cmd), cwd=folder, timeout=timeout, retry_examine=True)


def guards(ctx):
    base = UID_BASE[ctx["board"]]
    require(len(ctx["uid"]) == 3, "missing UID binding")
    return [swd.require(f"[ss_read {base + i*4:#x} 32] == {value:#x}", "different test unit")
            for i, value in enumerate(ctx["uid"])]


def check_live(ctx):
    """Read repeatedly without halting. Reject other plausible UIDs and sleep aliases."""
    dev, model = ctx["probe"], ctx["model"]
    addr = UID_BASE[ctx["board"]]
    code = ["for {set i 0} {$i < 64} {incr i} {",
            f'echo "UNIT [read_memory {addr:#x} 32 3]"', "sleep 13", "}"]
    cmd = swd.memory_command(dev, model, code, core_only=True)
    try:
        with TRANSPORT:
            log = swd.invoke(transport(ctx, cmd), timeout=15, retry_examine=True)
    except (RuntimeError, subprocess.SubprocessError, OSError):
        raise RuntimeError("live identification unavailable") from None
    hits = [tuple(int(v, 0) for v in line.split()) for line in
            re.findall(r"(?m)^UNIT ([0-9a-fA-Fx ]+)\s*$", log)]
    require(len(hits) == 64 and hits.count(ctx["uid"]) >= 2, "live identity not confirmed")


def narrow(plan, ctx):
    original = swd.program_command(ctx["probe"], ctx["model"])
    require(plan["dry_run"] and plan["board"] == ctx["confirm"] and plan["command"] == original,
            "unexpected plan")
    code = original[-1]
    erase = "flash write_image erase firmware.elf"
    require(code.count(erase) == 1 and code.index("reset halt") < code.index(erase), "no halted write gate")
    guard = "; ".join(guards(ctx))
    if ctx.get("khz") == 200 and ctx["board"] == "f407ve":
        # 200 kHz is the diagnostic PIO profile. At 100 kHz retain
        # OpenOCD's usual RAM loader to limit transfer duration.
        code = "stm32f4x.cpu configure -work-area-size 0; " + code
    return [*original[:-1], code.replace(erase, f"{guard}; echo SS_BOUND; {erase}")]


def inspect(ctx):
    from night import command
    command_line = narrow(command(ctx), ctx)
    folder = ctx["project"] / ".ss/build"
    image, report = (c.read(folder / f"{name}.json") for name in ("image", "report"))
    raw = (folder / "firmware.elf").read_bytes()
    require(c.physical.sha256(raw).hexdigest() == ctx["code"] == image["elf_sha256"]
            and image["outcome"] == "IMAGE_CONSISTENT" and not image["simulation"]
            and image["configuration_sha256"] == ctx["config"] and report["verification"]["status"] == "PASS"
            and report["status"] == image["mode"].upper() and
            swd.flash_ranges(raw, ctx["model"], 131072) == ctx["ranges"], "invalid or changed artifact")
    proofs = (report.get("lean") or {}).get("theorems")
    require(image["mode"] in ("Standard", "Protected") and
            (image["mode"] == "Standard" or type(proofs) is int and proofs > 0), "proofs missing")
    check_live(ctx)
    return command_line, raw, report


def confirm_core(ctx):
    """Read only, including at the configured slow clock before the halted guard."""
    with TRANSPORT:
        if ctx.get("khz") is None:
            return swd.confirm_core(ctx["probe"], ctx["model"])
        cmd = swd.memory_command(ctx["probe"], ctx["model"], core_only=True)
        log = swd.invoke(transport(ctx, cmd))
    found = re.findall(r"(?m)^SS_CORE ([0-9a-fA-F]+) ([0-9a-fA-F]+)\s*$", log)
    require(len(found) == 1, "missing or ambiguous core identification")
    return dict(cpuid=found[0][0], idcode=found[0][1])


def program(ctx):
    cmd, raw, report = inspect(ctx)
    model = ctx["model"]
    with tempfile.TemporaryDirectory() as tmp:
        staged = Path(tmp) / "firmware.elf"
        staged.write_bytes(raw)
        require(c.digest(staged) == ctx["code"], "staging mismatch")
        try:
            core = confirm_core(ctx)
            with TRANSPORT:
                log = swd.invoke(transport(ctx, cmd), cwd=tmp, timeout=120, retry_examine=model == "STM32H743ZIT6")
        except (RuntimeError, subprocess.SubprocessError, OSError) as err:
            done = "SS_BOUND" in str(err)
            raise RuntimeError("check interrupted program before retry" if done else
                               "identity, probe or programming check failed") from None
    held = swd.summary(log)
    require(log.count("SS_BOUND") == 1 and "SS_VERIFIED" in log and
            all(held[k] == v for k, v in core.items()) and held["rdp"] == "aa"
            and held["write_protection"] is False, "write or verification failed")
    return dict(board=ctx["confirm"], model=model, **held, elf=ctx["code"], verified=True,
                status=report["status"], lean_theorems=(report.get("lean") or {}).get("theorems"),
                artifact=report["verification"]["status"], mode=c.config(ctx["project"])[1]["mode"],
                config=ctx["config"], segments=[[hex(a), len(data)] for a, data in ctx["ranges"]],
                observed_utc=c.now())


def context(folder, fixture, profile, symbol, words, application):
    code = c.digest(folder / ".ss/build/firmware.elf")
    out, image, segments = c.confirmed(folder, fixture, code)
    hw = fixture[1]
    if fixture[2]["kernel"].get("mpu") is False:
        require(fixture[2]["mode"] == "Standard" and len(image["applications"]) == 1
                and image["applications"][0]["name"] == application, "requires one unpartitioned peer")
        addr = swd.address_of(out / "firmware.elf", symbol, 4*words, 0x20000000,
                              0x20000000 + min(hw["ram_bytes"], 131072))
    else:
        with tempfile.TemporaryDirectory() as tmp:
            addr = swd.application_symbol(out, Path(tmp), image, application, symbol, 4*words)
    return dict(project=folder, board=profile, model=hw["mcu"], confirm=hw["mcu"]+"@"+hw["board"],
                sdk=c.ROOT, code=code, config=image["configuration_sha256"], ranges=segments,
                address=addr, words=words)


def collect(ctx, flash):
    """Two stopped, identical copies and full segment readback. Always resume."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        model = ctx["model"]
        body = [*swd.identity(model), *guards(ctx), *c.dump_segments(ctx["ranges"], "image"),
                'echo [format "DIAG %08x %08x %08x" [ss_read 0xe000ed08 32] '
                '[ss_read 0xe000ed28 32] [ss_read 0xe000ed2c 32]]',
                *[f'dump_image r{i} {ctx["address"]:#x} {4*ctx["words"]}' for i in (0, 1)]]
        commands = ["init", *swd.identity(model, core_only=True), "halt 3000",
                    "set err [catch {" + "\n".join(body) + "} reason]", "resume",
                    "if {$err} {echo $reason; shutdown error}", "shutdown"]
        try:
            log = connection(ctx, path, commands)
        except (RuntimeError, OSError, subprocess.SubprocessError):
            raise RuntimeError("capture failed, inspect probe and resume state") from None
        c.verify_segments(path, ctx["ranges"], "image")
        cpu, did, size = re.findall(r"(?m)^SS_LIVE (\w+) (\w+) (\d+)\s*$", log)[0]
        require((cpu, did, int(size)) == tuple(flash[k] for k in ("cpuid", "idcode", "flash_kib_observed"))
                and flash["elf"] == ctx["code"] and flash["config"] == ctx["config"], "different firmware")
        regs, = re.findall(r"(?m)^DIAG (\w+) (\w+) (\w+)\s*$", log)
        raw = (path / "r0").read_bytes()
        require(len(raw) == ctx["words"] * 4 and raw == (path / "r1").read_bytes(), "unstable report")
        import struct
        return dict(utc=c.now(), copies=2, readback=True, vtor=regs[0], cfsr=regs[1], hfsr=regs[2],
                    words=list(struct.unpack(f'<{ctx["words"]}I', raw)))
