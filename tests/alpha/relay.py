"""Three F407 sites. Link only synthetic values. TF at A is read-only. No discovery."""
import argparse
from copy import deepcopy
from pathlib import Path
import shutil
import time

import alpha_support as c
from alpha_support import require
import bench_sites as sites
import lab_cards
import lab_links
import links
import field30
import after_night
import link_check
import tf_owner

SOURCE = c.HERE / "relay"
TARGETS = {"F4-B": ("bridge", "s_relay", 11), "F4-C": ("link", "s_relay", 11),
           "F4-A": ("control", "s_link_report", 22)}
CAN = """
[[devices]]
name = "CAN1"
pins = ["PB8", "PB9"]
settings = { init = 1, external = 1 }
"""
CAN_PINS = 'PB8 = "CAN1_RX"\nPB9 = "CAN1_TX"\n'
BRIDGE = """version = 1
name = "relay_receive"
mode = "Protected"

[kernel]
tick_hz = 1000
frame_ticks = 40
mpu = true
enforce_permissions = true
recovery = true
irq_bound_ticks = 1
overhead_ticks = 2

[build]
opt = "0"
lto = false
impact = true
lean = true

[[apps]]
name = "bridge"
sources = ["bridge.c"]
rt_class = "HardRt"
flash_bytes = 8192
ram_bytes = 16384
budget_ticks = 30
replenish_ticks = 40
max_block_ticks = 0
recovery = "stop_app"
threads = [
    { entry = "Bridge_Run", priority = 3, stack_bytes = 8192, budget_ticks = 24, replenish_ticks = 40, deadline_ticks = 40, period_ticks = 40 }
]
permissions = [
    { device = "USART2", rights = ["read", "write"], first = 0, last = 0, exclusive = true },
    { device = "CAN1", rights = ["read"], first = 291, last = 291, exclusive = true },
    { device = "CAN1", rights = ["write"], first = 292, last = 292, exclusive = true },
    { device = "I2C2", rights = ["write"], first = 60, last = 60, exclusive = true }
]

[[windows]]
app = "bridge"
start_ticks = 0
length_ticks = 40
"""
ORIGIN = """permissions = [
    { device = "CAN1", rights = ["write"], first = 291, last = 291, exclusive = true },
    { device = "CAN1", rights = ["read"], first = 292, last = 292, exclusive = true }
]
"""


def origin(dest):
    lab_cards.make(dest, "f407ve", "Protected", True)
    system = dest/"system.toml"
    s = system.read_text("ascii")
    require(s.count("supervises =") == 1, "storage client")
    links.write(system, s.replace("supervises =", ORIGIN+"supervises ="))
    file = dest/"control.c"
    source = file.read_text("ascii")
    intro = '#include "ss_config.h"\n#include "relay.h"\n'
    code = (SOURCE/"origin.c").read_text("ascii")
    for old, new in [
        ("} CardReport;", "    RelayReport chain;\n} CardReport;"),
        ("    CARD_TOO_SLOW", "    CARD_TOO_SLOW, CARD_NETWORK"),
        ("void Control_Run(void)", code+"\nvoid Control_Run(void)"),
        ("    CardCheckResult result =", "    RelayResult network = RELAY_OK;\n    CardCheckResult result ="),
        ("        else { result = Card_TryAdvance", """        else if ((network = Origin_Exchange(&s_link_report.chain, round)) != RELAY_OK)
        {
            result = CARD_NETWORK;
        }
        else { result = Card_TryAdvance"""),
        ("    s_link_report.failure =", "    Relay_Commit(&s_link_report.chain, network);\n    s_link_report.failure =")]:
        require(source.count(old) == 1, "card fixture changed")
        source = source.replace(old, new)
    links.write(file, intro+source)


