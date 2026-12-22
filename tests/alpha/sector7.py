"""H743, dedicated Protected fixtures for the historical sector 7 only.
Default actions are replay or build. No connection to a board from the CLI.
"""
import argparse
from pathlib import Path
import re
import struct
import subprocess
import tempfile
from copy import deepcopy
import alpha_support as c
from alpha_support import require, swd
import capture
import demos
import guard
import links
import media
import nor_fixture

MODEL = "STM32H743ZIT6"
WRITERS = ("program", "extended")
ERASERS = ("interrupt", "cleanup", "bounded")
NAMES = (*WRITERS, *ERASERS)
READERS = ("nor_before", "nor_readback", "nor_after")
SAVED = c.RECORDS / "sector7.json"
PERMITS = {"program": 0x73175aa5, "interrupt": 0x73e25aa5, "extended": 0x73035aa5, "cleanup": 0x73c45aa5, "bounded": 0x73055aa5}
MARK = """#include <stdint.h>
static uint8_t Sector_Marker(uint32_t i)
{
    static const uint8_t signature[16] = {
        'S', 'S', 'R', 'T', 'O', 'S', '-', 'H', '7', '-', '0', '1', 0xa5u, 0x5au, 0x39u, 0xc6u
    };
    return signature[i];
}

"""


def make(dest, name):
    if name in READERS:
        nor_fixture.create(dest, name)
        return
    require(name in NAMES and nor_fixture.SCRATCH == 0x7000, "unsupported trial")
    media.make(dest, "h743_nor")
    erase = name in ERASERS
    header = f"#define SECTOR_ERASE {int(erase)}\n#define SECTOR_PERMIT 0x{PERMITS[name]:x}u\n" + MARK
    hw = dest / "hardware.toml"
    links.write(hw, hw.read_text("utf8").replace("nor_blocks = 1", "nor_blocks = 1, write_blocks = 1"))
    sys = dest / "system.toml"
    cfg = sys.read_text("utf8").replace('name = "dual_storage"', f'name = "sector7_{name}"')
    cfg = cfg.replace('rights = ["read"]', 'rights = ["read", "write"]').replace("write = false", "write = true")
    if erase:
        card = (c.HERE / "sector7/card.c").read_text("utf8")
        if name == "interrupt":
            cfg = cfg.replace("expected_faults = 0", "expected_faults = 1")
        else:
            start = card.index("    /* One poll per job")
            stop = card.index("\n}", start)
            card = card[:start] + (c.HERE / "sector7/cleanup.inc").read_text("utf8").rstrip() + card[stop:]
            if name == "bounded":
                # Only change the loop in the erase job, not the precondition scan.
                part, body = card.split("    /* This second profile")
                require(body.count("now() - start < 6u") == 2, "changed worker structure")
                card = part + "    /* This second profile" + body.replace("now() - start < 6u", "now() - start < 9u", 1)
            card = card.replace("Card_InterruptErase", "Card_CompleteErase")
            card = card.replace("Test-only erase interruption", "Test-only erase verification")
        links.write(dest / "card.c", header + card)
    if name == "extended":
        cfg = cfg.replace("timeout_ticks = 180", "timeout_ticks = 600")
        cfg = cfg.replace("max_age_ticks = 180", "max_age_ticks = 600", 2)
        worker = dest / "card.c"
        trace = (c.HERE / "sector7/trace.inc").read_text("utf8")
        card = worker.read_text("utf8").replace("ss_service_media_step, &volume", "Card_Measure, &volume")
        links.write(worker, card.replace("void Card_Run", trace + "void Card_Run"))
    links.write(sys, cfg)
    control = dest / "control.c"
    code = control.read_text("utf8")
    begin, end = code.index("static void Control_Sample"), code.index("void Control_Run")
    code = header + code[:begin] + (c.HERE / "sector7/client.c").read_text("utf8").rstrip() + "\n\n" + code[end:]
    if erase:
        code = code.replace("        Control_Sample(&", "        Control_Recover(&errors);\n        Control_Sample(&")
    links.write(control, code)
    hardware, system = c.config(dest)
    require(hardware["mcu"] == MODEL and hardware["cpu_hz"] == 64000000 and not hardware.get("dcache")
            and hardware["flash_bytes"] == 131072 and len(hardware["devices"]) == 1
            and hardware["devices"][0]["settings"] == dict(init=1, nor_blocks=1, write_blocks=1)
            and hardware["bindings"] == dict(archive="QUADSPI")
            and system["mode"] == "Protected" and system["kernel"]["tick_hz"] == 500
            and [p for app in system["apps"] for p in app.get("permissions", [])] == [
                dict(device="archive", rights=["read", "write"], first=7, last=7, exclusive=True)]
            and system["apps"][1]["name"] == "card" and system["apps"][1].get("permissions")
            and not system["apps"][1].get("supervises"), "unsafe trial")


