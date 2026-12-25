"""Cross-build the H743 D3/AXI paths. No board, oscillator or peripheral evidence."""
import argparse
import json
from pathlib import Path
import struct
import subprocess
import tomllib

from arm_fixture import ROOT, VERIFY, build, command, need, policy, suite

IOC = ROOT / "tests/host/fixtures/h743-bdma.ioc"
CASES = {
    "mixed_c": ["USART2", "SPI6", "I2C4", "LPUART1"],
    "only_rs": ["LPUART1", "I2C4"],
    "only_c": ["SPI6"],
    "mixed_rs": ["USART2", "SPI6", "I2C4", "LPUART1"],
    "ordinary_c": ["USART2"],
}
OPS = {
    "SPI6": ("spi", 0, 2, "spi_start(0,&[1,2],12)"),
    "I2C4": ("i2c", 82, 4, "i2c_start_at(82,&[1,2],4,12)"),
    "LPUART1": ("uart_dma", 0, 0, "uart_dma_start(&[1,2],0,12)"),
    "USART2": ("uart_dma", 0, 4, "uart_dma_start(&[1,2],4,12)"),
}


def source(names, rust):
    head = ('#![no_std]\ninclude!(env!("SS_APP_CONFIG"));\n\n#[no_mangle]\npub extern "C" fn Client_Run() {\n'
            if rust else '#include "ss_config.h"\n#include "ss_driver.h"\n\nvoid Client_Run(void)\n{\n')
    for i, dev in enumerate(names):
        op, endpoint, count, method = OPS[dev]
        if rust:
            head += f"""    if let Ok(token)=HANDLE_{dev}.{method} {{
        let _=HANDLE_{dev}.bus_cancel(token);
    }}
"""
            if dev == "LPUART1":
                head += "    let _=HANDLE_LPUART1.uart_read_try();\n"
        else:
            head += f"""    SsBusRequest frame{i} = {{.data={{1,2}}, .tx_length=2, .rx_length={count}}};
    if (ss_driver_{op}_start(SS_DEVICE_{dev}, {endpoint}, &frame{i}, 12) == SS_OK)
    {{
        (void)ss_driver_bus_cancel(SS_DEVICE_{dev}, frame{i}.generation);
    }}
"""
            if dev == "LPUART1":
                head += "    SsDriverPacket data;\n    (void)ss_driver_uart_read_try(SS_DEVICE_LPUART1,&data);\n"
    return head + "}\n"


def reject_image(path):
    elf = path / ".ss/build/firmware.elf"
    raw = elf.read_bytes()
    ph, sh = struct.unpack_from("<II",raw,28)
    ps, pn, ss, sn = struct.unpack_from("<4H",raw,42)
    word = lambda offset: struct.unpack_from("<I",raw,offset)[0]
    s = next(n for n in range(sh,sh+ss*sn,ss) if word(n+12)==0x38000000)
    p = next(n for n in range(ph,ph+ps*pn,ps) if word(n+8)==0x38000000)
    faults = [(p+8, 0x24001000), (p+12,0x38000020), (p+20,word(p+20)+32),
              (p+24,7), (s+8,word(s+8)|4), (s+8,word(s+8)|0x400),
              (s+20,32), (s+32,4), (s+4,1)]
    try:
        for off, value in faults:
            edited = bytearray(raw)
            struct.pack_into("<I",edited,off,value)
            elf.write_bytes(edited)
            r = subprocess.run([VERIFY,path], cwd=ROOT, capture_output=True,timeout=60)
            need(r.returncode and any(k in r.stderr for k in
                (b"BDMA",b"ELF overlap",b"invalid ELF permissions",b"section permissions",b"unmapped allocated",
                 b"RAM or reserved stack overlap")), (off,value,r.stderr[:150]))
    finally:
        elf.write_bytes(raw)
    command("verify",path)
    return len(faults)


def one(path,key):
    phased = key in ("only_rs","mixed_c")
    rust = key.endswith("rs")
    names = CASES[key]
    controls = ["--ldo","--enable",",".join(names)]
    if "I2C4" in names:
        controls += ["--endpoints","I2C4=0x52"]
    initial = command("new",path,"minimal","--ioc",IOC,*controls,"--preview")
    hw = initial["hardware_toml"]
    if key != "only_c":
        hw = hw.replace("dcache = false","dcache = true").replace("icache = false","icache = true")
    grants = initial["system_toml"].rsplit("permissions = [",1)[1].split("}]",1)[0]+"}"
    src = "client." + ("rs" if rust else "c")
    files = {src:source(names,rust), "hardware.toml":hw, "system.toml":policy(key,src,grants,phased)}
    need(len(tomllib.loads(files["system.toml"])["apps"][0]["permissions"])==len(names), "grant mismatch")
    test = key=="mixed_c"
    rejects = 0
    if test:
        fixtures = [("BDMA_Channel7",bad) for bad in ("BDMA_Channel0","BDMA_Channel8","DMA1_Stream0")]
        fixtures += [("BDMA_REQUEST_SPI6_TX","DMA_REQUEST_SPI6_TX"),
                     ("BDMA_REQUEST_SPI6_RX","12"), ("DMA1_Stream2","BDMA_Channel3")]
        for n,(old,bad) in enumerate(fixtures):
            sample=path.parent/f"bad{n}.ioc"
            sample.write_text(IOC.read_text("utf8").replace(old,bad),"utf8")
            data=command("assess",sample,*controls)
            need(all(data[m]["starter"]["status"]=="FAIL" for m in ("standard","protected")), bad)
            rejects+=1
    proof = ("BURST_PLAN",[2,3,6,7,15,24+6],"DMA owner, slot, request or staging mismatch")
    result = build(path,files,proof if test else None,record=test)
    img=json.loads((path/".ss/build/image.json").read_bytes())
    regular, basic = img["burst_staging"], img["bdma_staging"]
    main = 2*int("USART2" in names)
    d3 = (2*len(names)-main)*64
    need((regular or {}).get("bytes",0)==main*64 and (basic or {}).get("bytes",0)==d3, "buffer domains")
    if d3:
        need(basic["address"]==0x38000000 and basic["first_slot"]==main, "wrong SRAM4 region")
        need(basic["coherency_required"]==(key!="only_c"),"cache")
        view=(path/".ss/build/report.md").read_text("utf8")
        need(f"SRAM4" in view and str(d3) in view, "resource summary")
        for row in basic["routes"]:
            for pos in (2,4):
                need((row[pos]>16)==(row[5+pos//2]>=main),"pool order")
    need(img["ram"]["loaded_or_reserved"]+d3==result["ram"],"dedicated SRAM4 excluded from total")
    result.update(hsi_hz=64000000,ldo=True,dcache=img["cache"]["data_requested"],dma12_bytes=main*64,
                  bdma_bytes=d3,config_rejections=rejects,devices=names,
                  elf_rejections=reject_image(path) if test else 0)
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    parser.add_argument("--jobs",type=int,default=3)
    args=parser.parse_args()
    suite(list(CASES),one,args.out,args.jobs)