def make(dest, label):
    require(label in TARGETS, "unknown relay endpoint")
    if label == "F4-A":
        origin(dest)
    elif label == "F4-B":
        links.make(dest, "uart_receive")
        (dest/"endpoint.c").unlink()
        (dest/"link_role.h").unlink()
        links.write(dest/"system.toml", BRIDGE)
        shutil.copyfile(SOURCE/"bridge.c", dest/"bridge.c")
    else:
        lab_links.make(dest, "uart_send")
        peer = (SOURCE/"peer.c").read_text("ascii")
        links.write(dest/"endpoint.c", peer.replace("/* USART3 peer adapter */",
                                                   (c.HERE/"links/usart3.inc").read_text("ascii")))
    if label != "F4-C":
        hardware = dest/"hardware.toml"
        content = hardware.read_text("ascii").replace("[pins]\n", "[pins]\n"+CAN_PINS) + CAN
        if label == "F4-B":
            content = content.replace("[pins]\n", '[pins]\nPB10 = "I2C2_SCL"\nPB11 = "I2C2_SDA"\n')
            content += """
[[devices]]
name = "I2C2"
pins = ["PB10", "PB11"]
settings = { init = 1, stepped = 1 }
"""
        links.write(hardware, content)
    shutil.copyfile(SOURCE/"relay.h", dest/"relay.h")
    hw, cfg = c.config(dest)
    require(hw["mcu"] == "STM32F407VET6" and hw["cpu_hz"] == 16000000 and hw["flash_bytes"] == 131072,
            "unexpected clock or flash range")
    if label == "F4-C":
        require(cfg["mode"] == "Standard" and len(cfg["apps"]) == 1 and not cfg["kernel"]["mpu"]
                and not hw.get("devices") and not hw.get("pins"), "dedicated peer only")
        return
    require(cfg["mode"] == "Protected" and cfg["kernel"]["mpu"] and cfg["kernel"]["enforce_permissions"]
            and cfg["build"] == dict(opt="0", lto=False, impact=True, lean=True), "insufficient protection")
    card = label == "F4-A"
    pins = dict(PB8="CAN1_RX", PB9="CAN1_TX")
    pins.update(dict(PC8="SDIO_D0", PC12="SDIO_CK", PD2="SDIO_CMD") if card else
                dict(PA2="USART2_TX", PA3="USART2_RX", PB10="I2C2_SCL", PB11="I2C2_SDA"))
    bus = dict(name="CAN1", pins=["PB8","PB9"], settings=dict(init=1, external=1))
    storage = dict(name="SDIO", pins=["PC8","PC12","PD2"], settings=dict(init=1, read_blocks=1))
    uart = dict(name="USART2", pins=["PA2","PA3"], irq=38, settings=dict(init=1, baud=115200, rx_irq=1))
    oled = dict(name="I2C2", pins=["PB10","PB11"], settings=dict(init=1, stepped=1))
    require(hw["pins"] == pins and hw["devices"] == ([storage, bus] if card else [uart, bus, oled]),
            "wrong peripheral or pin")
    ports = [(a["name"], g["device"], g["rights"], g["first"], g["last"], g["exclusive"])
             for a in cfg["apps"] for g in a.get("permissions", [])]
    require(ports == ([
        ("control", "CAN1", ["write"], 291, 291, True), ("control", "CAN1", ["read"], 292, 292, True),
        ("card", "SDIO", ["read"], 0, 0, True)] if card else [
        ("bridge", "USART2", ["read","write"], 0, 0, True), ("bridge", "CAN1", ["read"], 291, 291, True),
        ("bridge", "CAN1", ["write"], 292, 292, True), ("bridge", "I2C2", ["write"], 60, 60, True)]),
        "unexpected grants")


def context(root, label):
    app, name, count = TARGETS[label]
    ctx = sites.context(root / label, c.describe(make, label), "f407ve", name, count, app)
    if label == "F4-A":
        header = root / label / ".ss/build/app_1/ss_config.h"
        require("#define SS_DEVICE_SDIO UINT16_C(0)" in header.read_text("ascii"), "denied SDIO call changed")
    return ctx


def build(root):
    root.mkdir(exist_ok=False, parents=True)
    for label in TARGETS:
        path = root / label
        make(path, label)
        links.ss("validate", path)
        links.ss("build", path)
        print("PASS", label, context(root, label)["code"][:12], flush=True)

def digest():
    value = 2166136261
    for n in range(1, 49):
        reply = (192 | n) ^ 90
        frame = (83 << 24) | (n << 16) | (reply << 8) | (255 ^ reply)
        value = ((value ^ frame) * 16777619) & 0xffffffff
    return value