def prepare(root):
    root.mkdir(parents=True, exist_ok=False)
    for name in NAMES:
        dest = root / name
        make(dest, name)
        links.ss("build", dest)
        meta = c.read(dest / ".ss/build/image.json")
        print(name, meta["elf_sha256"], meta["flash"]["programmed_bytes"], flush=True)
        require(meta['elf_sha256'] == FIRMWARE[name], 'new artifact needs review')
        c.confirmed(dest, c.describe(make, name), FIRMWARE[name])
        media.discriminate(dest)



FIRMWARE = {
    "bounded": "72be2745ae9c14540e7efd85c67b12d0045817aaf2e8f65082ef2577789954d5",
    "extended": "54d0450129ea379234baad8169930bd588529afa50d371b037ca92dafd9635aa",
    "cleanup": "d4627ba2d1b38a8708da69c95878466e83bd7458db4f2691dfbd1b24dd261581",
    "program": "ef905655ada1fee6b80a6da30862c2182d741567673ea428f73e39ef9e8039a0",
    "interrupt": "49dd1ddfb3d4d2568d2bb8bc0bc217797513d8b41c3bcc7b08154042bd04fb0a",
    "nor_before": "1eab6064977a8c6c1d4ac25852f952bf2500de2ab1662ba566a536c09bf4b4e3",
    "nor_readback": "0bb8b9041fa46cb499fdea53771c520934fa90facb8ffb98ffbc4a256178df91",
    "nor_after": "7e52ba5e1f3b4544bc6f4b5b32a6479f53285f32b5e0cad2d4845fd53d15b7b3",
}
ORDER = ("nor_before", "program", "nor_readback", "interrupt", "nor_after")
RETEST = ("extended", "nor_readback", "cleanup", "nor_after")
FINAL = ("extended", "nor_readback", "bounded", "nor_after")


def locate(out, image, name):
    if name in READERS or name == "restore":
        length = 88 if name in READERS else 32
        address = swd.address_of(out / "firmware.elf", "s_bench_report", length, 0x24000000, 0x24080000)
        return dict(s_bench_report=(address, length))
    layout = [("control", "s_bench_report", 40)]
    if name in WRITERS:
        layout.extend([("control", "s_sector_permit", 4), ("control", "s_issued", 4)])
        if name == "extended":
            layout.append(("card", "s_progress", 32))
    else:
        layout.extend([("card", "s_sector_permit", 4), ("control", "s_generation", 16),
                       ("control", "s_saved", 40), ("card", "s_blocked", 16)])
    with tempfile.TemporaryDirectory() as tmp:
        fields = {key: (swd.application_symbol(out, Path(tmp), image, app, key, n), n) for app, key, n in layout}
    occupied = set()
    for a, size in fields.values():
        region = set(range(a, a + size))
        require(not occupied.intersection(region) and a % 4 == 0, "overlapping symbol")
        occupied |= region
    return fields


def plan(trial, builds, name, serial):
    """Verify all inputs, flags, permissions and segments before any board action."""
    require(name in ORDER + RETEST + FINAL or name == "restore", "not a test on this board")
    if name == "restore":
        ref = c.read(c.RECORDS / "installed.json")["boards"]["h743zi"]
        elf = ref["program"]["elf"]
        path = builds / "h743zi-core-hsi"
        require(c.files(path) == ref["source"]["project"] and not c.config(path)[0].get("devices"),
                "restore must be the reviewed no-peripheral test")
        fixture = (ref["source"]["project"], *c.config(path))
    else:
        elf = FIRMWARE[name]
        path = trial / name if name in NAMES else builds / ("h743zi-" + name)
        fixture = c.describe(make, name)
    out, image, ranges = c.confirmed(path, fixture, elf)
    require(fixture[1]["mcu"] == MODEL and fixture[1]["board"] == "SWD-HSI"
            and bool(ranges) and all(0x08000000 <= a < a+len(v) <= 0x08020000 for a, v in ranges),
            "target or internal range")
    if name in READERS:
        nor_fixture.check(path, name)
        require(nor_fixture.STAGES[name] == 0, "reader has a write path")
    return dict(project=path, sdk=c.ROOT, model=MODEL, board="h743zi", probe=serial,
                code=elf, confirm=MODEL + "@SWD-HSI", ranges=ranges, name=name, test=fixture[2]["name"],
                config=image["configuration_sha256"], symbols=locate(out, image, name))


