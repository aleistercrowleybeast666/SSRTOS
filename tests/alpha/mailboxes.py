"""Isolated Standard diagnostic, CAN1 PB8/PB9, exactly two reviewed F407 nodes."""
import argparse
from pathlib import Path
import shutil
import tempfile
import time

import alpha_support as c
from alpha_support import require
import bench_sites as sites
import duplex_can
import lab_links
import links

N = 8192
HEAD = "magic role error begin end mcr btr esr attempts accepted busy sent lost errors ambiguous received bad duplicate overrun late last_tsr commit".split()
WORDS = len(HEAD) + N // 8
DATA = c.RECORDS / "mailboxes.json"


def make(dest, label):
    role = {"F4-A": "can_request", "F4-B": "can_reply"}[label]
    lab_links.make(dest, role)
    with tempfile.TemporaryDirectory() as tmp:
        reference = Path(tmp) / "clocks"
        duplex_can.make(reference, label)
        shutil.copyfile(reference / "hardware.toml", dest / "hardware.toml")
    # One trusted, unpartitioned Standard app. Keep authorization checks.
    path = dest / "system.toml"
    links.write(path, path.read_text("ascii").replace("mpu = true", "mpu = false")
                .replace("recovery = true", "recovery = false").replace("ram_bytes = 8192", "ram_bytes = 16384"))
    shutil.copyfile(c.HERE / "can/mailboxes.c", dest / "endpoint.c")
    hw, sys = c.config(dest)
    tx, rx = duplex_can.ROLES[label]
    app, = sys["apps"]
    require(hw["mcu"] == "STM32F407VET6" and hw["flash_bytes"] == 131072 and hw["cpu_hz"] == 96000000
            and hw["pins"] == {"PB8": "CAN1_RX", "PB9": "CAN1_TX"}
            and hw["devices"] == [dict(name="CAN1", pins=["PB8", "PB9"], settings=dict(init=1, external=1))]
            and sys["mode"] == "Standard" and sys["kernel"]["enforce_permissions"] and not sys["kernel"]["mpu"]
            and app["permissions"] == [dict(device="CAN1", rights=[r], first=i, last=i, exclusive=True)
                                       for r, i in (("write", tx), ("read", rx))], "not the authorized pair")


def context(root, label):
    return sites.context(root / label, c.describe(make, label), "f407ve", "s_mailbox_report", WORDS, "link")


def build(root):
    root.mkdir(parents=True, exist_ok=False)
    for label in duplex_can.ROLES:
        project = root / label
        make(project, label)
        links.ss("validate", project)
        links.ss("build", project)
        print("verified", label, context(root, label)["code"], flush=True)


def bits(words):
    return sum(word << (i*32) for i, word in enumerate(words))


