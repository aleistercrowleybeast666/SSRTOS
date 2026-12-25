"""H743 protected sector 7. Test only a pending read and fault cleanup. No program/erase API."""
import argparse
from copy import deepcopy
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

import alpha_support as c
from alpha_support import require, swd
import capture
import guard
import links
import media

DATA = c.RECORDS / "nor-revoke.json"
MODEL = "STM32H743ZIT6"


def make(dest):
    media.make(dest, "h743_nor")
    shutil.copyfile(c.HERE / "nor_card.c", dest / "card.c")
    f = dest / "system.toml"
    links.write(f, f.read_text("utf8").replace("expected_faults = 0", "expected_faults = 1"))
    f = dest / "control.c"
    code = f.read_text("utf8")
    require(code.count("        Control_Sample(") == 1, "control fixture changed")
    code = code.replace("void Control_Run", """static volatile SsFault s_saved;
static volatile uint32_t s_generations[4];

void Control_Run""")
    code = code.replace("        Control_Sample(&client, &success, &errors);", """        if (round == 17u)
        {
            SsAppStatus status;
            SsFault saved;
            if (ss_app_status(SS_APP_CARD, &status) != SS_OK ||
                status.phase != SS_APP_STOPPED || status.generation != 1u || status.faults != 1u ||
                ss_kernel_fault_read(0u, &saved) != SS_OK) { ++errors; }
            else
            {
                s_generations[0] = status.generation;
                s_saved = saved;
                if (ss_app_start(SS_APP_CARD) != SS_OK) { ++errors; }
            }
        }
        if (round >= 19u)
        {
            SsAppStatus status;
            if (ss_app_status(SS_APP_CARD, &status) != SS_OK || status.phase != SS_APP_RUNNING ||
                status.generation != 2u) { ++errors; }
            else
            {
                s_generations[1] = status.generation;
                s_generations[2] = status.faults;
                ++s_generations[3];
            }
        }
        if (round >= 20u) { Control_Sample(&client, &success, &errors); }""")
    links.write(f, code)
    hw, system = c.config(dest)
    grants = [v for app in system["apps"] for v in app.get("permissions", [])]
    require(hw["mcu"] == MODEL and hw["flash_bytes"] == 131072 and hw["devices"][0]["settings"]
            == dict(init=1, nor_blocks=1) and grants == [
                dict(device="archive", rights=["read"], first=7, last=7, exclusive=True)]
            and system["mode"] == "Protected" and system["kernel"]["tick_hz"] == 500, "unsafe fixture")


def inspect(project):
    out = project / ".ss/build"
    elf = out / "firmware.elf"
    code = c.digest(elf)
    out, image, segments = c.confirmed(project, c.describe(make), code)
    text = subprocess.check_output(["arm-none-eabi-nm", "-C", elf]).decode("utf8")
    require(" ss_driver_media_try" in text and " ss_driver_qspi_identify" not in text
            and "::next_write" not in text and "::issue_write" not in text, "unexpected entry point")
    with tempfile.TemporaryDirectory() as tmp:
        symbols = [(name, swd.application_symbol(out, Path(tmp), image, app, name, length), length)
                   for app, name, length in (("control", "s_bench_report", 40), ("card", "s_card_witness", 32),
                                             ("control", "s_saved", 40), ("control", "s_generations", 16))]
    return code, segments, symbols


def sequence(segments, symbols):
    # Read status and configuration, never DR. Observe the undelivered FIFO in a separate window.
    addresses = [0xe000ed08, 0xe000e014, 0xe000ed28, 0xe000ed2c, 0x52005000, 0x52005008,
                 0x52005010, 0x52005014, 0x52005018]
    reads = " ".join("[ss_read " + hex(x) + " 32]" for x in addresses)
    fmt = " ".join(["%08x"] * len(addresses))
    held = [*swd.identity(MODEL), "verify_image firmware.elf", "echo SS_READBACK", "reset halt"]
    for label, duration in (("fifo", 1130), ("resumed", 5090)):
        held += ["resume", f"sleep {duration}", "halt 3000", f'echo [format "SS_{label} {fmt}" {reads}]']
        for i in range(2):
            for k, addr, n in symbols:
                held.append(f"dump_image {label}{i}{k}.bin {addr:#x} {n}")
    held += [*c.dump_segments(segments, "after"), "echo SS_END"]
    return ["init", *swd.identity(MODEL, core_only=True), "halt 3000",
            "set failed [catch {" + "\n".join(held) + "} details]",
            "resume", "if {$failed} {echo $details; shutdown error}", "shutdown"]