def target(ctx, program):
    ref = c.read(c.RECORDS / "installed.json")["boards"]["h743zi"]["program"]
    require(program["verified"] is True and program["rdp"] == "aa" and program["write_protection"] is False
            and program["config"] == ctx["config"] and program["elf"] == ctx["code"]
            and all(ref[k] == program[k] for k in ("cpuid", "idcode", "flash_kib_observed", "model", "board"))
            and program["segments"] == [[hex(a), len(v)] for a, v in ctx["ranges"]], "wrong image or chip")


def snapshot(ctx, program):
    target(ctx, program)
    addresses = [0xe000ed08, 0xe000e014, 0xe000ed28, 0xe000ed2c]
    if ctx["name"] in NAMES:
        # Do not touch the data register. Preserve controller state on interruption.
        addresses.extend([0x52005000, 0x52005004, 0x52005008, 0x52005010, 0x52005014, 0x52005018])
    fields = ctx["symbols"]
    reads = [*swd.identity(MODEL)]
    regs = " ".join(f"[ss_read {a:#x} 32]" for a in addresses)
    fmt = " ".join(["%08x"] * len(addresses))
    reads.append(f'echo [format "SS_REG {fmt}" {regs}]')
    for n in (0, 1):
        reads.extend(f"dump_image {k}{n}.bin {a:#x} {size}" for k, (a, size) in fields.items())
    reads.extend(c.dump_segments(ctx["ranges"], "flash"))
    lines = ["init", *swd.identity(MODEL, core_only=True), "halt 3000",
             "set failed [catch {" + "\n".join(reads) + "} details]", "resume",
             "if {$failed} {echo $details; shutdown error}", "shutdown"]
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        log = c.connection(ctx["probe"], MODEL, t, lines)
        ids, = re.findall(r"(?m)^SS_LIVE (\w+) (\w+) (\d+)\s*$", log)
        require(ids == (program["cpuid"], program["idcode"], "2048"), "device changed")
        values, = re.findall(r"(?m)^SS_REG ([0-9a-fA-F ]+)\s*$", log)
        c.verify_segments(t, ctx["ranges"], "flash")
        snap = dict(utc=c.now(), registers=[int(v, 16) for v in values.split()], copies=2)
        for key, (_, length) in fields.items():
            raw = (t / (key + "0.bin")).read_bytes()
            require(len(raw) == length and raw == (t / (key + "1.bin")).read_bytes(), "partial sample")
            snap[key] = capture.words(raw)
    return snap


def check_snapshot(name, sample):
    tick = 127999 if name in NAMES else 63999
    require(sample["copies"] == 2 and sample["registers"][:4] == [0x8000000, tick, 0, 0],
            "different clock, image or fault")
    if name in NAMES:
        regs = sample["registers"][4:]
        require(len(regs) == 6 and regs[:2] == [0x3f000001, 0x160700], "QUADSPI mapping")
        magic, first, n, tick, ok, errors, logs, faults, sent, end = sample["s_bench_report"]
        require(magic == 0x53534432 and first == n == end and n >= 129 and 60*(n-1) <= tick < 60*n
                and logs == n-1 and errors == 0 and sample["s_sector_permit"] == [0],
                "control progress or publication")
    else:
        require(len(sample["registers"]) == 4, "unexpected registers")


def check_ready(name, sample):
    check_snapshot(name, sample)
    require(name in NAMES, "not a test application")
    words = sample["s_bench_report"]
    sr, dlr, ccr, addr = sample["registers"][6:]
    require(words[4] == 128 and words[7:9] == [0, 0] and (sr, dlr, ccr, addr) == (0, 31, 0x05002503, 0x7fe0),
            "sector check incomplete")
    if name in WRITERS:
        require(sample["s_issued"] == [0] and sample.get("s_progress", [0]*8) == [0]*8, "repeat program")
    else:
        require(sample["s_blocked"] == sample["s_generation"] == [0]*4 and sample["s_saved"] == [0]*10,
                "not the first generation")


