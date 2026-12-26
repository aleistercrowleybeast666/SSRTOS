"""Optional external CAN telemetry for two isolated F407 nodes. No board access."""
from pathlib import Path
import argparse

import alpha_support as c
from alpha_support import require
import mix

ROLES = {"F4-A": (291, 292), "F4-B": (292, 291)}
FIELDS = "magic commit attempted accepted busy errors received bad duplicate gaps backwards first last initial recent silence peak tail".split()


def adapt(folder, role):
    tx, rx = ROLES[role]
    path = folder / "hardware.toml"
    pins = """
[pins]
PB8 = "CAN1_RX"
PB9 = "CAN1_TX"

[[devices]]
name = "CAN1"
pins = ["PB8","PB9"]
settings = { init = 1, external = 1 }
"""
    path.write_text(path.read_text("ascii")+pins, "ascii", newline="\n")
    path = folder / "system.toml"
    body = path.read_text("ascii")
    grant = "permissions = [\n" + ",\n".join(
        f'    {{ device = "CAN1", rights = ["{right}"], first = {i}, last = {i}, exclusive = true }}'
        for right, i in [("write", tx), ("read", rx)]) + "\n]\n"
    mark = 'supervises = ["worker"]'
    require(body.count(mark) == 1, "missing single supervisor")
    path.write_text(body.replace(mark, grant+mark), "ascii", newline="\n")
    path = folder / "supervisor.c"
    body = path.read_text("ascii")
    for mark, append in [("static volatile MixReport s_mix_report;", '\n#include "duplex.inc"'),
                         ("        Supervisor_Log(n);", "\n        Duplex_Step(n);")]:
        require(body.count(mark) == 1, "unknown publication")
        body = body.replace(mark, mark+append)
    path.write_text(body, "ascii", newline="\n")
    add = (c.HERE / "can/duplex.inc").read_text("ascii")
    (folder / "duplex.inc").write_text(add.replace("@TX@", str(tx)).replace("@RX@", str(rx)), "ascii", newline="\n")


def make(folder, role):
    mix.make(folder, "f407ve", True)
    adapt(folder, role)


def check_counters(frame):
    """A valid double commit cannot detect substitutions in an unrelated word."""
    n = frame["attempted"]
    tx_errors = n - frame["accepted"] - frame["busy"]
    rx_errors = frame["errors"] - tx_errors
    require(0 < n < 1 << 24 and 0 <= tx_errors <= n and 0 <= rx_errors <= n
            and frame["received"] + frame["bad"] + rx_errors <= 3*n, "CAN transmission counters")
    received = frame["received"]
    if not received:
        require(not any(frame[k] for k in ("first", "last", "initial", "recent", "silence", "peak",
                                            "duplicate", "gaps", "backwards")), "unexpected empty CAN history")
        return
    first, recent = frame["initial"], frame["recent"]
    require(1 <= first <= recent <= n and 1 <= frame["first"] < 1 << 24 and 1 <= frame["last"] < 1 << 24
            and received <= 3*(recent-first+1) and frame["duplicate"]+frame["backwards"] < received
            and n-recent == frame["silence"] <= frame["peak"] <= n-first, "CAN receive counters")
    if not frame["backwards"]:
        require(frame["last"] - frame["first"] == received - 1 + frame["gaps"] - frame["duplicate"],
                "inconsistent CAN sequence")


def parse(record):
    result = dict(zip(FIELDS, record["duplex"], strict=True))
    require(all(type(n) is int and 0 <= n <= 0xffffffff for n in result.values()) and
            result["magic"] == 0x44555058 and
            result["attempted"] == result["commit"] == result["tail"] == record["job"][3]
            and result["accepted"] + result["busy"] <= result["attempted"]
            and result["received"] <= 3*result["attempted"] and result["recent"] <= result["attempted"],
            "incomplete external link counters")
    check_counters(result)
    return result


def group(packets):
    """Independent CAN observations. A missing packet cannot validate a link."""
    results = []
    for block in packets:
        if len(block) != 18:
            continue
        try:
            parse({"duplex": block, "job": [0, 0, 0, block[1]]})
        except ValueError:
            continue
        results.append(block)
    row = dict(valid=len(results), total=len(packets), digest=c.identity(packets))
    if results:
        row.update(first=results[0], last=results[-1])
    return row


if __name__ == "__main__":
    import diagnostic as diag
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("parent", type=Path)
    p.add_argument("instance", choices=ROLES)
    p.add_argument("--port-sdk", action="store_true", help="pinned post-Alpha bench inputs")
    args = p.parse_args()
    dest = args.parent.resolve() / ("diag_" + args.instance)
    diag.stage(dest, "f407ve", ports=args.port_sdk)
    adapt(dest / "project", args.instance)
    diag.command(dest, "build")
    out, image, _ = diag.checked(dest, "f407ve", duplex=args.instance, ports=args.port_sdk)
    print("PASS", args.instance, image["elf_sha256"])
