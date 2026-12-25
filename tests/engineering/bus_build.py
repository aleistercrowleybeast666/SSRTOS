"""All reviewed SPI/I2C instances per package in one image. Host build only."""
import argparse
import json
from pathlib import Path
import tomllib

from arm_fixture import ROOT, build, command, device_source, policy, suite

PADS=tomllib.loads((ROOT/"platform/stm32/pads.toml").read_text("utf8"))
SOURCE="""#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"

void Client_Run(void)
{
    const SsId spi[] = { SPI_PORTS };
    const SsId i2c[] = { I2C_PORTS };
    for (;;)
    {
        for (uint32_t i = 0u; i < sizeof(spi) / sizeof(spi[0]); ++i)
        {
            SsBusRequest transfer = {.tx_length = 4u, .rx_length = 4u};
            if (ss_driver_spi_start(spi[i], 0u, &transfer, 20u) != SS_OK) { return; }
            if (ss_driver_bus_cancel(spi[i], transfer.generation) != SS_OK) { return; }
        }
        for (uint32_t i = 0u; i < sizeof(i2c) / sizeof(i2c[0]); ++i)
        {
            SsBusRequest transfer = {.tx_length = 1u, .rx_length = 4u};
            if (ss_driver_i2c_start(i2c[i], 0x52u, &transfer, 20u) != SS_OK) { return; }
            if (ss_driver_bus_cancel(i2c[i], transfer.generation) != SS_OK) { return; }
        }
        if (ss_kernel_time_sleep(1u) != SS_OK) { return; }
    }
}
"""


def fixture(board,protected):
    # This fixture's G474RE has no SPI4 pads. Larger packages are
    # exercised separately with the same native SPI implementation.
    keys=[k for k in PADS[board] if k.startswith(("SPI","I2C")) and not (board=="g474" and k=="SPI4")]
    pads,parts,permissions=[],[],[]
    for k in keys:
        n=int(k[-1])
        spi=k.startswith("SPI")
        pins=[p.split(".")[0] for p in PADS[board][k][0].split()]
        if spi:
            roles=["CS","SCK","MISO","MOSI"]
            bits={"h743":32,"g474":12}.get(board,16) if n==1 else 8
            config=f"mode={n%4}, divider=16, data_bits={bits}, hw_cs={int(n==2)}, lsb_first={int(n==3)}"
            if n==1:
                pins[0]="PB0"
            if n==3:
                pins[0]="PB1"
            interval=""
        else:
            roles=["SCL","SDA"]
            config=f"speed_hz={400000 if n%2==0 else 100000}, rise_ns=180"
            interval="first=82,last=83,"
        pads.extend(f'{p}="{k}_{r}"' for p,r in zip(pins,roles,strict=True))
        permissions.append(f'    {{device="{k}",{interval}rights=["read","write"],exclusive=true}}')
        parts.append(f'[[devices]]\nname="{k}"\npins={json.dumps(pins)}\nsettings={{init=1, {config}}}\n')
    sys=policy("buses","client.c",",\n".join(permissions),protected).replace("stack_bytes = 16384","stack_bytes = 4096")
    source=SOURCE
    for prefix in ["SPI","I2C"]:
        source=source.replace(prefix+"_PORTS",", ".join("SS_DEVICE_"+k for k in keys if k.startswith(prefix)))
    hw=device_source(board)+"\n[pins]\n"+"\n".join(pads)+"\n\n"+"\n".join(parts)
    return {"system.toml":sys,"hardware.toml":hw,"client.c":source},keys


def one(path,key):
    board,mode=key.split("_")
    files,members=fixture(board,mode=="protected")
    test=key=="g474_standard"
    if test:
        path.mkdir()
        for name,data in files.items():
            (path/name).write_text(data,"utf8")
        for old,value,label in [("hw_cs=0","hw_cs=1","pin/alternate"),("data_bits=12","data_bits=17","SPI"),
                                ("mode=1","mode=4","SPI"),("divider=16","divider=7","SPI"),("rise_ns=180","rise_ns=1100","I2C"),
                                ("mode=1","stepped=0,mode=1","stepped")]:
            (path/"hardware.toml").write_text(files["hardware.toml"].replace(old,value,1),"utf8")
            command("validate",path,reject=label)
    check=("IP_ROUTES",range(16,40,4),"native instance parameters mismatch") if test else None
    result=build(path,files,check,record=test)
    result["controllers"]=members
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    suite(["f103_standard","f407_standard","g474_standard","h743_standard",
           "g474_protected","h743_protected","f407_protected"],one,args.out,3)