def check_reader(name, samples):
    require(name in READERS and len(samples) == 2, "two independent publications required")
    for snap in samples:
        check_snapshot(name, snap)
        require(snap["s_bench_report"][9:14] == [0xfff920e5, 0x7000, 0, 2, 96], "part or latch status")
    decoded = demos.storage([s["s_bench_report"] for s in samples], name)
    expected = "marker" if name == "nor_readback" else "blank"
    require(decoded["before"] == decoded["after"] == expected and decoded["region_bytes"] == 4096
            and decoded["bytes_read"] == 8192 and decoded["programs"] == decoded["erases"] == 0, "sector state")


def check_programmed(sample):
    check_snapshot("extended", sample)
    words = sample["s_bench_report"]
    require(words[4] == 257 and words[7:9] == [0, 0] and sample["s_issued"] == [1]
            and sample["registers"][6:] == [0, 31, 0x05002503, 0x7fe0], "single program or full readback")


def check_starter(samples):
    require(len(samples) == 2, "no restoration progress")
    for sample in samples:
        check_snapshot("restore", sample)
        words = sample["s_bench_report"]
        require(len(words) == 8 and words[:3] == [0x53534331, 1, 0]
                and words[3] == words[7] != 0 and words[6] == 255, "different test")
    require(samples[0]["s_bench_report"][3] < samples[1]["s_bench_report"][3], "stopped after restore")