def host(root):
    import tempfile
    import subprocess
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        barrier = '__asm__ volatile("dmb" ::: "memory");'
        for f in ("origin.c", "relay.h", "bridge.c", "peer.c"):
            text = (SOURCE/f).read_text("ascii")
            require(text.count(barrier) == int(f == "relay.h"), "barrier moved")
            alias = "s_bridge" if f == "bridge.c" else "s_peer"
            links.write(folder / f, text.replace(barrier, "").replace("s_relay", alias))
        shutil.copyfile(SOURCE/"host.c", folder/"host.c")
        records = []
        for opt in ("-O0", "-O2"):
            program = folder / ("host"+opt+".exe")
            subprocess.run(["gcc", "-std=c11", "-Wall", "-Wextra", "-Wconversion", "-Werror", opt,
                            "-I", folder, "-I", root / "F4-B/.ss/build/app_0", "-I", c.ROOT / "sdk/c/include",
                            folder/"host.c", "-o", program], check=True, timeout=60)
            for scenario in range(16):
                output = subprocess.check_output([program, str(scenario)], timeout=10)
                row = [int(s) for s in output.split()]
                require(len(row) == 5 and row[0] == scenario and
                        (row[1:] == [0, 0, 48, digest()] if scenario < 2 else any(row[1:3])),
                        "unexpected protocol result")
                records.append(row)
        require(records[:16] == records[16:], "optimization-dependent host behavior")
        return records[:16]

BUILDS = c.RECORDS/"relay-builds-v2.json"
RESULT = c.RECORDS/"relay-live.json"
PIN = "1423427ba4b9ae029998285f88ff87bbb1a3f2a649dd9fb1c99c3f5d6ccae47c"
ORIGINAL = "22d074a5c3349261d7c1b0a63207fb143e5cd420856f0f1759ba1b7d10dfdfe2"


def prepared(root):
    builds = {}
    for label in TARGETS:
        ctx = context(root, label)
        row, extra, _, sdk = c.board_delta.inspect(ctx["project"])
        require(sdk == c.lineage.current() and row["elf"] == ctx["code"], "rebuild changed")
        builds[label] = dict(row=row, hex=extra["hex"], binary=extra["bin"], lean=extra["theorems"],
                             ranges=[[hex(a), len(b)] for a, b in ctx["ranges"]])
    return dict(schema="ssrtos-three-f407-1", sdk=c.identity(c.lineage.current()), builds=builds,
                host=host(root), host_source=c.digest(SOURCE/"host.c"), hardware="UNKNOWN")


def check(data):
    require(data["schema"] == "ssrtos-three-f407-1" and data["sdk"] == c.identity(c.lineage.current())
            and data["builds"].keys() == TARGETS.keys() and data["hardware"] == "UNKNOWN"
            and data["host_source"] == c.digest(SOURCE/"host.c") and len(data["host"]) == 16, "build set")
    require(data["host"][:2] == [[k,0,0,48,digest()] for k in (0,1)] and
            [r[:3] for r in data["host"][2:]] == [[i, *p] for i, p in enumerate([
                (3,0), (3,6), (10,0), (8,10), (8,10), (8,12), (8,12), (9,7), (9,5), (3,0), (3,2),
                (8,9), (3,4), (3,8)], 2)], "host control changed")
    plan = {}
    for label, build_row in data["builds"].items():
        expected, hw, cfg = c.describe(make, label)
        r = build_row["row"]
        require(r["source"]["inputs"] == c.identity(dict(project=expected, sdk=c.lineage.current()))
                and r["project"] == expected and r["source"]["toolchain"] in field30.tool_ids()
                and r["mode"] == cfg["mode"] and (r["mode"] == "Standard" or build_row["lean"] > 0)
                and all(c.replay.digest(x) for x in (r["config"], r["elf"], build_row["binary"], build_row["hex"]))
                and r["image"]["flash"] <= hw["flash_bytes"], "fixture or binary mismatch")
        plan[label] = dict(model=hw["mcu"], board=hw["mcu"]+"@"+hw["board"], elf=r["elf"], mode=cfg["mode"],
                           config=r["config"], lean_theorems=build_row["lean"] or None, segments=build_row["ranges"])
    return plan


