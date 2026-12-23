"""Read-only late cancellation, timeout and fault trials. No physical operation by default."""
import argparse
from pathlib import Path
import re
import shutil
import tempfile
import time

import alpha_support as c
from alpha_support import require
import bench_sites as sites
import lab_cards
import links

HOSTS = {"f407ve": ("SDIO", 0x40012c00), "h743zi": ("SDMMC1", 0x52007000)}
SITES = {"F4-A": "f407ve", "H7": "h743zi"}
STEPS = {2: "cancel", 4: "timeout", 6: "fault"}


def make(dest, board):
    controller, _ = HOSTS[board]
    lab_cards.make(dest, board, "Protected", True)
    config = dest / "system.toml"
    text = config.read_text("ascii").replace("expected_faults = 0", "expected_faults = 1")
    # Only state outputs. No raw card data crosses an application boundary.
    names = ("trial", "digest")
    for app, direction in (("control", "Input"), ("card", "Output")):
        pos = text.index("ports = [\n", text.index('[[apps]]\nname = "' + app + '"')) + len("ports = [\n")
        lines = [f'    {{ name = "{n}", direction = "{direction}", data_type = "u32", accepts = ["State"] }},\n'
                 for n in names]
        text = text[:pos] + "".join(lines) + text[pos:]
    pos = text.index("[[windows]]")
    ports = [f'''[[connections]]
from = "card.{n}"
to = "control.{n}"
channel = "State"
capacity = 1
max_age_ticks = 5000

''' for n in names]
    links.write(config, text[:pos] + "".join(ports) + text[pos:])
    for source in ("card.c", "control.c"):
        shutil.copyfile(c.HERE / "withdraw" / source, dest / source)
    hw, sys = c.config(dest)
    require(hw["mcu"] == c.prepare.BOARDS[board][0] and hw["flash_bytes"] == 131072
            and len(hw["devices"]) == 1 and hw["devices"][0]["name"] == controller
            and hw["devices"][0]["settings"] == {"init": 1, "read_blocks": 1}
            and sys["self_test"]["expected_faults"] == 1 and sys["mode"] == "Protected"
            and [a["name"] for a in sys["apps"]] == ["control", "card", "audit"]
            and [p for a in sys["apps"] for p in a.get("permissions", [])] ==
            [dict(device=controller, rights=["read"], first=0, last=0, exclusive=True)],
            "unexpected controller or grant")


def inspect(project, board):
    fixture = c.describe(make, board)
    ctx = sites.context(project, fixture, board, "s_link_report", 19, "control")
    out = project / ".ss/build"
    image = c.read(out / "image.json")
    with tempfile.TemporaryDirectory() as tmp:
        marker = c.swd.application_symbol(out, Path(tmp), image, "card", "s_read_marker", 16)
    ctx["marker"] = marker
    return ctx


def build(root, board):
    path = root / board
    make(path, board)
    links.ss("validate", path)
    links.ss("build", path)
    ctx = inspect(path, board)
    print("PASS", board, ctx["code"], flush=True)


def verify_report(words, expected):
    require(len(words) == 19 and all(type(v) is int and 0 <= v < 2**32 for v in words)
            and words[:11] == [0x57495448, 0, 28, 127, 7, expected, 4, 2, 1, 2, 1]
            and 0x08000000 <= words[11] < 0x08020000 and words[12] == 27
            and 13480 <= words[14]-words[13] <= 13520 and words[15] < 20
            and 480 <= words[16] < 520 and words[17:] == [0, 0x43544d54], "failed withdrawal or isolation")


def host(project):
    import link_check
    import subprocess
    baseline = link_check.fnv([(i*13 + 5) & 255 for i in range(512)])
    checked = []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        barrier = '__asm__ volatile("dmb" ::: "memory");'
        udf = '__asm__ volatile("udf #0");'
        for index, name in enumerate(("control", "card")):
            original = (c.HERE / "withdraw" / (name+".c")).read_text("ascii")
            require(original.count(barrier) == 1 + index and original.count(udf) == index, "changed host substitutions")
            links.write(root / "subject.c", original.replace(barrier, "").replace(udf, "Oracle_Trap();"))
            for opt in ("-O0", "-O2"):
                binary = root / f"oracle-{name}{opt}.exe"
                subprocess.run(["gcc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-Wconversion", opt,
                                *(["-DCARD_HOST"] if index else []), "-I", root,
                                "-I", project / f".ss/build/app_{index}", "-I", c.ROOT / "sdk/c/include",
                                c.HERE / "withdraw/host.c", "-o", binary], check=True, timeout=30)
                for case in range(12):
                    output = subprocess.check_output([binary, str(case)], timeout=5)
                    w = [int(n) for n in output.split()]
                    if index:
                        require(w[0] == case and (case or w[1] == baseline), "unexpected reader outcome")
                    else:
                        require(w[1] == case, "unexpected supervisor outcome")
                        if case:
                            link_check.reject(verify_report, w, 1)
                        else:
                            verify_report(w, 1)
                    checked.append([name, opt, case, w])
    return dict(cases=len(checked), results=c.identity(checked), runner=c.digest(c.HERE/"withdraw/host.c"))