def permit(ctx, program, reader, ready):
    """One permission word in a *dedicated* test only, no writes to media by SWD.
    Requires the exact stage, newly inspected contents and explicit fixture authorization.
    Never retry an ambiguous command.
    """
    name = ctx["name"]
    require(name in NAMES and ctx["code"] == FIRMWARE[name] and len(ready) == 2, "not a sector test")
    target(ctx, program)
    check_ready(name, ready[0])
    check_ready(name, ready[1])
    require(ready[0]["s_bench_report"][2] < ready[1]["s_bench_report"][2], "stalled worker")
    previous = {"program": "nor_before", "extended": "nor_after"}.get(name, "nor_readback")
    observed = c.check_receipt(reader, c.describe(make, previous))
    check_reader(previous, observed["samples"])
    require(reader["program"]["elf"] == FIRMWARE[previous] and observed["test"] == previous
            and c.replay.utc(observed["observed_utc"]) < c.replay.utc(program["observed_utc"])
            <= c.replay.utc(ready[0]["utc"]) <= c.replay.utc(ready[1]["utc"]), "wrong checkpoint")
    nor_fixture.confirm("nor_program" if name in WRITERS else "nor_cleanup", ctx["code"], True)
    out = ctx["project"] / ".ss/build"
    require(c.digest(out / "firmware.elf") == FIRMWARE[name]
            and c.files(ctx["project"]) == c.describe(make, name)[0]
            and ctx["ranges"] == swd.flash_ranges((out / "firmware.elf").read_bytes(), MODEL, 131072)
            and ctx["symbols"] == locate(out, c.read(out / "image.json"), name), "changed image or trigger")
    control, size = ctx["symbols"]["s_bench_report"]
    slot, width = ctx["symbols"]["s_sector_permit"]
    require(width == 4 and size == 40 and 0x24000000 <= slot <= 0x2407fffc, "different symbol")
    word = PERMITS[name]
    # Recheck the same device, guards and firmware landmarks during the halt.
    # Full load segments are byte-compared in each of the two preceding snapshots.
    held = swd.identity(MODEL)
    checks = {0xe000ed00: int(program["cpuid"], 16), swd.DEVICES[MODEL].id_register: int(program["idcode"], 16),
              0xe000ed28: 0, 0xe000ed2c: 0, 0x52005008: 0, 0x52005014: 0x05002503,
              0x52005018: 0x7fe0, control: 0x53534432, control+16: 128, control+20: 0, control+28: 0,
              control+32: 0, slot: 0}
    for base, raw in ctx["ranges"]:
        for off in (0, (len(raw)//8)*4, (len(raw)//4-1)*4):
            checks[base+off] = struct.unpack_from("<I", raw, off)[0]
    for symbol, (a, length) in ctx["symbols"].items():
        if symbol != "s_bench_report":
            checks.update({a+j: 0 for j in range(0, length, 4)})
    held.extend(swd.require(f"[ss_read {a:#x} 32] == {v:#x}", "permit guard") for a, v in checks.items())
    held.extend([f"set tick [ss_read {control+8:#x} 32]",
                 swd.require(f"$tick >= {ready[1]['s_bench_report'][2]} && $tick < 2000000", "elapsed"),
                 swd.require(f"$tick == [ss_read {control+4:#x} 32] && $tick == [ss_read {control+36:#x} 32]",
                             "open report"),
                 f"mww {slot:#x} {word:#x}", swd.require(f"[ss_read {slot:#x} 32] == {word:#x}", "permit"),
                 'echo "SS_ONE $tick"'])
    lines = ["init", *swd.identity(MODEL, core_only=True), "halt 3000",
             "set failed [catch {" + "\n".join(held) + "} details]", "resume",
             "if {$failed} {echo $details; shutdown error}", "shutdown"]
    with tempfile.TemporaryDirectory() as tmp:
        log = c.connection(ctx["probe"], MODEL, Path(tmp), lines)
    frame, = re.findall(r"(?m)^SS_ONE (\w+)\s*$", log)
    return dict(frame=int(frame, 0), utc=c.now(), symbol=hex(slot), sector=7, bytes=4096)


def record(ctx, program, samples, **extra):
    """Store only the named snapshots, with no probe IDs or workstation paths."""
    target(ctx, program)
    name = ctx["name"]
    require(name in ORDER + RETEST + FINAL and samples, "need observations")
    obs = c.observation(program, ctx["test"], samples=samples, matched_elf=True,
                        cfsr=samples[-1]["registers"][2], systick_load=samples[-1]["registers"][1],
                        vtor=hex(samples[-1]["registers"][0]), result="PASS", **extra)
    if name in READERS:
        check_reader(name, samples)
    if name in ("program", "cleanup"):
        raise ValueError("preserve the unsuccessful profiles as failed observations")
    if name == "interrupt":
        pc = samples[-1]["s_saved"][5]
        guard.check_instruction(pc, ctx["ranges"])
        obs["matched_udf_pc"] = pc
    if name in NAMES:
        check_sequence(name, obs)
    row = c.receipt(program, ctx["project"], obs)
    c.check_receipt(row, c.describe(make, name))
    return row


def check_isolated(sample, matched, frame):
    check_snapshot("interrupt", sample)
    saved = sample["s_saved"]
    tick = saved[4]
    require(saved[:4] == [6, 1, 1, 1] and saved[5] == matched == 0x0801c2cc
            and 0x2407a000 <= saved[6] < 0x2407c000 and saved[7:] == [0x10000, 0, 0xfffffffd],
            "missing owner fault at the reviewed instruction")
    # Permission can arrive before or after the current card window.
    require((tick // 60 - frame) in (143, 144) and 20 <= tick % 60 < 40, "wrong injection phase")
    words = sample["s_bench_report"]
    starts = words[2] - tick//60 - 2
    poll, read, blocked, error = sample["s_blocked"]
    require(sample["registers"][6:] == [6, 0, 0x2520, 0x7000] and words[4] == 128
            and words[7:9] == [1, 1] and sample["s_generation"] == [1, 2, 1, starts] and starts >= 30
            and poll == read == 0xfffffff5 and starts <= blocked <= starts+1 and not error,
            "erase not issued, owner not restarted or unconfirmed device reused")


def check_rejected(row, fixture, sdk):
    """Do not send a failed trial through the PASS-only physical receipt validator."""
    p, src, obs = row["program"], row["source"], row["observation"]
    expected = c.read(c.RECORDS / "installed.json")["boards"]["h743zi"]["program"]
    require(p["artifact"] == "PASS" and p["mode"] == "Protected" and p["status"] == "PROTECTED"
            and p["verified"] is True and p["write_protection"] is False and p["rdp"] == "aa"
            and p["config"] == "93c91bdf9667fe6dc9b4cde03dba3225f3367224ccb4cc8ea09788414316f884"
            and p["elf"] == FIRMWARE["program"] and p["lean_theorems"] == 142
            and all(p[k] == expected[k] for k in ("model", "board", "cpuid", "idcode", "flash_kib_observed"))
            and all(p[k] == obs[k] for k in ("model", "board", "cpuid", "idcode", "elf"))
            and p["segments"] == [["0x8000000", 93210], ["0x8016c20", 2088], ["0x801a000", 2276],
                                  ["0x801c000", 4020], ["0x801e000", 2924]], "failed test binding")
    require(src["project"] == fixture[0] and src["inputs"] == c.identity(dict(project=fixture[0], sdk=sdk))
            and obs["matched_elf"] and obs["result"] == "FAIL" and obs["reason"] == "no success acknowledgement"
            and obs["vtor"] == "0x8000000" and obs["systick_load"] == 127999 and obs["cfsr"] == 0,
            "lost original failure")
    last = obs["detail"]
    for sample in [*obs["samples"], last]:
        words = sample["s_bench_report"]
        require(sample["copies"] == 2 and sample["s_sector_permit"] == [0] and sample["s_issued"] == [1]
                and words[0] == 0x53534432 and words[1] == words[2] == words[9]
                and words[4:9] == [128, 1, words[2]-1, 0, 0] and 60*(words[2]-1) <= words[3] < 60*words[2]
                and sample["registers"] == [0x8000000, 127999, 0, 0, 0x3f000001, 0x160700,
                                            0, 0, 0x05000105, 0x7000], "wrong failure or unrelated loss")
    marker = list(struct.unpack("<4I", b"SSRTOS-H7-01\xa5\x5a\x39\xc6"))
    w = last["s_workers"]
    require(last["block"] == marker + [0xffffffff]*4 and last["s_quarantined"] == [1]
            and w[:12] == [65536, 180, 1, 0, 129, 28800, 14, 28800, 0, 0, 0, 1]
            and w[20:28] == [2, 0, 0, 16] + marker and w[32:35] == [0, 1, 0]
            and last["s_media"] == [0, 2, 0, 0, 16] + marker + [0]*4 + [0x7000, 0]
            and last["s_bench_report"][2] > obs["samples"][-1]["s_bench_report"][2],
            "missing quarantine or progress")
    return obs


def deadline():
    """Reuse the one-slot transport and NOR substitutes, not the runtime."""
    sdk = c.ROOT / "sdk/c"
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        ports = (c.HERE / "storage.c").read_text("utf8").split("static SsStorageResult Medium_Advance(")[0]
        device = (c.HERE / "media_adapter.c").read_text("utf8").split("static void Media_CheckBounds(")[0]
        # The override is not used by this test.
        device = device[:device.index("static void Media_InjectNext")] + device[device.index("uint8_t *ss_service_store_buffer"):]
        (t / "test_device.inc").write_text(device, "ascii")
        (t / "test_ports.inc").write_text(ports, "ascii")
        (t / "ss_services.h").write_text(
            '#include "ss_media.h"\n#include "ss_store.h"\n#define SS_STORAGE_DEVICE 9u\n'
            '#define SS_STORAGE_CONTROLLER_QUADSPI 1\n#define SS_STORAGE_WRITABLE 1u\n', "ascii")
        for opt in ("0", "2"):
            binary = t / ("expiry" + opt + ".exe")
            subprocess.run(["gcc", "-std=c11", "-O" + opt, "-Wall", "-Wextra", "-Werror", "-Wpedantic",
                            "-Wconversion", "-I", t, "-I", sdk / "include", c.HERE / "sector7/deadline.c",
                            sdk / "src/ss_storage.c", sdk / "src/ss_media.c", "-o", binary], check=True, timeout=45)
            subprocess.run([binary], check=True, timeout=10)


def check_sequence(name, data):
    samples = data["samples"]
    require(len(samples) == 2 and samples[0]["s_bench_report"][2] < samples[1]["s_bench_report"][2],
            "missing independent progress")
    stamp = data["permit"]
    scans = data["initial"] + data["ready"]
    require(len(data["initial"]) == len(data["ready"]) == 2, "missing initial readback")
    for sample in scans:
        check_ready(name, sample)
    frames = [s["s_bench_report"][2] for s in scans]
    require(all(a < b for a, b in zip(frames, frames[1:])) and frames[-1] <= stamp["frame"] < 2000000
            and stamp["symbol"] == ("0x2407c028" if name in WRITERS else "0x240780e0")
            and stamp["sector"] == 7 and stamp["bytes"] == 4096, "wrong grant")
    require(samples[0]["s_bench_report"][2] >= stamp["frame"] + (129 if name in WRITERS else 145),
            "insufficient frames")
    if name == "extended":
        for sample in samples:
            check_programmed(sample)
            require((stamp["frame"], sample["s_progress"]) in [
                (433, [26000, 48, 0, 0, 26186, 12, 12, 12]),
                (432, [25940, 48, 0, 0, 26126, 12, 12, 12])],
                    "missing extended-deadline trace")
    if name == "interrupt":
        for sample in samples:
            check_isolated(sample, data["matched_udf_pc"], stamp["frame"])
        require(samples[0]["s_saved"] == samples[1]["s_saved"]
                and samples[0]["s_blocked"][2] < samples[1]["s_blocked"][2]
                and samples[0]["s_generation"][3] < samples[1]["s_generation"][3], "stalled after restart")
    if name == "cleanup":
        for sample in samples:
            check_snapshot("cleanup", sample)
            require(sample["s_bench_report"][4] == 128 and sample["s_bench_report"][7:9] == [0, 0]
                    and sample["s_generation"] == [0]*4 and sample["s_saved"] == [0]*10
                    and sample["registers"][6:] == [0, 31, 0x05002503, 0x7e60]
                    and sample["s_blocked"] == [35180, 378, 0, 6] and stamp["frame"] == 459,
                    "original 6-tick cleanup did not reach the verification target")
    if name == "bounded":
        for sample in samples:
            check_snapshot(name, sample)
            start, count, finish, error = sample["s_blocked"]
            require(sample["s_bench_report"][4] == 128 and sample["s_bench_report"][7:9] == [0, 0]
                    and sample["s_generation"] == [0]*4 and sample["s_saved"] == [0]*10
                    and sample["registers"][6:] == [0, 31, 0x05002503, 0x7fe0]
                    and start // 60 - stamp["frame"] in (127, 128) and 20 <= start % 60 < 40
                    and (start, count, finish) == (37820, 426, 38546)
                    and 0 < finish - start < 1000 and not error,
                    "missing controller erase verification")
        require(samples[0]["s_blocked"] == samples[1]["s_blocked"], "different operation")


def check_case(name, row, fixture, sdk, base, full):
    program = row["program"]
    obs = row["observation"]
    require(program["elf"] == obs["elf"] == FIRMWARE[name] and row["source"]["sdk"] == c.identity(sdk)
            and obs["test"] == ("sector7_" + name if name in NAMES else name)
            and all(program[k] == base[k] for k in ("cpuid", "idcode", "flash_kib_observed", "model", "board"))
            and program["verified"] is True and program["lean_theorems"] == (142 if name in NAMES else None)
            and obs["result"] == ("FAIL" if name in ("program", "cleanup") else "PASS"), "wrong firmware identity")
    if name == "program":
        check_rejected(row, fixture, sdk)
    elif name == "cleanup":
        require(row["source"]["project"] == fixture[0]
                and row["source"]["inputs"] == c.identity(dict(project=fixture[0], sdk=sdk))
                and program["config"] == "39d613445146b1eda5eca8444b86cdac3e7bcbc0e72d526fad5628594ed9206f"
                and program["mode"] == "Protected" and program["status"] == "PROTECTED"
                and program["rdp"] == "aa" and program["write_protection"] is False
                and program["artifact"] == "PASS" and obs["matched_elf"] is True
                and obs["reason"] == "erase verification incomplete in 17 jobs"
                and program["segments"] == [["0x8000000", 93210], ["0x8016c20", 2088],
                                            ["0x801a000", 2276], ["0x801c000", 11212]],
                "lost cleanup failure")
    elif full:
        c.check_receipt(row, fixture)
    if name in READERS:
        check_reader(name, obs["samples"])
        timeline = obs["samples"]
    else:
        check_sequence(name, obs)
        timeline = [*obs["initial"], *obs["ready"], obs["permit"], *obs["samples"]]
        if name == "program":
            timeline.append(obs["detail"])
    times = [c.replay.utc(s["utc"]) for s in timeline]
    require(c.replay.utc(program["observed_utc"]) <= times[0] and times == sorted(times)
            and times[-1] <= c.replay.utc(obs["observed_utc"]), "receipt order")


def check_trial(data, sdk, fixtures, base, full=True):
    require(data["sequence"] == [*ORDER, *RETEST, *FINAL] and len(data["runs"]) == 13 and data["B13h"] == "UNKNOWN"
            and data["power_loss"] is None and data["first_request"] == "FAIL"
            and data["cleanup_6_ticks"] == "FAIL" and data["repeat"] == "separate configuration", "scope")
    check_starter(data["before"])
    prior = c.replay.utc(data["before"][-1]["utc"])
    require(c.replay.utc(base["observed_utc"]) < c.replay.utc(data["before"][0]["utc"]) <= prior, "starter order")
    for name, row in zip(data["sequence"], data["runs"], strict=True):
        check_case(name, row, fixtures[name], sdk, base, full)
        require(prior < c.replay.utc(row["program"]["observed_utc"]), "out of order")
        prior = c.replay.utc(row["observation"]["observed_utc"])
    restore = data["restore"]
    check_starter(restore["samples"])
    timestamp = restore["program"]["observed_utc"]
    require(restore["program"] == {**base, "observed_utc": timestamp}
            and prior < c.replay.utc(timestamp) <= c.replay.utc(restore["samples"][0]["utc"])
            <= c.replay.utc(restore["samples"][1]["utc"]), "starter restoration")


def rejections(data, sdk, fixtures, base):
    cases = [("B13h",), ("power_loss",), ("sequence", 0), ("restore", "program", "elf"),
             ("restore", "samples", 1, "s_bench_report", 3)]
    for n, name in enumerate(data["sequence"]):
        loc = ("runs", n)
        cases.append((*loc, "observation", "result"))
        cases.extend([(*loc, "program", "elf"), (*loc, "program", "verified"),
                      (*loc, "observation", "samples", 0, "registers", 2)])
        if name in READERS:
            cases.extend((*loc, "observation", "samples", 1, "s_bench_report", i)
                         for i in (2, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 21))
        else:
            obs = (*loc, "observation")
            cases += [(*obs, "permit", k) for k in ("symbol", "bytes", "sector")]
            for snap in ("ready", "samples"):
                for k in (0, 1):
                    cases.extend((*obs, snap, k, "s_bench_report", i) for i in (1, 4, 5, 6, 7, 8))
                    cases.append((*obs, snap, k, "s_sector_permit", 0))
                    cases.extend((*obs, snap, k, "registers", i) for i in (4, 5, 6, 8, 9))
            if name == "program":
                cases.append((*obs, "samples", 0, "s_issued", 0))
                cases.extend((*obs, "detail", "s_workers", i) for i in (1, 4, 6, 7, 20, 23, 33))
            elif name == "extended":
                cases.extend((*obs, "samples", 1, "s_progress", j) for j in range(8))
            elif name in ("cleanup", "bounded"):
                cases.extend((*obs, "samples", 1, "s_blocked", j) for j in range(4))
            else:
                cases.extend((*obs, "samples", 1, key, j) for key in ("s_blocked", "s_generation") for j in range(4))
                cases.extend((*obs, "samples", 1, "s_saved", j) for j in range(10))
    for path in cases:
        other = deepcopy(data)
        target = other
        for key in path[:-1]:
            target = target[key]
        old = target[path[-1]]
        target[path[-1]] = old ^ 1 if isinstance(old, int) else "changed"
        try:
            check_trial(other, sdk, fixtures, base, full=False)
        except ValueError:
            continue
        raise ValueError("accepted mutation " + str(path))
    return len(cases)


def replay():
    data = c.read(SAVED)
    sdk = c.lineage.campaign()
    fixtures = {name: c.describe(make, name) for name in FIRMWARE}
    base = c.read(c.RECORDS / "after-nor.json")["same_flash_retry"]["program"]
    check_trial(data, sdk, fixtures, base)
    rejected = rejections(data, sdk, fixtures, base)
    print("PASS replay of sector 7 only, 13 captures including 2 failed profiles,",
          rejected, "mutations rejected. B13h UNKNOWN")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    actions = cli.add_mutually_exclusive_group()
    actions.add_argument("--prepare", type=Path, help="build only, never connect or issue a permit")
    actions.add_argument("--host", action="store_true", help="RAM deadline model, no hardware")
    options = cli.parse_args()
    if options.prepare:
        prepare(options.prepare.resolve())
    elif options.host:
        deadline()
    else:
        replay()