def review_failure(data, plan):
    """Bind the first failed three-site run and the diagnostic to their own images."""
    import relay_display
    prior = c.read(c.RECORDS / "relay-builds.json")
    failure = c.read(c.RECORDS / "relay-failed.json")
    probe = c.read(c.RECORDS / "relay-display.json")
    require(c.identity(prior) == failure["builds"] == ORIGINAL
            and c.identity(failure) == "1ff86217880281c154d2aa6f4230ff2b16b249bd6674847c83434d732e1fd2ae"
            and c.identity(probe) == "6e348933bce834df0bbcddcb3ae77a5842a107ae59d29f54c52513849f5e1f2a"
            and prior["host"] == data["host"], "lost relay history or changed protocol")
    for label, row in failure["records"].items():
        first, current = (d["builds"][label] for d in (prior, data))
        changed = {k for k, v in current["row"]["project"].items() if first["row"]["project"].get(k) != v}
        require(changed == ({"bridge.c"} if label == "F4-B" else set())
                and first["row"]["project"].keys() == current["row"]["project"].keys()
                and first["row"]["config"] == current["row"]["config"]
                and (first["row"]["elf"] != current["row"]["elf"]) == (label == "F4-B"),
                "unexpected relay change")
        old_plan = dict(plan[label], elf=first["row"]["elf"], segments=first["ranges"], lean_theorems=first["lean"] or None)
        words = after_night.receipt(label, row, old_plan)
        require(words[-10] == {"F4-A": 5, "F4-B": 11, "F4-C": 0}[label]
                and words[-1] == (0 if label == "F4-C" else 0x524c5945), "lost failed endpoint")
        link_check.reject(exchange, label, words)
    steps = relay_display.check(probe)
    require([r[-2] for r in steps] == [-4, -4, -4, -4, -4, 0]
            and all(r[-3] == 0 and r[-1] == 0 for r in steps)
            and max(c.replay.utc(row["sample"]["utc"]) for row in failure["records"].values())
            < c.replay.utc(probe["program"]["observed_utc"]), "display diagnosis changed")


def load():
    data = c.read(BUILDS)
    require(c.identity(data) == PIN, "review the exact builds first")
    plan = check(data)
    review_failure(data, plan)
    return plan


def exchange(label, sample):
    require(len(sample) == TARGETS[label][2] and all(type(x) is int and 0 <= x < 2**32 for x in sample),
            "report size or raw words")
    if label == "F4-A":
        tf_owner.verify(sample[:11], field30.reference()[label])
        require(sample[4] == 48 and 24000 <= sample[9] - sample[8] < 24020, "late card client or lost logs")
    magic, error, tx, rx, checksum, first, last, gap, missed, aux, end = sample[-11:]
    require([magic, error, tx, rx, checksum] == [0x524c5931,0,48,48,digest()] and end == 0x524c5945
            and 0 < first < last and 23000 <= last-first <= 24000 and 480 <= gap < 600 and missed == 0,
            "protocol, continuity or budget failure on " + label)
    if label != "F4-C":
        require(aux == (48 if label == "F4-B" else 0), "incomplete OLED updates")
    return dict(exchanges=rx, elapsed=last-first, max_gap=gap, missed=missed, auxiliary=aux)


def interrupted(plan, next_utc):
    # There was no completed program receipt. Treat the two matching blank
    # reads only as a diagnostic. Start a separate run after a full program.
    failure = c.read(c.RECORDS / "relay-interrupted.json")
    before = c.read(c.RECORDS / "relay-display.json")
    audit = failure["audit"]
    spans = plan["F4-C"]["segments"]
    require(c.identity(failure) == "16fa79038a7b4b2b2571c812da597a34ef5d44b0ec6d980ea75b8275b3a94134"
            and failure["builds"] == PIN and audit["elf"] == plan["F4-C"]["elf"]
            and audit["site"] == "F4-C" and audit["bound"] and audit["unprotected"] and audit["copies"] == 2
            and [q["size"] for q in audit["segments"]] == [size for _, size in spans]
            and all(q["blank"] and q["mismatches"] > 0 for q in audit["segments"])
            and c.replay.utc(before["sample"]["utc"]) < c.replay.utc(failure["last_error_utc"])
            < c.replay.utc(audit["utc"]) < next_utc, "missing or reused interrupted programming attempt")


def validate(data, plan):
    records = data["records"]
    require(data.keys() == {"schema", "records", "builds"} and data["schema"] == "ssrtos-three-f407-run-1"
            and data["builds"] == PIN and records.keys() == TARGETS.keys(), "run set")
    order = []
    results = {}
    for label in ("F4-C", "F4-B", "F4-A"):
        row = records[label]
        require(row.keys() == {"program","sample"}, "unexpected fields")
        sample = after_night.receipt(label, row, plan[label])
        results[label] = exchange(label, sample)
        order.append(c.replay.utc(row["program"]["observed_utc"]))
    interrupted(plan, order[0])
    require(order == sorted(order)
            and (order[-1]-order[0]).total_seconds() < 240
            and all((c.replay.utc(v["sample"]["utc"])-order[-1]).total_seconds() >= 24
                    for v in records.values()), "unrelated or early observations")
    return results


