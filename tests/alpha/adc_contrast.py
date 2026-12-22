"""C09. Read static references with different access patterns on the same running F407.
Only --observe attaches. Live reads are followed by a separate halted comparison, with resume.
"""
import argparse
from collections import Counter
from copy import deepcopy
from pathlib import Path
import re
import struct
import subprocess
from tempfile import TemporaryDirectory
import alpha_support as c
from alpha_support import require
import bench_sites as sites
import endpoints
import lab_vcp

WORDS = 23
N = 10
SPEEDS = (1000, 200)
SPACES = ("vectors", "reference", "frozen")
KINDS = ("block", "singles")
MODEL = "STM32F407VET6"
BASE = 0x08000000
BOARD = "F4-A"


def symbol(elf, name):
    text = subprocess.check_output(["arm-none-eabi-nm", elf], text=True, timeout=15)
    address, = re.findall(r"(?m)^([0-9a-fA-F]+) [Tt] " + name + r"$", text)
    return int(address, 16)


def plan(project):
    image = endpoints.load()["current"]["vcp"]
    require(endpoints.inspect(project) == image, "wrong VCP experiment")
    fixture = c.describe(lab_vcp.make)
    ctx = sites.context(project, fixture, "f407ve", "s_bench_report", 23, "supervisor")
    out = project / ".ss/build"
    elf = out / "firmware.elf"
    idle = symbol(elf, "ss_arch_idle")
    start, blob = ctx["ranges"][0]
    loc = idle - BASE
    require(ctx["model"] == MODEL and start == BASE and len(blob) >= 4*WORDS and 0 <= loc < len(blob)-1
            and blob[loc:loc+2] == b"\x30\xbf", "WFI site not verified")
    with TemporaryDirectory() as tmp:
        info = c.read(out / "image.json")

        def addr(name, n):
            return c.swd.application_symbol(out, Path(tmp), info, "supervisor", name, n)

        address = dict(vectors=BASE, reference=addr("s_adc_reference", 92), frozen=addr("s_adc_witness", 132)+40)
    spec = dict(elf=image["elf"], idle=idle, thread_exit=symbol(elf, "ss_kernel_thread_exit") | 1,
                address=address, vectors=list(struct.unpack_from("<23I", blob)))
    validate_plan(spec, image["elf"])
    return ctx, spec


def validate_plan(spec, elf):
    a = spec["address"]
    require(spec["elf"] == elf and a.keys() == set(SPACES) and a["vectors"] == BASE
            and spec["idle"] == BASE + 0x5f6 and spec["thread_exit"] == BASE + 0x1d1
            and len(spec["vectors"]) == WORDS and all(type(x) is int and 0 <= x < 2**32 for x in spec["vectors"])
            and all(0x20000000 <= a[k] <= 0x20020000-4*WORDS and a[k] % 4 == 0 for k in SPACES[1:])
            and abs(a["reference"]-a["frozen"]) >= WORDS*4, "unexpected test image or memory ranges")


def series():
    # Reverse order on alternating repeats, so each method runs first five times.
    for n in range(N):
        for mode in (KINDS[::-1] if n % 2 else KINDS):
            for place in SPACES[n % 3:] + SPACES[:n % 3]:
                yield n, mode, place


def commands(spec):
    lines = ["init", *c.swd.identity(MODEL, core_only=True)]
    for index, (n, mode, place) in enumerate(series()):
        a = spec["address"][place]
        data = (f"[read_memory {a:#x} 32 23]" if mode == "block" else
                " ".join(f"[read_memory {a+4*j:#x} 32 1]" for j in range(WORDS)))
        dh = "[read_memory 0xe000edf0 32 1]"
        lines.append(f'echo "SS_CONTROL {index} {dh} {data} {dh}"')
        if index % 6 == 5:
            lines.append("sleep 17")
    lines.append("shutdown")
    return lines


def parse(output):
    matches = re.findall(r"(?m)^SS_CONTROL (\d+) ([0-9a-fA-Fx ]+)[ \r]*$", output)
    require([int(i) for i, raw in matches] == list(range(N*6)), "missing or repeated observations")
    rows = [[int(word, 0) for word in raw.split()] for i, raw in matches]
    require(all(len(r) == WORDS + 2 and all(0 <= v < 2**32 for v in r) for r in rows), "wrong control length")
    return rows


def compare(rows, spec, frame):
    require(len(rows) == N*6 and len(frame) == WORDS, "missing control series")
    refs = dict(vectors=spec["vectors"], reference=lab_vcp.adc.REF, frozen=frame)
    result = {}
    for values, (_, mode, place) in zip(rows, series(), strict=True):
        require(len(values) == WORDS+2 and all(type(x) is int and 0 <= x < 2**32 for x in values),
                "invalid word")
        entry = result.setdefault(mode+"_"+place, dict(groups=0, words=0, wrong=0, bad_groups=0,
                                                      alias=0, sleep_brackets=Counter()))
        count = 0
        for actual, expected in zip(values[1:-1], refs[place], strict=True):
            if actual != expected:
                count += 1
                entry["alias"] += int(actual == spec["thread_exit"])
        entry["words"] += WORDS
        entry["groups"] += 1
        entry["wrong"] += count
        entry["bad_groups"] += int(count != 0)
        edge = "".join("1" if v & (1 << 18) else "0" for v in (values[0], values[-1]))
        entry["sleep_brackets"][edge] += 1
    return result


