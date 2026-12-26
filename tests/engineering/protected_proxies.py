"""Replay existing Protected app self-tests on reset ports' CPU proxies.
No probe, physical peripherals or hardware time assertions.
"""
import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import shutil
import subprocess
import tomllib

from tier_b_lab import ROOT, run_ss, save, sha
from protected_ports import check_stacks

BASELINE = "STM32G0B1RET6"
PROXIES = {
    BASELINE: "mps2-an385",
    "STM32F207ZGT6": "mps2-an385",
    "STM32L496RGT6": "mps2-an386",
    "STM32F746ZGT6": "mps2-an500",
    "STM32H563ZIT6": "mps2-an505",
}
CASES = ("protected_memory", "protected_access", "protected_recovery", "protected_timing")


def baseline_faults(folder, name):
    """M0+ exposes HardFault only. Never infer a CFSR, MMFAR or verified PC."""
    f = folder/"supervisor.c"
    src=f.read_text("utf8")
    if name=="protected_memory":
        start=src.index("        if (f.app == SS_APP_BOUNDS)")
        end=src.index("        seen |=", start)
        src=src[:start]+"""        if (f.kind != 3u || f.status != 0u || f.address != 0u || f.pc != 0u ||
            (f.app == SS_APP_STACK &&
             (f.sp < 0x20013100u - 128u || f.sp >= 0x20013100u + 128u)))
        {
            ss_arch_simulation_end(21u);
        }
"""+src[end:]
    elif name in ("protected_access", "protected_recovery"):
        v = "fault" if name=="protected_access" else "f"
        for old, new in [
            (f"{v}.kind != 6u",f"{v}.kind != 3u"),
            (f"({v}.status & (1u << 16)) == 0u",f"{v}.status != 0u || {v}.address != 0u"),
            (f"{v}.pc == 0u",f"{v}.pc != 0u")]:
            assert src.count(old)==1, old
            src=src.replace(old,new)
    f.write_text(src,"utf8",newline="\n")


def prepare(folder, part, name):
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / (part + "-" + name)
    run_ss(["new", p, "protected_app", "--mcu", part, "--shared-sdk"])
    # Use the same 128 KiB SRAM as the fixture. Validate declared capacity
    # before changing the configured image space, never edit target facts.
    hw = p/"hardware.toml"
    raw = hw.read_text("utf8")
    cfg = tomllib.loads(raw)
    assert cfg["target"]["ram_max_bytes"] >= 131072, "fixture needs 128 KiB contiguous RAM"
    assert cfg["target"]["flash_max_bytes"] >= 524288, "fixture needs 512 KiB code space"
    raw = re.sub(r"(?m)^ram_bytes = [0-9]+$", "ram_bytes = 131072", raw)
    raw = re.sub(r"(?m)^flash_bytes = [0-9]+$", "flash_bytes = 524288", raw)
    hw.write_text(raw, "utf8", newline="\n")
    for f in (ROOT/"examples"/name).iterdir():
        if f.is_file() and f.name != "hardware.toml":
            shutil.copyfile(f, p/f.name)
    if name=="protected_memory" and PROXIES[part]=="mps2-an505":
        for f in ("kernel_read.c", "peer_read.c", "supervisor.c"):
            src=p/f
            data=src.read_text("utf8").replace("0x200", "0x380")
            if f=="supervisor.c":
                # AN505 uses PSPLIM above the MPU guard. Accept only STKOF
                # in a UsageFault, still check the exact stack and containment.
                old="f.kind != 4u || (f.status & 0x12u) == 0u"
                assert data.count(old)==1
                data=data.replace(old, "f.kind != 6u || (f.status & (1u << 20)) == 0u")
            src.write_text(data,"utf8",newline="\n")
    if part == BASELINE:
        baseline_faults(p,name)
    return p


def check(folder, pair):
    part, name = pair
    p = prepare(folder, part, name)
    result = run_ss(["test",p])
    out=p/".ss/simulation"
    log=(out/"simulation.log").read_text("utf8")
    assert result["mode"]=="Protected" and result["image"]=="IMAGE_CONSISTENT"
    assert result["verification"]["status"]=="PASS" and result["lean_theorems"] > 0
    assert result["verification"]["scopes"]["platform"]=="N/A"
    assert result["simulation"] == log
    assert b"ss_table_COMPARE" not in (out/"firmware.elf").read_bytes()
    assert PROXIES[part] in log and "RESULT 0 FAULTS " in log
    faults=list(map(int,re.findall(r"(?m)^FAULT [0-9]+ kind=([0-9]+)",log)))
    guard = 256 if part == BASELINE else 32
    headroom = check_stacks(json.loads((out/"image.json").read_bytes()),
                            json.loads((out/"report.json").read_bytes())["lean"],
                            tomllib.loads((p/"system.toml").read_text("utf8")), guard)
    if part==BASELINE:
        count = dict(protected_memory=4, protected_recovery=3, protected_access=1, protected_timing=0)
        assert faults==[3]*count[name],faults
    elif name=="protected_memory":
        assert faults==[4,4,6,6 if PROXIES[part]=="mps2-an505" else 4],faults
    row=dict(mcu=part, machine=PROXIES[part], example=name, status="PASS", faults=faults,
        guard=guard, stack_user_capacity=headroom,
        threads=len(re.findall(r"(?m)^THREAD ",log)), model_checks=result["lean_theorems"],
        hardware=sha(p/"hardware.toml"), system=sha(p/"system.toml"), elf=sha(out/"firmware.elf"),
        binary=sha(out/"firmware.bin"), log=sha(out/"simulation.log"))
    print("PASS",part,name,faults,flush=True)
    # Keep failures in the local diagnostics directory, discard successful scratch builds.
    assert p.parent == folder and folder.parent == ROOT/"target" and p.resolve() == p
    shutil.rmtree(p)
    return row


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--part",choices=tuple(PROXIES),action="append")
    parser.add_argument("--example",choices=CASES,action="append")
    parser.add_argument("--out",type=Path)
    parser.add_argument("--jobs",default=2,type=int)
    args=parser.parse_args()
    assert not args.out or not args.out.exists()
    assert 1<=args.jobs<=4
    from tempfile import mkdtemp
    scratch=Path(mkdtemp(prefix="proxy-",dir=ROOT/"target"))
    print("Local diagnostics",scratch.name,flush=True)
    pairs=[(part,name) for name in (args.example or CASES) for part in (args.part or PROXIES)]
    results,errors=[],[]
    with ThreadPoolExecutor(args.jobs) as pool:
        pending=[(pair,pool.submit(check,scratch,pair)) for pair in pairs]
        for pair,job in pending:
            try:
                results.append(job.result())
            except Exception as e:
                import traceback
                print("FAIL",*pair,str(e)[:540],flush=True)
                traceback.print_tb(e.__traceback__,limit=-3)
                errors.append(pair)
    if not errors:
        scratch.rmdir()
    qemu=subprocess.check_output(["qemu-system-arm","--version"],text=True).splitlines()[0]
    save(args.out,__file__,dict(qemu=qemu, results=results, incomplete=errors,
         boundary="CPU proxy, synthetic ticks, remapped address space. No target timing or peripheral evidence."))
    return int(bool(errors))


if __name__=="__main__":
    raise SystemExit(main())
