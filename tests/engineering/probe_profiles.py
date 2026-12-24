"""Exercise packaged ST-Link / CMSIS-DAP programming decisions on Tcl register models only."""
from pathlib import Path
from tkinter import Tcl, TclError
import sys
import json
import argparse
import hashlib

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"tests/hardware"))
sys.path.insert(0,str(ROOT/"tools/stm32"))
import swd
import variants


def run(part, desc):
    chip = swd.DEVICES[part]
    assert desc["flash_bytes"] == chip.kib * 1024
    if desc["ram"]:
        assert swd.main_sram_kib(chip) == desc["ram"]
    model = Tcl()
    actions=[]
    cpu=0x41000000|(chip.part<<4)
    words={0xe000ed00:cpu,chip.id_register:chip.device,chip.size_register:chip.kib}
    rd,wp={
        "stm32f1x":(0x4002201c,0x40022020),
        "stm32f4x":(0x40023c14,0x40023c14),
        "stm32h7x":(0x5200201c,0x52002038),
        "stm32h7x_dual_bank":(0x5200201c,0x52002038),
        "stm32g4x":(0x40022020,0x4002202c),
        "stm32g0x":(0x40022020,0x4002202c),
        "stm32c0x":(0x40022020,0x4002202c),
    }[chip.target]
    if chip.target=="stm32f1x":
        words.update({rd:0,wp:0xffffffff})
        rdp=2
    elif chip.target=="stm32f4x":
        words[rd]=0xfffaa00
        rdp=0xfff0000
    elif chip.target in ("stm32c0x","stm32g0x"):
        m=15 if chip.device==0x453 else 63
        words.update({wp:m,wp+4:m,rd:0xaa})
        rdp=0
        assert chip.id_register==0x40015800 and chip.sws_mask==0x38
        assert swd.main_sram_kib(chip)*1024=={"C031":12288,"C071":24576,"G071":36864}[part[5:9]]
    elif chip.target=="stm32g4x":
        cat=desc["g4_category"]
        assert chip.device=={2:0x468,3:0x469,4:0x479}[cat]
        mask=63 if cat==2 else 127
        words.update({wp:mask,wp+4:mask})
        if cat==3:
            words.update({wp+32:mask,wp+36:mask})
        words[rd]=0xaa
        rdp=0
    else:
        words.update({rd:0xaa00,wp:255})
        if chip.kib==2048:
            words[0x52002138]=255
        rdp=0
    deny=0
    def read(address,bits,n):
        key=int(address,0)
        assert n=="1" and bits==("16" if key==chip.size_register else "32")
        return hex(words[key])
    model.createcommand("read_memory",read)
    for key in ("flash","init","verify_image","reset","shutdown","echo"):
        model.createcommand(key,lambda *args,key=key: actions.append(" ".join((key,*args))))
    script=swd.programming_script(part)
    assert swd.program_command("MODEL",part)[-1]==script
    model.eval(script)
    assert [s for s in actions if not s.startswith("echo ")]==[
        "init","reset halt","flash write_image erase firmware.elf","verify_image firmware.elf",
        "reset run","shutdown"], actions
    assert swd.summary("\n".join(a[5:] for a in actions if a.startswith("echo ")))["flash_kib_observed"]==chip.kib
    for key,val,fault in [
        (0xe000ed00,0,"CPU mismatch"), (chip.id_register,0,"device family mismatch"),
        (chip.size_register,chip.kib//2,"Flash density mismatch"),
        (rd,rdp,"protection active"),
        (wp,0xaa00 if chip.target=="stm32f4x" else 0,"protection active")]:
        before=words[key]
        actions.clear()
        words[key]=val
        try:
            model.eval(script)
        except TclError as exc:
            assert fault in str(exc) and not any(s.startswith(("flash ","verify_image")) for s in actions)
            deny+=1
        else:
            raise AssertionError((part,fault))
        finally:
            words[key]=before
    if chip.device==0x469 and chip.kib < 512:
        # The common first bank is always available. Do not touch OPTR.
        first = chip.kib * 512
        words[rd] |= 1 << 22
        actions.clear()
        model.eval(swd.programming_script(part,first))
        assert any(s.startswith("flash ") for s in actions)
        for extent in (first+1, None):
            actions.clear()
            try:
                model.eval(swd.programming_script(part,extent))
            except TclError as exc:
                assert "dual-bank Flash gap" in str(exc) and not any(s.startswith("flash ") for s in actions)
                deny+=1
            else:
                raise AssertionError((part, "dual-bank Flash gap", extent))
    return deny


def main():
    args=argparse.ArgumentParser(allow_abbrev=False)
    args.add_argument("--out",type=Path)
    out=args.parse_args().out
    probes=list(variants.entries())
    results={d["mcu"]:run(d["mcu"],d) for d in probes}
    assert set(results)==set(swd.DEVICES)
    print("PASS",len(results),"models,",sum(results.values()),"rejected before erase")
    if out:
        def sha(path):
            return hashlib.sha256((ROOT/path).read_bytes()).hexdigest()
        inputs=["platform/stm32/variants.toml","tests/hardware/runner.py","tests/hardware/swd.py",
                "tests/hardware/stm32_targets.py","tests/engineering/probe_profiles.py"]
        data=dict(schema=1,scope="offline Tcl model, no physical device or actual flash access",
                  parts=sorted(results),successful_sequences=len(results),
                  g4_boundary_pairs={p:{"first_bank_end_accepted":True,"gap_rejections":2} for p in results
                                     if swd.DEVICES[p].device==0x469 and swd.DEVICES[p].kib<512},
                  injected_mismatches=["core","family","capacity","read protection","write protection"],
                  rejected_before_write=sum(results.values()),source={s:sha(s) for s in inputs})
        with out.open("x",encoding="utf8",newline="\n") as f:
            json.dump(data,f,indent=2,sort_keys=True)
            f.write("\n")


if __name__=="__main__":
    main()