def review(data, record, elf):
    # A VCP frame captured before the comparison is an independent reference
    # for the frozen copy. Never substitute it into an online read.
    lab_vcp.verify(record)
    spec = data["plan"]
    validate_plan(spec, elf)
    require(data["schema"] == "ssrtos-adc-control-1" and data["site"] == BOARD
            and data["witness"] == c.identity(record) and record["program"]["elf"] == spec["elf"]
            and record["sample"]["reference_address"] == hex(spec["address"]["reference"])
            and [r["requested_khz"] for r in data["runs"]] == list(SPEEDS), "different trial or debugger rates")
    utc = c.replay.utc(record["sample"]["observed_utc"])
    for run in data["runs"]:
        require(c.replay.utc(run["utc"]) >= utc and run["summary"] ==
                compare(run["raw"], spec, record["vcp"][3:26]), "incorrect access statistics")
        utc = c.replay.utc(run["utc"])
    final = data["after"]
    lab_vcp.verify(dict(record, sample={**record["sample"], **final}))
    require(final["elf"] == spec["elf"] and final["matched_elf"] is True and final["matching_halted_copies"] == 2
            and final["cfsr"] == 0 and final["witness"][1] > record["sample"]["witness"][1]
            and final["witness"][10:] == record["vcp"][3:26] and c.replay.utc(final["observed_utc"]) >= utc,
            "final firmware, frozen frame or progress changed")


def execute(ctx, spec, record, targets, output):
    lab_vcp.verify(record)
    require(record["program"]["elf"] == spec["elf"], "the observed firmware changed")
    ctx = sites.bind(ctx, BOARD, sites.validate(c.read(targets))[BOARD])
    output.mkdir(exist_ok=False, parents=True)
    runs = []
    sites.check_live(ctx)
    for rate in SPEEDS:
        bound = dict(ctx, khz=None if rate == 1000 else rate)
        with TemporaryDirectory() as tmp:
            text = sites.connection(bound, Path(tmp), commands(spec), timeout=90)
        raw = parse(text)
        stats = compare(raw, spec, record["vcp"][3:26])
        row = dict(requested_khz=rate, raw=raw, summary=stats, utc=c.now())
        c.write_new(output / f"control-{rate}.json", row)
        runs.append(row)
        sites.check_live(bound)
        print(rate, {k: v["wrong"] for k, v in stats.items()}, flush=True)
    # The control series above used no halt. This distinct final comparison
    # brackets the witness with halted copies and loaded-image verification.
    after = lab_vcp.adc.snapshot(ctx["project"], c.describe(lab_vcp.make), ctx["probe"], record["program"])
    data = dict(schema="ssrtos-adc-control-1", site=BOARD, plan=spec, witness=c.identity(record),
                runs=runs, after=after)
    c.write_new(output / "contrast.json", data)
    review(data, record, spec["elf"])


def controls():
    data = c.read(c.RECORDS / "field30.json")["records"]["vcp"]
    frame = data["vcp"][3:26]
    spec = dict(thread_exit=BASE+0x1d1, vectors=[BASE+j for j in range(WORDS)],
                address=dict(vectors=BASE, reference=0x20018000, frozen=0x200180f0))
    refs = dict(vectors=spec["vectors"], frozen=frame, reference=lab_vcp.adc.REF)
    rows = [[0, *refs[where], 1 << 18] for n, mode, where in series()]
    lines = [f"SS_CONTROL {i} " + " ".join(hex(w) for w in r) for i, r in enumerate(rows)]
    script = commands(spec)
    probes = [s for s in script if s.startswith('echo "SS_CONTROL ')]
    require(len(probes) == len(rows) and all(line.count("read_memory ") == (3 if mode == "block" else 25)
            for line, (_, mode, where) in zip(probes, series(), strict=True)), "probe request shape")
    require(parse("\r\n".join(lines)) == rows, "number parsing")
    counts = compare(rows, spec, frame)
    require(len(counts) == 6 and all(r == dict(groups=N, words=23*N, bad_groups=0, alias=0,
            wrong=0, sleep_brackets={"01": N}) for r in counts.values()), "clean control case")
    n = 0
    for i, (_, mode, place) in enumerate(series()):
        bad = deepcopy(rows)
        bad[i][(i % 23) + 1] = spec["thread_exit"]
        result = compare(bad, spec, frame)
        entry = result[mode+"_"+place]
        require(sum(r["wrong"] for r in result.values()) == entry["bad_groups"] == entry["alias"] == 1,
                "mixed diagnostic channels")
        n += 1
    for change in (lines[1:], lines + lines[:1], lines[::-1], [lines[0]+" 0", *lines[1:]],
                   [lines[0].replace(" 0x0 ", " 0x100000000 "), *lines[1:]]):
        try:
            parse("\n".join(change))
        except ValueError:
            n += 1
        else:
            raise ValueError("accepted malformed observations")
    return n


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--project", type=Path)
    parser.add_argument("--targets", type=Path)
    parser.add_argument("--witness", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--observe", action="store_true", help="bound, running VCP image, followed by stopped copies")
    args = parser.parse_args()
    print("PASS", controls(), "offline diagnostic controls")
    if args.project:
        ctx, spec = plan(args.project.resolve())
        print("Verified", spec["elf"][:12], "idle", hex(spec["idle"]), "batches", N*6*len(SPEEDS))
    if args.observe:
        require(args.project and args.targets and args.witness and args.output, "missing explicit bindings")
        execute(ctx, spec, c.read(args.witness), args.targets, args.output)
    else:
        require(not args.targets and not args.witness and not args.output, "observation is opt-in")