def observe(ctx):
    """Bracket CMD, RESPCMD and DLEN..STA by two copies of a published phase.
    Never read FIFO or copy the card buffer. This is a passive extra observation.
    """
    from subprocess import SubprocessError
    base = HOSTS[ctx["board"]][1]
    before = f'[read_memory {ctx["marker"]:#x} 32 4]'
    command = f'[read_memory {base+12:#x} 32 2]'
    state = f'[read_memory {base+40:#x} 32 4]'
    # Enclose the passive trace in checks on the same probe connection. Never
    # put the private words in the saved trace, even on a failed observation.
    uid = sites.UID_BASE[ctx["board"]]
    verify = ["for {set i 0} {$i < 16} {incr i} {",
              f'echo "UNIT [read_memory {uid:#x} 32 3]"', "sleep 5", "}"]
    # A 200 kHz single-line transfer can finish between evenly spaced polls.
    # Use three dense bursts near the worker releases (3, 4.5 and 7.5 s).
    # Time only selects where to look. Never qualify a command by time alone.
    lines = ["init", *c.swd.identity(ctx["model"], core_only=True), *verify,
             "set epoch [ms]", "set i 0", "foreach delay {1470 2970 5970} {",
             "set wait [expr {$delay - ([ms] - $epoch)}]",
             "if {$wait > 0 && $wait <= $delay} {sleep $wait}",
             "for {set j 0} {$j < 280} {incr j} {",
             f'echo "CARD $i {before} {command} {state} {before}"', "incr i", "}", "}", *verify, "shutdown"]
    try:
        with tempfile.TemporaryDirectory() as folder:
            text = sites.connection(ctx, Path(folder), lines, timeout=60)
    except (RuntimeError, OSError, SubprocessError) as exc:
        return dict(error=type(exc).__name__)
    ids = [tuple(int(n, 0) for n in line.split()) for line in
           re.findall(r"(?m)^UNIT ([0-9a-fA-Fx ]+)\s*$", text)]
    if len(ids) != 32 or min(ids[:16].count(ctx["uid"]), ids[16:].count(ctx["uid"])) < 2:
        return dict(error="identity")
    matches = re.findall(r"(?m)^CARD ([0-9a-fA-Fx ]+)\s*$", text)
    series = [[int(n, 0) for n in line.split()] for line in matches]
    try:
        return dict(summarize(series), bound=True)
    except ValueError:
        # A lost trace must not prevent a separate stopped firmware readback.
        return dict(error="order", raw_count=len(series), digest=c.identity(series))


def command_seen(row):
    if len(row) != 15 or any(type(x) is not int or not 0 <= x < 2**32 for x in row):
        return False
    phase, inverse, tick, commit = row[1:5]
    command, response, length, control, remaining, status = row[5:11]
    # A stale 0x080001d1 word also ends in 0x11. Never mask it into CMD17.
    if command >= 1 << 13 or response != 17 or control & 0xf0 != 0x90 or status == 0x080001d1:
        return False
    return (row[0] < 840 and row[1:5] == row[11:] and phase in STEPS and inverse == phase ^ 0xffffffff
            and commit == 0x57450000 | phase and 0 < tick < 13520
            and command & 63 == 17 and length == 512 and 0 < remaining < 512)


def summarize(series):
    require(len(series) <= 840 and all(row and row[0] == index for index, row in enumerate(series)),
            "missing or duplicated command sample")
    evidence = {}
    for step, name in STEPS.items():
        valid = [row for row in series if command_seen(row) and row[1] == step]
        if valid:
            evidence[name] = dict(count=len(valid), first=valid[0], last=valid[-1])
    return dict(raw_count=len(series), digest=c.identity(series), phases=evidence)


def command_check(data):
    require("error" not in data and c.replay.digest(data["digest"]) and data["raw_count"] == 840
            and data["phases"].keys() == set(STEPS.values()), "no complete command observation")
    prev, tick = -1, 0
    for step, name in STEPS.items():
        group = data["phases"][name]
        a, b = group["first"], group["last"]
        require(command_seen(a) and command_seen(b) and step == a[1] == b[1]
                and prev < a[0] < b[0] and 2 <= group["count"] <= b[0]-a[0]+1
                and tick < a[3] == b[3], "ambiguous CMD17 observation")
        prev, tick = b[0], b[3]