def unpack(words, role):
    require(len(words) == WORDS and all(type(v) is int and 0 <= v < 1 << 32 for v in words), "CAN report size")
    head = dict(zip(HEAD, words[:len(HEAD)], strict=True))
    tx, lost, err, rx = (bits(words[i:i+N//32]) for i in range(len(HEAD), WORDS, N//32))
    require(head["magic"] == 0x54535230 and head["commit"] == 0x54535231 and head["role"] == role
            and head["error"] == 0 and head["btr"] == 0x1c0002 and head["mcr"] & 19 == 16
            and N + 1000 <= head["end"]-head["begin"] < N+1020 and head["attempts"] == N
            and head["accepted"]+head["busy"] == N and head["ambiguous"] == 0
            and head["sent"] + head["lost"] + head["errors"] == head["accepted"]
            and not (tx & lost or tx & err or lost & err)
            and all(head[name] == value.bit_count() for name, value in
                    zip(("sent", "lost", "errors", "received"), (tx, lost, err, rx), strict=True)),
            "invalid mailbox outcome, clock or sequence sets")
    return head, tx, rx


def pair(records):
    require(records.keys() == duplex_can.ROLES.keys(), "wrong pair")
    nodes = {n: unpack(records[n], i) for i, n in enumerate(("F4-A", "F4-B"), 1)}
    result = {}
    for name, (row, tx, rx) in nodes.items():
        peer = nodes["F4-B" if name == "F4-A" else "F4-A"]
        require(row["busy"] == row["errors"] == row["bad"] == row["duplicate"] == row["overrun"] == 0
                and row["sent"] > 0 and row["received"] > 0 and tx == peer[2] and rx == peer[1],
                "bus or receive error or mismatched bitmaps")
        result[name] = {k:row[k] for k in ("accepted", "sent", "lost", "received", "late", "esr")}
    return result


def host(root):
    import link_check
    import subprocess
    expected = []
    with tempfile.TemporaryDirectory() as td:
        path = Path(td)
        source = (c.HERE/"can/mailboxes.c").read_text("ascii")
        changes = [('return *(volatile const uint32_t *)(uintptr_t)(UINT32_C(0x40006400) + offset);',
                    'return Oracle_Register(offset);'), ('__asm__ volatile("dmb" ::: "memory");', '')]
        for old, new in changes:
            require(source.count(old) == 1, "unexpected status read or barrier")
            source = source.replace(old, new)
        links.write(path/"subject.c", source)
        for opt in ("-O0", "-O2"):
            rows = {i: {} for i in range(14)}
            for label in duplex_can.ROLES:
                project = root / label
                require(c.files(project) == c.describe(make, label)[0], "different trusted peer")
                output = path / f"trial-{label}{opt}.exe"
                subprocess.run(["gcc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-Wconversion", opt,
                                "-I", path, "-I", project, "-I", project / ".ss/build/app_0",
                                "-I", c.ROOT / "sdk/c/include", c.HERE / "can/mailboxes_host.c", "-o", output],
                               check=True, timeout=60)
                for i in rows:
                    data = subprocess.check_output([output, str(i)], timeout=8)
                    rows[i][label] = [int(v) for v in data.split()]
            ok = pair(rows[0])
            require(ok["F4-A"]["lost"] == 0 and ok["F4-B"]["lost"] == N//401 and
                    ok["F4-A"]["received"] == N - N//401, "synthetic collision count")
            for index in range(1, len(rows)):
                link_check.reject(pair, rows[index])
            expected.append(c.identity(rows))
    return dict(results=expected, cases=56, oracle=c.digest(c.HERE/"can/mailboxes_host.c"))


def check(data):
    require(data["sdk"] == c.identity(c.lineage.current()) and data["hardware"] == "UNKNOWN"
            and data["builds"].keys() == duplex_can.ROLES.keys()
            and data["host"]["cases"] == 56 and data["host"]["oracle"] == c.digest(c.HERE/"can/mailboxes_host.c")
            and len(data["host"]["results"]) == 2 and len(set(data["host"]["results"])) == 1,
            "diagnostic SDK or host oracle")
    for label, row in data["builds"].items():
        files, _, cfg = c.describe(make, label)
        require(row["mode"] == cfg["mode"] and row["project"] == files and
                row["source"]["inputs"] == c.identity(dict(project=files, sdk=c.lineage.current()))
                and row["image"]["flash"] <= 131072 and c.replay.digest(row["elf"]), "pair drift")


def collect(root):
    rows = {}
    for label in duplex_can.ROLES:
        ctx = context(root, label)
        row, _, _, _ = c.board_delta.inspect(ctx["project"])
        rows[label] = row
    data = dict(builds=rows, sdk=c.identity(c.lineage.current()), host=host(root), hardware="UNKNOWN")
    check(data)
    c.write_new(DATA, data)
    print("CHECK new builds", c.identity(data))


def load():
    data = c.read(DATA)
    check(data)
    require(c.identity(data) == "b9e4798a2e535616013950bed77f1e6f23212bfd2dc5645d701ed88272ee65d5",
            "unreviewed pair")
    return data


def execute(root, targets, output):
    builds = load()["builds"]
    mapping = sites.validate(c.read(targets))
    nodes = {}
    # The receiver waits for the unique test preamble. Neither endpoint
    # transmits periodic traffic before the handshake.
    for label in ("F4-B", "F4-A"):
        ctx = sites.bind(context(root, label), label, mapping[label])
        require(ctx["code"] == builds[label]["elf"] and ctx["config"] == builds[label]["config"],
                "different CAN image")
        sites.check_live(ctx)
        nodes[label] = ctx
    output.mkdir(parents=True, exist_ok=False)
    programmed = {}
    for label, ctx in nodes.items():
        programmed[label] = sites.program(ctx)
        c.write_new(output / (label+"-program.json"), programmed[label])
        print("verified", label, ctx["code"][:16], flush=True)
    time.sleep(14)
    rows = {}
    for label, ctx in nodes.items():
        result = sites.collect(ctx, programmed[label])
        c.write_new(output / (label+"-report.json"), result)
        require(result["vtor"] == "08000000" and result["cfsr"] == result["hfsr"] == "00000000",
                "CAN control fault")
        rows[label] = result["words"]
        print(label, rows[label][:len(HEAD)], flush=True)
    print("paired completion and RX bitmaps", pair(rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--root", type=Path)
    act = parser.add_mutually_exclusive_group()
    act.add_argument("--build", action="store_true")
    act.add_argument("--collect", action="store_true")
    act.add_argument("--host", action="store_true")
    act.add_argument("--program-and-run", action="store_true", help="replace both F407 bench images after monitoring")
    parser.add_argument("--targets", type=Path, help="private mapping of the two isolated F407 endpoints")
    parser.add_argument("--output", type=Path)
    opt = parser.parse_args()
    if opt.build or opt.collect or opt.host or opt.program_and_run:
        require(opt.root is not None, "provide a separate directory")
        root = opt.root.resolve()
        if opt.build:
            build(root)
        elif opt.collect:
            collect(root)
        elif opt.host:
            require(load()["host"] == host(root), "changed host results")
            print("PASS 56 host executions")
        else:
            require(opt.targets and opt.output, "private mapping and new destination required")
            execute(root, opt.targets, opt.output)
    else:
        load()
        print("PASS exact pair of Standard images and host receipts. Check physical results separately.")
