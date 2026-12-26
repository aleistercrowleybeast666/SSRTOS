"""Bind reviewed pin-free diagnostic images to the post-Alpha input set. No probe access."""
import argparse
from pathlib import Path
import alpha_support as c
import bench_sites as sites
import diagnostic as diag
import night
import port_inputs as ports


def refuse(fn):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError("unexpected bench acceptance")


def inspect(parent, board):
    ctx = night.preflight(board, parent, "dryunit", ports=True)
    plan = night.command(ctx)
    model = c.prepare.BOARDS[board][0]
    fixture = dict(profile=board, probe="dryunit", uid=[1, 2, 3])
    bound = sites.bind(ctx, "test", fixture)
    hw, sys = c.config(ctx["project"])
    row = ctx["binding"]
    if not __debug__:
        raise RuntimeError("enable assertions")
    assert hw["board"] == "SWD-PLL" and hw["mcu"] == model and hw["flash_bytes"] == 131072
    assert not hw.get("pins") and not hw.get("devices") and not hw.get("dcache")
    assert hw["cpu_hz"] == (96000000 if board == "f407ve" else 128000000)
    assert sys["mode"] == "Protected" and sys["kernel"]["tick_hz"] == 500
    assert sys["kernel"]["frame_ticks"] == 40 and sys["kernel"]["mpu"] and sys["kernel"]["recovery"]
    assert sys["build"] == dict(opt="0", lean=True, lto=False, impact=True)
    assert [a["name"] for a in sys["apps"]] == ["worker", "supervisor"]
    assert row["verified"] == "PASS" and row["lean"] > 0 and row["charge"] * 1000 == hw["cpu_hz"]
    clock = c.read(ctx["project"] / ".ss/build/image.json")["time_enforcement"]
    assert clock["forced_compare_vector"] and clock["irq"] == 50 and clock["source"] == "TIM5_CH1"
    assert clock["unit_counts"] == row["charge"] and clock["hardware_status"] == "UNKNOWN"
    assert "reset_port_binding" not in clock and clock["proven_stop_bound"] is None
    command = sites.narrow(plan, bound)[-1]
    gate = command.index("reset halt")
    locked = command.index("echo SS_BOUND")
    write = command.index("flash write_image erase firmware.elf")
    assert gate < locked < write and all(g in command[gate:locked] for g in sites.guards(bound))
    other = "h743zi" if board == "f407ve" else "f407ve"
    assert not diag.matching_tools(other, row["toolchain"], True)
    assert row["inputs"] == c.identity(dict(sdk=diag.inputs(board, ports=True), project=c.files(ctx["project"])))
    refuse(lambda: diag.inputs(board, archived=True, ports=True))
    refuse(lambda: diag.inputs("g474rc", ports=True))
    refuse(lambda: sites.bind(ctx, "other", dict(fixture, profile=other)))
    refuse(lambda: sites.validate(dict(A=fixture, B=dict(fixture, probe="second"))))
    refuse(lambda: sites.validate(dict(A=fixture, B=dict(fixture, uid=[4, 5, 6]))))
    refuse(lambda: sites.narrow(dict(plan, board="other"), bound))
    refuse(lambda: sites.narrow(dict(plan, dry_run=False), bound))
    refuse(lambda: sites.narrow(dict(plan, command=plan["command"][:-1]), bound))
    refuse(lambda: night.validate(dict(schema=ports.SCHEMA, seconds=60, period=10, source="0"*64)))
    print("PASS", board, row["elf"][:16], row["lean"], "checks, bounded dry run and negative controls", flush=True)
    return dict(board=model, cpu_hz=hw["cpu_hz"], timer=clock, binding=row, status="PASS")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--parent", type=Path, required=True)
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    if not __debug__:
        raise SystemExit("enable Python assertions")
    parent = args.parent.resolve(strict=True)
    sdk = ports.inputs()
    prior = list(c.lineage.snapshots())[-1]
    assert prior.keys() <= sdk.keys() and c.identity(prior) == c.lineage.CAN_PLL
    results = {b: inspect(parent, b) for b in ("f407ve", "h743zi")}
    if args.out:
        c.write_new(args.out, dict(schema=1, test=c.digest(Path(__file__)), source=ports.PIN,
                  cli=ports.TOOLS, historical=c.identity(prior), current=c.identity(sdk),
                  files=len(sdk), changed=sum(prior[k] != sdk[k] for k in prior),
                  added=len(sdk) - len(prior), results=results, physical="NOT RUN"))


if __name__ == "__main__":
    main()
