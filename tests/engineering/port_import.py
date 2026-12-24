"""Exercise user inputs, typed side effects, local generator history and eligibility. No probe access."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/stm32"))
from inventory import require
from cmsis import Constants
from silicon import load

SVD = """<device><name>Fixture</name><version>1</version><size>32</size><peripherals>
<peripheral><name>USART2</name><baseAddress>0x40004400</baseAddress>
<interrupt><name>USART2</name><value>38</value></interrupt>
<registers>
<register><name>FLAGS</name><addressOffset>0x4</addressOffset><resetValue>0</resetValue>
<modifiedWriteValues>oneToClear</modifiedWriteValues><fields>
<field><name>DONE</name><bitOffset>3</bitOffset><bitWidth>1</bitWidth></field>
</fields></register>
<register><name>QUEUE</name><addressOffset>8</addressOffset><access>read-only</access>
<readAction>clear</readAction></register>
<register><name>RAW</name><addressOffset>12</addressOffset></register>
</registers></peripheral>
<peripheral derivedFrom="USART2"><name>USART3</name><baseAddress>0x40004800</baseAddress></peripheral>
</peripherals></device>"""
PATCH = """part = "STM32F407VGT6"
schema = 1
reference = "synthetic test only"
license = "MIT"
[registers."USART2.FLAGS"]
reference = "fixture section 1"
offset = 4
operation = "w1c"
mask = 8
reserved_zero = true
[registers."USART2.QUEUE"]
reference = "fixture section 2"
offset = 8
operation = "clear-on-read"
"""
MODEL = """
extern crate regs;
#[derive(Default)]
struct Memory { reads:u16, writes:u16 }
impl regs::Io for Memory {
    fn read32(&mut self, address:u32)->u32 {
        assert_eq!(address,0x40004408);
        self.reads+=1;
        37
    }
    fn write32(&mut self, address:u32, value:u32) {
        assert_eq!((address,value),(0x40004404,8));
        self.writes+=1;
    }
}
fn main(){
    use regs::ip_usart2::{reg_flags,reg_queue};
    let mut io=Memory::default();
    assert_eq!(reg_flags::clear_flags(&mut io,1),Err(regs::AccessError::ReservedBits));
    assert_eq!(reg_flags::clear_flags(&mut io,8),Ok(()));
    assert_eq!((io.writes,io.reads),(1,0));
    assert_eq!(reg_queue::take_and_clear(&mut io),37);
    assert_eq!(io.reads,1);
}
"""


def tool(*args, where=None):
    subprocess.run(args, check=True, timeout=150, cwd=where)


def cli(*args, error=None):
    sub = subprocess.run([CLI, *args, "--json"], cwd=ROOT, timeout=210, capture_output=True)
    reply = json.loads(sub.stdout)
    if error:
        require(not reply["ok"] and reply["code"] == error and sub.returncode, "missing rejection " + error)
    else:
        require(reply["ok"] and sub.returncode == 0, reply.get("message", "CLI failed")[:500])
        return reply["data"]


def compile_sources(folder, work, target="thumbv7em-none-eabihf"):
    for file in folder.glob("*.rs"):
        tool("rustc", "--edition=2021", "-Dwarnings", "--crate-type", "lib", "--target", target, file,
             "-o", work / "tmp.rlib")
    tool("arm-none-eabi-gcc", "-Wall", "-Werror", "-x", "c", "-fsyntax-only", folder/"ss_chip.h")


def negative(work):
    inputs = work / "model.svd"
    patch = work / "rules.toml"
    folder = work / "可迁移 工程"
    inputs.write_text(SVD, "utf8")
    patch.write_text(PATCH, "utf8")
    params = ("stm32", "generate", "--mcu", "STM32F407VGT6", "--no-db", "--svd", inputs, "--out", folder)
    a = cli(*params)
    b = cli(*params, "--patch", patch)
    same = cli(*params, "--patch", patch)
    require(b["generation"] == same["generation"] and not same["changed"] and
            b["generation"] != a["generation"], "unstable or unbound generation")
    code = Path(b["folder"])
    require(not json.loads((code/"model.json").read_bytes())["devices"]["USART3"]["irq"], "inherited IRQ")
    compile_sources(code, work)
    (work / "test.rs").write_text(MODEL, "utf8")
    tool("rustc", "--edition=2021", "--crate-type", "lib", "--crate-name", "regs",
         code/"registers.rs", "-o", "libregs.rlib", where=work)
    tool("rustc", "--edition=2021", "test.rs", "--extern", "regs=libregs.rlib", "-o", "case.exe", where=work)
    tool(work / "case.exe")
    for before, after in [('mask = 8', 'mask = 9'), ('"w1c"', '"write"'), ('"clear-on-read"', '"read"'),
                          ("offset = 4", "offset = 0"), ("VGT6", "VET6")]:
        patch.write_text(PATCH.replace(before, after), "utf8")
        cli(*params, "--patch", patch, error="SS620")
    patch.write_text(PATCH, "utf8")
    select = ("stm32", "select", "--out", folder, "--generation")
    cli(*select, a["generation"])
    for bad in [SVD.replace("derivedFrom=\"USART2\"", "derivedFrom=\"USART3\""),
                '<!DOCTYPE NONE>' + SVD, SVD.replace("<bitWidth>1", "<bitWidth>33")]:
        inputs.write_text(bad, "utf8")
        cli(*params, error="SS620")
    inputs.write_text(SVD, "utf8")
    user = Path(a["folder"]) / "registers.rs"
    user.write_bytes(b"manual edit")
    cli(*select, b["generation"], error="SS620")
    cli(*params, error="SS620")
    require(user.read_bytes() == b"manual edit", "overwrote developer changes")
    expressions = Constants("#define X (Y + 1U)\n#define Y X\n#define Z (1U << 40)\n#define Q f()")
    require(all(expressions.number(k) is None for k in "XYZQ"), "unresolved expression accepted")
    print("PASS side effects, reserved bits, derived IRQ, invalid input, deterministic regeneration, rollback and edits")


def assess(work):
    report = cli("assess", ROOT / "tests/host/fixtures/g474.ioc")
    require(report["recognized"] and report["protected"]["adapter"] and
            report["protected_evidence"]["status"] == "UNKNOWN", "IOC must not qualify a build")
    mismatch = work / "picked.ioc"
    mismatch.write_text("Mcu.CPN=STM32G474RET6\nMcu.IP0=TIM5\n", "utf8")
    require(cli("assess", mismatch)["protected"]["configuration"] == "FAIL", "timer conflict hidden")
    require(not cli("assess", "--mcu", "STM32F103C8T6")["protected"]["adapter"], "unavailable MPU")
    standard = cli("assess", ROOT / "examples/minimal")
    require(standard["standard"]["configuration"] == "PASS" and standard["protected"]["reasons"], "mixed modes")
    print("PASS assessment, incomplete IOC, budget conflict and mode distinction")


def quad(sources):
    args=("stm32", "inspect", "--db", sources["mx"], "--select", "QUADSPI,QUADSPI1")
    report=cli(*args,"--ioc",ROOT/"tests/host/fixtures/g474-quad.ioc")
    require(list(report["devices"])==["QUADSPI"] and report["ioc"]["instances"]==["QUADSPI"]
            and all(pin.startswith("QUADSPI_") for pin in report["ioc"]["pins"].values()),
            "QUADSPI alias produced a second physical controller")
    unbonded=cli(*args,"--mcu","STM32G491KCU6")
    require(unbonded["devices"]["QUADSPI"]["route"] is None
            and any("Bank 1" in s for s in unbonded["warnings"]),"exposed incomplete bank")
    print("PASS QUADSPI1 is one controller, incomplete package retained as inventory only")


def local(work, sources):
    quad(sources)
    inventory = cli("stm32", "list", "--db", sources["mx"], "--filter", "STM32F407V")
    require(len(inventory["matches"]) >= 2, "no packages")
    print("PASS installed directory", inventory["count"], "references")
    tests = [("F103", "STM32F103C8T6", "DMA1_Channel7", None, "thumbv7m-none-eabi"),
             ("F407", "STM32F407VET6", "DMA1_Stream6", None, "thumbv7em-none-eabihf"),
             ("G474", "STM32G474RET6", "DMA1_Channel", 27, "thumbv7em-none-eabihf"),
             ("H743", "STM32H743ZIT6", "DMA1_Stream", 44, "thumbv7em-none-eabihf"),
             ("C031", "STM32C031C6T6", "", None, "thumbv6m-none-eabi")]
    for key,part in (("C071","STM32C071FBP6"),("G071","STM32G071KBT6")):
        if key in sources["parts"]:
            tests.append((key,part,"",None,"thumbv6m-none-eabi"))
    result = {}
    for key, part, dma, request, target in tests:
        params = sources["parts"][key]
        selection = list(load().get(key.lower(), {"instances":{"USART2":None}})["instances"])
        selected = cli("stm32", "inspect", "--mcu", part, "--db", sources["mx"])
        selection = sorted(k for k in selection if k in selected["devices"])
        if key in ("G474","H743"):
            require("QUADSPI" in selected["devices"] and "QUADSPI1" not in selected["devices"],
                    "duplicate/missing QSPI identity")
            selection.append("QUADSPI1" if key=="G474" else "QUADSPI")
        if key=="H743":
            selection.extend(("SDMMC1","SDMMC2"))
        args = ("--db", sources["mx"], "--header", params["header"], "--hal", params["hal"],
                "--select", ",".join(selection), "--out", work / part)
        if key in {"G474", "H743"}:
            args += ("--ioc", ROOT / ("tests/host/fixtures/" + key.lower() + ".ioc"))
        else:
            args += ("--mcu", part)
        generated = cli("stm32", "generate", *args)
        folder = Path(generated["folder"])
        data = json.loads((folder / "model.json").read_bytes())
        require(data["part"] == part and data["status"]["physical"] == "UNKNOWN", "model identity")
        if key in ("G474","H743"):
            dev=data["devices"]["QUADSPI"]
            expect=(0xa0001000,95,16,8) if key=="G474" else (0x52005000,92,32,14)
            require(tuple(dev["route"][v] for v in ("base","irq","fifo","bit"))==expect
                    and dev["registers"]["DR"]["offset"]==32 and "QUADSPI1" not in data["devices"]
                    and "QUADSPI_BK1_IO0" in [p["signal"] for p in dev["pins"]],
                    "QUADSPI register base (not XIP), gates, FIFO and routed pins")
        if key=="H743":
            for controller,base,irq,gate,reset,bit in (
                ("SDMMC1",0x52007000,49,0xd4,0x7c,16),
                ("SDMMC2",0x48022400,124,0xdc,0x84,9),
            ):
                dev=data["devices"][controller]
                require(tuple(dev["route"][v] for v in ("base","irq","enable","reset","bit","selector","shift"))==
                        (base,irq,0x58024400+gate,0x58024400+reset,bit,0x5802444c,16)
                        and dev["registers"]["IDMABASE0"]["offset"]==0x58 and
                        {controller+"_"+n for n in ("D0","D1","D2","D3","CMD","CK")}<=
                        {p["signal"] for p in dev["pins"] if p["af"]}, "SDMMC metadata or domain mismatch")
        d = data["devices"]["USART2"]
        require(d["base"] == 0x40004400, "UART address mismatch")
        if dma:
            require(any(row["signal"] == "USART2_TX" and row["resources"].startswith(dma)
                        and row["request_id"] == request for row in d["dma"]), "DMA binding mismatch")
        require((folder/"memory.ld").is_file(), "missing reviewed layout")
        compile_sources(folder, work, target)
        print("PASS", part, "generated register layer", len(selection), "instances", flush=True)
        result[part] = {"generated":generated["generation"], "selected":sorted(data["devices"]), "target":target,
                        "scope":"register / C binding cross-compile only", "source":next(v["sha256"] for v in data["inputs"] if v.get("source")=="CMSIS device header"),
                        "generator":data["inputs"][0], "firmware":"UNKNOWN", "physical":"UNKNOWN"}
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--cli", type=Path, default=ROOT / "target/debug/ss")
    args = parser.parse_args()
    CLI = args.cli.resolve()
    with tempfile.TemporaryDirectory(prefix="ss-chips-") as home:
        work = Path(home)
        sys.path.insert(0,str(ROOT/"tools/stm32"))
        from inventory import checked_output
        module=work/"probe.rs"
        checked_output(module,b"// module\nversion one\n",True)
        checked_output(module,b"// module\nversion two\n",True)
        checked_output(module,b"// module\nversion two\n",False)
        edited=module.read_bytes().replace(b"two",b"developer")
        module.write_bytes(edited)
        try:
            checked_output(module,b"// module\nversion three\n",True)
        except ValueError as caught:
            assert "modified generated module" in str(caught)
        else:
            raise AssertionError("lost a manual modification")
        assert module.read_bytes()==edited
        print("PASS updated generated catalog, refused hand edits")
        negative(work)
        assess(work)
        if args.local:
            data = local(work, json.loads(args.local.read_bytes()))
            if args.out:
                with args.out.open("x", encoding="utf8", newline="\n") as f:
                    json.dump(data, f, sort_keys=True, indent=2)
                    f.write("\n")
