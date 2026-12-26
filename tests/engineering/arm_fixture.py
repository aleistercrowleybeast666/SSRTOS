"""Host checks for new capability slices. All writes confined to disposable ARM projects."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from port_baseline import ROOT, sha, cli
sys.path.insert(0, str(ROOT / "tests/host"))
from image_check import alter, execute
import struct

EXE = ROOT / ("target/debug/ss.exe" if os.name == "nt" else "target/debug/ss")
VERIFY = EXE.with_name("ss-verify" + EXE.suffix)
BOARDS = {"f407": "examples/stepped_io", "g474":"tests/hardware/g474", "h743":"tests/hardware/h743",
          "f103":"tests/hardware/f103"}


def need(check, reason):
    if not check:
        raise ValueError(reason)


def device_source(board):
    path = ROOT / BOARDS[board] / "hardware.toml"
    lines = path.read_text("utf8").splitlines()
    return "\n".join(line for line in lines[:next(i for i, l in enumerate(lines) if l.startswith("["))]
                      if not line.startswith("#")).strip() + "\n"


def policy(name, source, grants, protected):
    app = ""
    window = ""
    thread = ""
    kernel = ""
    if protected:
        kernel = """frame_ticks = 50
mpu = true
recovery = true
irq_bound_ticks = 1
overhead_ticks = 2
"""
        app = """flash_bytes = 32768
ram_bytes = 32768
budget_ticks = 30
replenish_ticks = 50
max_block_ticks = 0
recovery = "stop_app"
"""
        window = """
[[windows]]
app = "client"
start_ticks = 0
length_ticks = 50
"""
        thread = ", budget_ticks = 20, replenish_ticks = 50, period_ticks = 50, deadline_ticks = 50"
    return f"""version = 1
name = "{name}"
mode = "{'Protected' if protected else 'Standard'}"

[kernel]
tick_hz = 1000
enforce_permissions = true
{kernel}
[build]
opt = "{'0' if protected else 's'}"
lto = false
lean = {str(protected).lower()}
impact = {str(protected).lower()}

[[apps]]
name = "client"
sources = ["{source}"]
{app}threads = [{{ entry = "Client_Run", priority = 2, stack_bytes = 16384{thread} }}]
permissions = [
{grants}
]
{window}"""


def command(*args, reject=None):
    if args and args[0]=="new" and not {"--shared-sdk","--embed-sdk"}.intersection(args):
        args=(*args,"--shared-sdk")
    p = subprocess.run([EXE, *args, "--json"], cwd=ROOT, capture_output=True, timeout=400)
    result = json.loads(p.stdout)
    if reject is None:
        need(result["ok"] and not p.returncode, str(result)[:900])
        return result["data"]
    need(not result["ok"] and p.returncode and reject in str(result), (args[0], reject, str(result)[:440]))


def table(image,name):
    data=image.read_bytes()
    elf=execute("arm-none-eabi-nm","-S",image)
    syms=[r.split()[:2] for r in elf.splitlines() if r.endswith(" ss_table_"+name)]
    need(len(syms)==1,name)
    addr,size=[int(x,16) for x in syms[0]]
    start=struct.unpack_from("<I",data,28)[0]
    step,count=struct.unpack_from("<HH",data,42)
    for idx in range(count):
        kind,offset,base,_,length=struct.unpack_from("<5I",data,start+step*idx)
        if kind==1 and base<=addr and addr+size<=base+length:
            pos=offset+addr-base
            return data[pos:pos+size]
    raise ValueError("table outside image")


def tamper(path, table, deltas, expected):
    out = path / ".ss/build"
    snapshot = {name:(out/name).read_bytes() for name in ("firmware.elf","firmware.bin","firmware.hex")}
    symbols=subprocess.check_output(["arm-none-eabi-nm","-S",out/"firmware.elf"]).decode()
    sizes=[int(parts[1],16) for row in symbols.splitlines()
           if len(parts:=row.split())==4 and parts[-1]=="ss_table_"+table]
    need(len(sizes)==1 and all(0<=i<sizes[0] for i in deltas),("mutation outside table",table,deltas,sizes))
    try:
        for offset in deltas:
            alter(out, snapshot["firmware.elf"],"ss_table_"+table,offset)
            r = subprocess.run([VERIFY, path], cwd=ROOT, capture_output=True, timeout=60)
            messages=expected[offset] if isinstance(expected,dict) else (expected,)
            reason=r.stderr.decode("utf8","replace")
            need(r.returncode and any(m in reason for m in messages),(table, offset, r.stderr[:200]))
    finally:
        for key, content in snapshot.items():
            (out/key).write_bytes(content)
    return len(deltas)


def build(path, files, table=None, record=False):
    path.mkdir(exist_ok=True)
    for name,body in files.items():
        (path/name).write_text(body,encoding="utf8",newline="\n")
    initial = {p.name:sha(p) for p in sorted(path.iterdir()) if p.is_file()}
    result = cli(EXE,"build",path)
    verified = cli(EXE,"verify",path)
    out = path/".ss/build"
    protected = result["mode"]=="Protected"
    assessment = command("assess",path)
    need(verified["verification"]["status"]=="PASS" and verified["verification"]["scope"]=="artifact" and
         verified["elf_sha256"]==sha(out/"firmware.elf") and verified["bin_sha256"]==sha(out/"firmware.bin")
         and assessment["physical"]["status"]=="UNKNOWN" and assessment["artifact"]["status"]=="PASS"
         and assessment["protected_evidence"]["status"]==("PASS" if protected else "UNKNOWN"),
         {k: assessment.get(k) for k in ("part", "artifact", "diagnostic", "protected_evidence", "physical")})
    count=tamper(path,*table) if table else 0
    if record:
        source=path/next(n for n in files if n.endswith((".c",".rs")))
        raw=source.read_bytes()
        try:
            source.write_bytes(raw+b"\n// user change\n")
            changed=command("assess",path)
            need(changed["artifact"]["status"]!="PASS" and changed["protected_evidence"]["status"]!="PASS",
                 "stale artifact qualified")
        finally:
            source.write_bytes(raw)
    mcu = json.loads((out/"resolved.json").read_bytes())["hardware"]["mcu"]
    report = dict(inputs=initial, mcu=mcu, mode=result["mode"], flash=result["flash_programmed"],
                  ram=result["ram_reserved"], elf=verified["elf_sha256"], binary=verified["bin_sha256"],
                  artifact="PASS", hardware="UNKNOWN", theorem_count=verified["lean_theorems"],
                  stale_rejected=record,mutations_rejected=count)
    print("PASS",path.name,mcu,result["mode"],report["flash"],report["ram"],count,"mutations",flush=True)
    return report


def suite(cases, worker, out, jobs=2):
    if out and out.exists():
        raise ValueError("select a new report file")
    with TemporaryDirectory(prefix="ss-native-") as name,ThreadPoolExecutor(max_workers=jobs) as pool:
        results=dict(zip(cases,pool.map(lambda key:worker(Path(name)/key,key),cases)))
    if out:
        payload=dict(schema=1,cli=sha(EXE),verifier=sha(VERIFY),scope="real ARM cross-build and replay only",results=results)
        with out.open("x", encoding="utf8",newline="\n") as f:
            json.dump(payload,f,sort_keys=True,indent=2)
            f.write("\n")
