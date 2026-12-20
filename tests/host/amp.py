"""Actual RV32 dual-hart M-mode execution and negative cases. No probe."""
from pathlib import Path
import json
import os
import struct
import subprocess
import tempfile

from editor import run, ROOT

VERIFIER = Path(os.environ.get("SSRTOS_VERIFIER", ROOT / "target/debug/ss-verify"))

def check(directory):
    p = directory / "two_harts"
    inspect = run("port","new",p,"--mcu","QEMU_RV32_VIRT","--level","arch")["inspection"]
    assert inspect["configuration_valid"] and "arch/riscv" in inspect["candidates"]
    assert "arch/arm" not in inspect["candidates"] and inspect["hardware_status"] == "UNKNOWN"
    original = (p/"system.toml").read_text()
    hw = (p/"hardware.toml").read_text()
    def invalid(file, raw, before, after, expected):
        assert before in raw
        file.write_text(raw.replace(before,after,1))
        run("validate",p,error=expected)
        file.write_text(raw)
    invalid(p/"hardware.toml",hw,"cpu_hz = 10000000","cpu_hz = 20000000","SS203")
    for old,new,code in [
        ('"Standard"','"Protected"',"SS407"),
        ('cpu = 1','cpu = 2',"SS308"),
        ('cpu = 1','cpu = 0',"SS330"),
        ('capacity = 4','capacity = 3',"SS330"),
        ('stack_bytes=2048','stack_bytes=2056',"SS330"),
        ('opt = "s"','lean = true\nopt = "s"',"SS330"),
    ]:
        invalid(p/"system.toml",original,old,new,code)
    for action in ("flash","monitor","debug"):
        run(action,p,error="SS722")
    run("build",p,error="SS531")
    assert run("generate",p)["compiled"] is False
    profile=json.loads((p/".ss/generated/cpu.json").read_bytes())
    assert [t["cpu"] for t in profile["threads"]]==[0,0,1,1] and not profile["migration"]
    assert profile["max_ipi_latency"] is None and not profile["wireless_enabled"]
    assert "RV32 virt" in run("port","test",p)["simulation"]["simulation"]
    out=p/".ss/simulation"
    report=run("report",p,"--simulation")
    assert report["status"]=="STANDARD_EXPERIMENTAL" and report["verification"]["status"] == "PASS"
    assert report["image"]["ram"]["msp"]==32768 and report["image"]["cores"]==2
    assert report["image"]["ram"]["thread_stacks"]==6144
    verify=run("verify",p,"--simulation")
    print("PASS two-hart RV32 port, 512 round trips, stack layout, IPI, preemption, timeout, notifications and denial",flush=True)
    previous=verify["bin_sha256"]
    assert "RV32 virt" in run("test",p)["simulation"]
    assert run("verify",p,"--simulation")["bin_sha256"]==previous
    # Legal simultaneous supply. Overlap is prohibited within one CPU.
    frame=original.replace("[kernel]","[kernel]\nframe_ticks = 8") + """
[[windows]]
app = "origin"
start_ticks = 0
length_ticks = 6
[[windows]]
app = "worker"
start_ticks = 0
length_ticks = 6
"""
    invalid(p/"system.toml",frame,'app = "worker"','app = "origin"',"SS307")
    assert "RV32 virt" in run("test",p)["simulation"]
    assert run("verify",p,"--simulation")["bin_sha256"]!=previous
    # Modify only the app binding, leaving the configuration digest alone.
    # The independent decoder must fail on the descriptors before reading BIN.
    path=out/"firmware.elf"
    raw=bytearray(path.read_bytes())
    start=struct.unpack_from("<I",raw,32)[0]
    size,n,strings=struct.unpack_from("<HHH",raw,46)
    names=struct.unpack_from("<I",raw,start+strings*size+16)[0]
    for at in range(start,start+n*size,size):
        name=names+struct.unpack_from("<I",raw,at)[0]
        if raw[name:].split(b"\0",1)[0]==b".ss_tasks":
            offset=struct.unpack_from("<I",raw,at+16)[0]
            assert raw[offset+13]==0
            raw[offset+13]=1
            break
    else:
        raise AssertionError("missing task table")
    path.write_bytes(raw)
    tamper=subprocess.run([VERIFIER,p,"simulation"],capture_output=True)
    assert tamper.returncode==4 and b"thread binding" in tamper.stderr, tamper
    print("PASS repeated BIN, parallel windows, unsupported feature rejection and changed CPU assignment",flush=True)

if __name__=="__main__":
    with tempfile.TemporaryDirectory(prefix="amp build ") as name:
        check(Path(name))