def execute(root, label, targets, output):
    import field30
    board = SITES[label]
    ctx = inspect(root / board, board)
    baseline = load()
    ctx = sites.bind(ctx, label, sites.validate(c.read(targets))[label])
    build_row = baseline["builds"][board]
    require(ctx["code"] == build_row["elf"] and ctx["config"] == build_row["config"]
            and ctx["address"] == build_row["report"] and ctx["marker"] == build_row["marker"],
            "unreviewed image or marker")
    folder = output / label
    folder.mkdir(parents=True, exist_ok=False)
    flash = sites.program(ctx)
    c.write_new(folder / "program.json", flash)
    print("verified", label, flash["elf"][:12], flush=True)
    begin = time.monotonic()
    capture = observe(ctx)
    c.write_new(folder / "commands.json", capture)
    time.sleep(max(0, 16.5 - (time.monotonic() - begin)))
    sample = sites.collect(ctx, flash)
    c.write_new(folder / "sample.json", sample)
    print(label, "report", sample["words"][:5], "observed",
          {k:v["count"] for k,v in capture.get("phases", {}).items()}, flush=True)
    verify_report(sample["words"], field30.reference()[label])
    command_check(capture)
    require(capture.get("bound") is True, "trace binding")


def proof_controls():
    import link_check
    rows = []
    for step in STEPS:
        marker = [step, 0xffffffff ^ step, 1000*step, 0x57450000 | step]
        for i in range(2):
            rows.append([step+i] + marker + [17, 17, 512, 0x92, 380, 0x20] + marker)
    # Only synthetic decoder tests. They supply no observation of a real card.
    source = [[i] for i in range(840)]
    for row in rows:
        source[row[0]] = row
    command_check(summarize(source))
    for idx, val in ((1,0), (2,1), (3,0), (4,0), (5,13), (6,13), (7,32),
                     (9,512), (9,0), (12,0), (14,0), (5,0x080001d1), (6,0x080001d1),
                     (8,0x080001d1), (10,0x080001d1), (4,0), (14,0)):
        bad = [r[:] for r in source]
        bad[2][idx] = val
        link_check.reject(command_check, summarize(bad))
    link_check.reject(command_check, summarize(source[:-1]))
    link_check.reject(summarize, source[:2]+source[1:2]+source[3:])
    link_check.reject(summarize, source[:2]+source[3:])
    print("PASS 20 command decoder controls")


DATA = c.RECORDS / "withdraw-v2.json"


def prepare(root):
    records = {}
    for board in HOSTS:
        project = root / board
        ctx = inspect(project, board)
        row, extra, _, sdk = c.board_delta.inspect(project)
        records[board] = dict(elf=row["elf"], config=row["config"], source=row["source"], project=row["project"],
                              flash=row["image"]["flash"], ram=row["image"]["ram"], lean=extra["theorems"],
                              marker=ctx["marker"], report=ctx["address"], bin=extra["bin"], hex=extra["hex"])
    return dict(builds=records, sdk=c.identity(sdk), host=host(root/"f407ve"), hardware="UNKNOWN")


def check(data):
    require(data["hardware"] == "UNKNOWN" and data["sdk"] == c.identity(c.lineage.current())
            and data["builds"].keys() == HOSTS.keys() and data["host"]["cases"] == 48
            and c.replay.digest(data["host"]["results"])
            and data["host"]["runner"] == c.digest(c.HERE/"withdraw/host.c"), "withdrawal scope")
    for board, record in data["builds"].items():
        files, *_ = c.describe(make, board)
        require(files == record["project"] and record["source"]["inputs"] ==
                c.identity(dict(project=files, sdk=c.lineage.current()))
                and all(c.replay.digest(record[k]) for k in ("elf", "config", "bin", "hex"))
                and record["lean"] > 0 and 0 < record["flash"] <= 131072
                and record["marker"] != record["report"], "withdraw fixture or artifact drift")


def load():
    data = c.read(DATA)
    check(data)
    require(c.identity(data) == "f9a559cbf1f443e182216ed7fd7e1db855e34e2287f24ab34d824adb660c5177", "unreviewed withdrawal build")
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--root", type=Path, help="isolated directory of both generated projects")
    tasks = parser.add_mutually_exclusive_group()
    tasks.add_argument("--build", action="store_true")
    tasks.add_argument("--collect", action="store_true")
    tasks.add_argument("--host", action="store_true")
    tasks.add_argument("--program-and-run", choices=SITES)
    parser.add_argument("--targets", type=Path)
    parser.add_argument("--output", type=Path)
    opt = parser.parse_args()
    if opt.build or opt.collect or opt.program_and_run:
        require(opt.root is not None, "provide a separate directory")
        root = opt.root.resolve()
        if opt.build:
            root.mkdir(parents=True, exist_ok=False)
            for name in HOSTS:
                build(root, name)
        elif opt.collect:
            data = prepare(root)
            check(data)
            c.write_new(DATA, data)
            print("CHECK candidate", c.identity(data))
        else:
            require(opt.targets and opt.output, "bound targets and separate output required")
            execute(root, opt.program_and_run, opt.targets, opt.output)
    else:
        data = load()
        proof_controls()
        if opt.host:
            require(opt.root and host(opt.root.resolve()/"f407ve") == data["host"], "host regression")
        print("PASS two read-only builds and 48 host cases. Hardware separate.")
