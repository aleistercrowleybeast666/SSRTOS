"""Execute the shipped word I/O helpers over test-only MPS2 RAM. No FMC emulation."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from arm_fixture import ROOT, command, device_source, policy, sha, need

APP = """#include "ss_driver.h"
#include "ss_test.h"

#if !SS_SIMULATION
#error Requires an MPS2 test build
#endif

static uint32_t backing[66];
static uint32_t reads;
static uint32_t writes;

SsResult ss_driver_sdram_window(SsId id, uint32_t rights, SsRegion *range)
{
    if (id != 4u || range->size != sizeof(uint32_t) || range->base > 252u || (range->base & 3u))
    {
        return SS_DENIED;
    }
    if (rights == SS_SDRAM_READ)
    {
        reads++;
    }
    else if (rights == SS_SDRAM_WRITE)
    {
        writes++;
    }
    else
    {
        return SS_INVALID;
    }
    range->base = (uint32_t)(uintptr_t)&backing[1u + range->base / 4u];
    return SS_OK;
}

void Client_Run(void)
{
    uint32_t value = 0u;
    backing[0] = 7u;
    backing[65] = 8u;
    for (uint32_t i = 0u; i < 64u; ++i)
    {
        if (ss_driver_sdram_write_word(4u, i * 4u, i ^ UINT32_C(0xa5a55a5a)) != SS_OK)
        {
            ss_arch_simulation_end(1u);
        }
    }
    for (uint32_t i = 64u; i > 0u; --i)
    {
        if (ss_driver_sdram_read_word(4u, (i - 1u) * 4u, &value) != SS_OK ||
            value != ((i - 1u) ^ UINT32_C(0xa5a55a5a)))
        {
            ss_arch_simulation_end(2u);
        }
    }
    value = 123u;
    if (ss_driver_sdram_write_word(3u, 0u, 1u) != SS_DENIED ||
        ss_driver_sdram_write_word(4u, 256u, 1u) != SS_DENIED ||
        ss_driver_sdram_read_word(4u, 2u, &value) != SS_DENIED || value != 123u ||
        ss_driver_sdram_read_word(4u, 0u, 0) != SS_INVALID)
    {
        ss_arch_simulation_end(3u);
    }
    if (backing[0] != 7u || backing[65] != 8u || backing[1] != UINT32_C(0xa5a55a5a) ||
        reads != 64u || writes != 64u)
    {
        ss_arch_simulation_end(4u);
    }
    ss_arch_simulation_end(0u);
}
"""

def check():
    with TemporaryDirectory(prefix="ss-fmc-") as tmp:
        path=Path(tmp)
        hw=device_source("h743").replace("= true","= false")
        system=policy("sdram_words","client.c","",False).replace('["client.c"]','["client.c","ss_sdram.c"]')
        system+="\n[self_test]\nexpected_faults = 0\n"
        (path/"hardware.toml").write_text(hw,encoding="utf8",newline="\n")
        (path/"system.toml").write_text(system,encoding="utf8",newline="\n")
        (path/"client.c").write_text(APP,encoding="utf8",newline="\n")
        (path/"ss_sdram.c").write_bytes((ROOT/"sdk/c/src/ss_sdram.c").read_bytes())
        sim=command("test",path)
        need("RESULT 0 FAULTS 0" in sim["simulation"],str(sim)[:400])
        checked=command("verify",path,"--simulation")
        need(checked["verification"]["status"]=="PASS","verify")
        evidence=dict(schema=1,target="MPS2 AN500 Cortex-M7",hardware="UNKNOWN",controller="mock",
                      code=sha(path/"ss_sdram.c"),test=sha(path/"client.c"),elf=checked["elf_sha256"],
                      written=64,read_back=64,rejected=4,guards=2,observed="RESULT 0 FAULTS 0")
        print(evidence)
        return evidence

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    payload=check()
    if args.out:
        with args.out.open("x",encoding="utf8",newline="\n") as f:
            json.dump(payload,f,sort_keys=True,indent=2)
            f.write("\n")