def controls(data, plan):
    rejected = 0
    for label in plan:
        for field, val in (("config", "0"*64), ("elf","0"*64), ("verified", False)):
            bad = deepcopy(data)
            bad["records"][label]["program"][field] = val
            rejected += link_check.reject(validate, bad, plan)
        for index in (-11,-10,-9,-8,-7,-6,-5,-4,-3,-1):
            bad = deepcopy(data)
            bad["records"][label]["sample"]["words"][index] ^= 0x80000000
            rejected += link_check.reject(validate, bad, plan)
    for label, index in (("F4-B",-2), ("F4-A",3), ("F4-A",4), ("F4-A",6), ("F4-A",7)):
        bad = deepcopy(data)
        bad["records"][label]["sample"]["words"][index] ^= 1
        rejected += link_check.reject(validate, bad, plan)
    return rejected


def collect(folder):
    return dict(schema="ssrtos-three-f407-run-1", builds=PIN,
                records={label:{suffix:c.read(folder/(label+"-"+suffix+".json")) for suffix in ("program","sample")}
                         for label in TARGETS})


def execute(root, target_file, output):
    plan = load()
    mapping = sites.validate(c.read(target_file))
    bound, programs = {}, {}
    # Complete all offline checks before the dedicated UART peer starts its timer.
    for label in ("F4-C", "F4-B", "F4-A"):
        ctx = sites.bind(context(root, label), label, mapping[label])
        require(ctx["code"] == plan[label]["elf"] and ctx["config"] == plan[label]["config"]
                and ctx["confirm"] == plan[label]["board"], "different relay build")
        bound[label] = ctx
    for ctx in bound.values():
        sites.check_live(ctx)
    output.mkdir(parents=True, exist_ok=False)
    start = time.monotonic()
    for label, ctx in bound.items():
        require(time.monotonic()-start < 180, "preparation exceeded peer timeout margin")
        programs[label] = sites.program(ctx)
        c.write_new(output/(label+"-program.json"), programs[label])
        print("verified", label, ctx["code"][:12], flush=True)
    time.sleep(29)
    # Each final capture is independent. A probe error must not suppress other records.
    missing = []
    for label in ("F4-A", "F4-B", "F4-C"):
        try:
            sample = sites.collect(bound[label], programs[label])
        except (OSError, RuntimeError, ValueError) as exc:
            missing.append(label)
            c.write_new(output/(label+"-error.json"), dict(error=type(exc).__name__))
            continue
        c.write_new(output/(label+"-sample.json"), sample)
        print(label, sample["words"][-11:], flush=True)
    require(not missing, "incomplete captures on " + " ".join(missing))
    print(validate(collect(output), plan))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--build", type=Path)
    action.add_argument("--prepare", type=Path)
    action.add_argument("--program-and-run", type=Path)
    action.add_argument("--collect", type=Path)
    action.add_argument("--replay", action="store_true")
    parser.add_argument("--targets", type=Path)
    parser.add_argument("--output", type=Path)
    opt = parser.parse_args()
    require(bool(opt.targets) == bool(opt.program_and_run)
            and bool(opt.output) == bool(opt.prepare or opt.program_and_run or opt.collect), "explicit action required")
    if opt.build:
        build(opt.build.resolve())
    elif opt.prepare:
        result = prepared(opt.prepare.resolve())
        review_failure(result, check(result))
        c.write_new(opt.output, result)
        print("CHECK builds", c.identity(result))
    elif opt.program_and_run:
        execute(opt.program_and_run.resolve(), opt.targets, opt.output)
    else:
        expected = load()
        print("PASS", len(expected), "relay builds, 32 host trials. Physical trials are separate.")
        if opt.collect or opt.replay:
            result = collect(opt.collect) if opt.collect else c.read(RESULT)
            print(validate(result, expected))
            print("PASS", controls(result, expected), "rejections")
            if opt.collect:
                c.write_new(opt.output, result)