def acquire(project, serial, program):
    code, segments, symbols = inspect(project)
    require(program["model"] == MODEL and program["verified"] and program["elf"] == code, "wrong build")
    core = swd.confirm_core(serial, MODEL)
    require(all(core[k] == program[k] for k in ("cpuid", "idcode")), "different core")
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        shutil.copyfile(project / ".ss/build/firmware.elf", t / "firmware.elf")
        require(c.digest(t / "firmware.elf") == code, "ELF changed")
        log = c.connection(serial, MODEL, t, sequence(segments, symbols))
        ids = re.findall(r"(?m)^SS_LIVE (\w+) (\w+) (\d+)\s*$", log)
        require(ids == [(core["cpuid"], core["idcode"], str(program["flash_kib_observed"]))]
                and log.count("SS_READBACK") == log.count("SS_END") == 1, "different device or partial capture")
        c.verify_segments(t, segments, "after")
        samples = {}
        for label in ("fifo", "resumed"):
            line, = re.findall(rf"(?m)^SS_{label} ([a-fA-F0-9 ]+)\s*$", log)
            sample = samples[label] = {"registers": [int(v, 16) for v in line.split()]}
            for k, _, n in symbols:
                raw = (t / f"{label}0{k}.bin").read_bytes()
                require(len(raw) == n and raw == (t / f"{label}1{k}.bin").read_bytes(), "inconsistent copy")
                sample[k] = capture.words(raw)
            print(label, sample, flush=True)
    after = samples["resumed"]
    pc = after["s_saved"][5]
    if pc:
        guard.check_instruction(pc, segments)
    obs = c.observation(program, c.config(project)[1]["name"], samples=samples, matched_elf=True,
                        matched_udf_pc=pc or None, copies=2, cfsr=after["registers"][2],
                        vtor=hex(after["registers"][0]), systick_load=after["registers"][1])
    return obs


def validate(obs):
    require(obs["copies"] == 2 and obs["matched_elf"] and obs["test"] == "dual_storage", "image or sample type")
    before, after = (obs["samples"][k] for k in ("fifo", "resumed"))
    for snap in (before, after):
        magic, copy, n, tick, ok, errors, logs, copied, sent, end = snap["s_bench_report"]
        require(magic == 0x53534432 and copy == n == end and (n-1)*60 <= tick < n*60 and logs == n-1
                and snap["registers"][:5] == [0x08000000, 127999, 0, 0, 0x3f000001], "bad execution")
    request, started, step, *tail = before["s_card_witness"]
    sr, dlr, ccr, addr = before["registers"][5:]
    require((request, step, tail) == (7, 1, [0]*5) and 380 <= started < 400
            and sr == 0x2026 and (dlr, ccr, addr) == (31, 0x05002503, 0x7000),
            "no committed, unread 32-byte sector-7 FIFO")
    require(before["s_generations"] == [0]*4 and before["s_saved"] == [0]*10
            and 8 <= before["s_bench_report"][2] <= 14 and before["s_bench_report"][4:9] ==
            [0, 0, before["s_bench_report"][2]-1, 0, 0], "unexpected initial state")
    kind, app, thread, generation, at, pc, sp, syndrome, location, exc = after["s_saved"]
    require([kind, app, thread, generation] == [6, 1, 1, 1] and 800 <= at < 820
            and generation == 1 and 0x24000000 <= sp < 0x24080000 and pc == obs["matched_udf_pc"]
            and 0x08000000 <= pc < 0x08020000 and pc % 2 == 0
            and (syndrome, location, exc) == (0x10000, 0, 0xfffffffd), "unexpected exception site or cause")
    require(n >= 42 and after["s_generations"] == [1, 2, 1, n-18] and copied == sent == 1,
            "missing independent supervision, restart or log")
    issued, tick0, result, tick1, stale, tries, blocked, bad = after["s_card_witness"]
    require(issued == tick0 == bad == 0 and tick1 == at and n-17 <= tries <= n-16,
            "state not cleared or no owner progress")
    if result == 2:
        status, length, cmd, pos = after["registers"][5:]
        # TCF can be set between the data copy and FCR. BUSY, FLEVEL, TEF and all
        # other flags must be zero. No credit based on TCF alone.
        require(status in (0, 2) and length == 31 and cmd == 0x05002503 and 0x7000 <= pos < 0x8000
                and pos % 32 == 0 and stale == 0xfffffff9 and blocked == errors == 0 and n-22 <= ok <= n-20,
                "stale poll, fresh reads or control errors")
        return "recovered"
    require(result == 3 and stale == 0xfffffff5 and blocked == tries and ok == 0,
            "cannot prove refusal to reuse the unquiesced controller")
    return "isolated"


