"""F407 one-bit Protected SDIO LBA 0. Plan only unless --execute and exact confirmed wiring."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

import alpha_support as c
from alpha_support import require
import link_check
import link_run
import links
import media
import night

DATA = c.RECORDS / "tf-owner.json"
ROLE = "f407_tf"


def make(dest):
    media.make(dest, ROLE)
    shutil.copyfile(c.HERE / "links/owner.c", dest / "control.c")
    path = dest / "card.c"
    code = path.read_text("utf8")
    call = "    if (ss_driver_media_try("
    require(code.count(call) == 1 and "SS_MEDIA_CANCEL" in code, "cancellation fixture changed")
    links.write(path, code.replace(call, """    if (ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_READ, 1u, NULL) != SS_DENIED ||
        ss_driver_media_try("""))
    hw, sys = c.config(dest)
    require(hw["mcu"] == "STM32F407VET6" and hw["flash_bytes"] == 131072 and sys["mode"] == "Protected"
            and hw["devices"] == [dict(name="SDIO", pins=["PC8", "PC12", "PD2"],
                                       settings={"init": 1, "read_blocks": 1})]
            and sys["apps"][1]["permissions"] ==
            [dict(device="SDIO", rights=["read"], first=0, last=0, exclusive=True)], "only LBA0 read permitted")


def inspect(project, expected=None):
    files, hw, system = fixture = c.describe(make)
    digest = c.digest(project / ".ss/build/firmware.elf")
    out, image, ranges = c.confirmed(project, fixture, digest)
    with tempfile.TemporaryDirectory() as tmp:
        address = c.swd.application_symbol(out, Path(tmp), image, "control", "s_link_report", 44)
    table = subprocess.check_output(["arm-none-eabi-nm", "-C", out / "firmware.elf"]).decode("utf8")
    require(" ss_driver_media_try" in table and " ss_driver_sd_read_try" not in table and
            not re.search(r"::sd::(?:Reader|Stream<[^>]*>)::transmit",table) and "::next_write" not in table, "unexpected path")
    row, extra, _, _ = c.board_delta.inspect(project)
    artifact = dict(elf=digest, sdk=c.identity(c.lineage.current()), pins=hw["pins"], files=c.identity(files),
                    config=image["configuration_sha256"], address=hex(address), flash=sum(len(x) for _, x in ranges),
                    board="f407ve", proofs=extra["theorems"], model=hw["mcu"], mode=row["mode"], hardware="UNKNOWN")
    require(not expected or artifact == expected, "fixture or linked result changed")
    return artifact, dict(project=project, board=artifact["board"], model=hw["mcu"], address=address, code=digest,
                          config=artifact["config"], confirm=hw["mcu"] + "@" + hw["board"], sdk=c.ROOT, ranges=ranges)


def build(project):
    make(project)
    for command in ("validate", "build", "verify"):
        links.ss(command, project)
    media.discriminate(project)
    record, ctx = inspect(project)
    cmd = night.command(dict(ctx, probe="PLAN00"))
    require(cmd["dry_run"] and cmd["command"] == c.swd.program_command("PLAN00", ctx["model"]), "flash plan")
    print("PASS build and preview", record["elf"], record["proofs"], "configuration theorems")
    return record


def plan(record):
    files, hw, _ = c.describe(make)
    sdk = c.lineage.campaign() if record == c.read(DATA) else c.lineage.current()
    require(record["files"] == c.identity(files) and record["sdk"] == c.identity(sdk)
            and c.replay.digest(record["elf"]) and c.replay.digest(record["config"])
            and record["hardware"] == "UNKNOWN" and record["pins"] == hw["pins"]
            and record["mode"] == "Protected" and record["model"] == hw["mcu"] and record["board"] == "f407ve"
            and 0 < record["flash"] <= 131072 and record["proofs"] > 0
            and 0x20000000 <= int(record["address"], 16) <= 0x20020000 - 44, "review the TF build")
    return dict(model=record["model"], pins=hw["pins"], elf=record["elf"], internal="08000000-0801ffff",
                probe="", wiring_confirmed=False, lba=0, write=False, expected=None)


def validate(record, private):
    expected, probe = private["expected"], private["probe"]
    require(type(expected) is int and 0 <= expected <= 0xffffffff and re.fullmatch("[A-Za-z0-9_-]{3,64}", probe)
            and private["wiring_confirmed"] is True and private["write"] is False and type(private["lba"]) is int
            and private == dict(plan(record), expected=expected, probe=probe, wiring_confirmed=True),
            "known sector digest and exact read-only plan required")


def verify(words, expected):
    require(len(words) == 11 and all(type(v) is int and 0 <= v <= 0xffffffff for v in words), "fields")
    magic, role, error, chunks, logs, digest, first, last, start, end, commit = words
    elapsed = (end-start) & 0xffffffff
    require((magic, role, error, chunks, commit) == (0x414c4e4b, 8, 0, 48, 0x43544d54)
            and first == last == expected and digest == link_check.fnv([expected]*3)
            and 4600 <= elapsed < 120000 and 48 <= logs <= elapsed//100 + 1, "invalid sector, timing or audit log")


def host(project, record):
    require(c.files(project) == c.describe(make)[0]
            and c.digest(project / ".ss/build/firmware.elf") == record["elf"], "not a matching test project")
    source = c.HERE / "links"
    expected = link_check.fnv([(i*13 + 5) & 255 for i in range(512)])
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        app = (source / "owner.c").read_text("utf8")
        barrier = '__asm__ volatile("dmb" ::: "memory");'
        require(app.count(barrier) == 1, "unexpected architecture dependency")
        links.write(tmp / "owner_host_copy.c", app.replace(barrier, ""))
        for opt in ("-O0", "-O2"):
            binary = tmp / "oracle.exe"
            subprocess.run(["gcc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-Wconversion", opt, "-I", tmp,
                            "-I", project / ".ss/build/app_0", "-I", c.ROOT / "sdk/c/include",
                            source / "owner_host.c", "-o", binary], check=True, timeout=30)
            for case in range(10):
                words = list(map(int, subprocess.check_output([binary, str(case)], timeout=3).split()))
                require(words[2] == case, "wrong error code")
                if case:
                    link_check.reject(verify, words, expected)
                else:
                    verify(words, expected)
            print("PASS TF host", opt, "3 assembled sectors across tick wrap and 9 injected failures")


def controls(record):
    raw = plan(record)
    good = dict(raw, expected=17, probe="mock", wiring_confirmed=True)
    validate(record, good)
    n = 0
    for k, v in (("expected", None), ("expected", True), ("expected", -1), ("expected", 1<<32),
                 ("probe", ""), ("wiring_confirmed", False), ("write", True), ("lba", 1), ("elf", "0"*64),
                 ("internal", "all"), ("model", "unknown"), ("pins", {})):
        n += link_check.reject(validate, record, dict(good, **{k:v}))
    example = [0x414c4e4b, 8, 0, 48, 66, link_check.fnv([17]*3), 17, 17, 0xfffff000, 2504, 0x43544d54]
    verify(example, 17)
    for i, v in enumerate([0, 7, 1, 47, 3, 0, 16, 18, 2504, 120000, 0]):
        n += link_check.reject(verify, [*example[:i], v, *example[i+1:]], 17)
    print("PASS", n, "plan and report rejections. No probe. Physical result UNKNOWN.")


def execute(project, record, private, directory):
    require(record["sdk"] == c.identity(c.lineage.current()), "rebuild the current TF project before programming")
    validate(record, private)
    _, ctx = inspect(project, record)
    ctx["probe"] = private["probe"]
    directory.mkdir(parents=True, exist_ok=False)
    flash = night.program(ctx)
    require(flash["mode"] == "Protected" and flash["lean_theorems"] == record["proofs"], "proof mismatch")
    c.write_new(directory / "flash.json", flash)
    # Do not halt a running FIFO service. The fixture stops issuing requests before this delay expires.
    time.sleep(125)
    words = link_run.collect(ctx, flash)
    c.write_new(directory / "observed.json", dict(words=words, utc=c.now(), expected=private["expected"]))
    verify(words, private["expected"])
    print("PASS specific LBA0 reads, early cancellation, denied peer and audit stream only. B13h still UNKNOWN.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--prepare", type=Path, help="new project folder")
    action.add_argument("--host", type=Path, help="built project for host mocks")
    action.add_argument("--plan", type=Path, help="new private wiring template")
    action.add_argument("--execute", action="store_true")
    parser.add_argument("--save", type=Path)
    parser.add_argument("--project", type=Path)
    parser.add_argument("--wiring", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    require((not args.save or args.prepare) and (args.execute or not (args.wiring or args.output or args.project)),
            "choose one action")
    test = build(args.prepare.resolve()) if args.prepare else c.read(DATA)
    if args.execute:
        require(args.project and args.wiring and args.output, "confirmed connection, project and new directory")
        execute(args.project.resolve(), test, c.read(args.wiring), args.output)
    else:
        controls(test)
        if args.host:
            host(args.host.resolve(), test)
        if args.plan:
            c.write_new(args.plan, plan(test))
        if args.save:
            c.write_new(args.save, test)
