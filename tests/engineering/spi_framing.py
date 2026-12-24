"""Check native TI and Motorola framing from Cube keys through the linked control registers."""
import argparse
from pathlib import Path
import struct

from arm_fixture import command, need, suite, table, tamper
import ioc_start

TI="SPI2.TIMode=SPI_TIMODE_ENABLE\n"
PULSE="SPI2.NSSPMode=SPI_NSS_PULSE_ENABLE\n"
IDLE="""SPI2.MasterInterDataIdleness=SPI_MASTER_INTERDATA_IDLENESS_13CYCLE
SPI2.MasterSSIdleness=SPI_MASTER_SS_IDLENESS_04CYCLE
SPI2.IOSwap=SPI_IO_SWAP_ENABLE
SPI2.NSSPolarity=SPI_NSS_POLARITY_HIGH
SPI2.MasterKeepIOState=SPI_MASTER_KEEP_IO_STATE_DISABLE
"""
CASES={"f407_ti_p":("F407VE",TI,0x14),"f411_ti":("F411RE",TI,0x14),
       "g474_ti_p":("G474RE",TI,0x1714),"g474_pulse_p":("G474RE",PULSE,0x170c),
       "g071_pulse":("G071RB",PULSE,0x170c),"c071_ti":("C071RB",TI,0x1714),
       "h743_ti_p":("H743ZI",TI,0xa0480000),"h743_pulse_p":("H743ZI",PULSE+IDLE,0x704080d4)}
for key,(part,spec,_) in CASES.items():
    ioc_start.CASES[key]=("STM32"+part+"T6",ioc_start.SPI+spec,"USART2,SPI2",["--ldo"] if part.startswith("H") else [])


def one(path,key,dry=False):
    result=ioc_start.one(path,key,not dry)
    if dry:
        return result
    project=path/"移植 工作区"/"示例 1"
    elf=project/".ss/build/firmware.elf"
    routes=table(elf,"IP_ROUTES")
    entries=[struct.unpack_from("<10I",routes,offset) for offset in range(0,len(routes),40)]
    [spi]=[entry for entry in entries if entry[0]==0x40003800]
    need(spi[6]==CASES[key][2] and spi[7:9]==(0,0),(key,spi))
    start=entries.index(spi)*40
    result["mutations_rejected"]+=tamper(project,"IP_ROUTES",[start+o for o in (24,25,26,27)],
                                        "native instance parameters mismatch")
    result.update(control=hex(spi[6]),protocol="TI" if "_ti" in key else "Motorola NSS pulses")
    return result


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path)
    p.add_argument("--case",action="append")
    p.add_argument("--dry",action="store_true")
    args=p.parse_args()
    need(not args.dry or not args.out,"dry checks are not evidence")
    suite(args.case or list(CASES),lambda path,k:one(path,k,args.dry),args.out,3)