def check(row):
    obs = c.check_receipt(row, c.describe(make))
    require(row["source"]["sdk"] == c.identity(c.lineage.campaign()) and
            obs["outcome"] == validate(obs), "identity or outcome")
    return obs


def controls(data):
    n = 0
    for stage, field, indexes in (
        ("fifo", "registers", (5, 6, 7, 8)), ("resumed", "registers", (5, 6, 7, 8)), ("fifo", "s_card_witness", (0, 2, 7)),
        ("fifo", "s_saved", (0,)), ("resumed", "s_generations", (0, 1, 3)),
        ("resumed", "s_saved", (0, 1, 3, 5, 7)), ("resumed", "s_card_witness", (0, 2, 4, 7)),
        ("resumed", "s_bench_report", (1, 6, 7, 8, 9)),
    ):
        for k in indexes:
            bad = deepcopy(data)
            bad["observation"]["samples"][stage][field][k] ^= 1
            try:
                validate(bad["observation"])
            except ValueError:
                n += 1
            else:
                raise ValueError(f"undetected change {stage} {field} {k}")
    return n


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", type=Path)
    parser.add_argument("--negative", action="store_true")
    opts = parser.parse_args()
    if opts.prepare:
        d = opts.prepare.resolve()
        make(d)
        links.ss("build", d)
        print("Built only", inspect(d)[0])
        media.discriminate(d)
    else:
        package = c.read(DATA)
        a, b, final = package["runs"]
        require(a["program"] == b["program"] == final["program"] and a["source"] == b["source"] == final["source"] and
                c.replay.utc(a["observation"]["observed_utc"]) < c.replay.utc(b["observation"]["observed_utc"])
                < c.replay.utc(final["observation"]["observed_utc"])
                and package["second_check"] == "REJECTED_TCF_CLEAR" and package["resume_ms"] == [5030, 5030, 5090]
                and b["observation"]["samples"]["resumed"]["registers"][5] == 0
                and package["first_check"] == "REJECTED_BUSY" and package["old_mask"] == "0x3f23"
                and package["old_expected"] == "0x2002"
                and a["observation"]["samples"]["fifo"]["registers"][5] & 0x3f23 != 0x2002,
                "missing original rejection or separate retest")
        restore = c.read(c.RECORDS / "after-nor.json")
        retry = restore["same_flash_retry"]
        c.physical.clock("h743zi", "core", "hsi", retry)
        ref = c.read(c.RECORDS / "installed.json")["boards"]["h743zi"]
        require(restore["first"] == dict(status="rejected", code="SS721", phase="second halt",
                hint="3092511", pc="0x08000b3e", reason="halt timeout", root_cause=None)
                and c.replay.utc(retry["program"]["observed_utc"]) > c.replay.utc(final["observation"]["observed_utc"])
                and retry["program"]["elf"] == ref["program"]["elf"] and retry["source"] == ref["source"],
                "lost incident or changed restoration")
        for record in (a, b, final):
            print("PASS sector 7 pending read", check(record)["outcome"])
        if opts.negative:
            print("PASS", controls(final), "mutations rejected")
