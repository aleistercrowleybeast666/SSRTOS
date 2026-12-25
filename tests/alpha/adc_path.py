"""C09: compare complete reference populations without modifying or repairing a sample."""
import argparse
from collections import Counter
from pathlib import Path
import re
import shutil
import subprocess

import alpha_support as c
from alpha_support import require
from lab_vcp import adc, verify

DATA = c.RECORDS / "adc-path.json"
SCRIPTS = ("stm32f4x.cfg", "stm32h7x_dual_bank.cfg", "stm32h7x.cfg")


def tools(path):
    """Offline inspection only. No OpenOCD process is started."""
    exe = Path(shutil.which("openocd")).resolve()
    folder = exe.parents[1] / "share/openocd/scripts/target"
    scripts = {}
    for key in SCRIPTS:
        cfg = folder / key
        text = cfg.read_text("utf8")
        if key == SCRIPTS[1]:
            require("source [find target/stm32h7x.cfg]" in text, "unknown H7 script")
            entries = []
        else:
            match = re.search(r"configure -event examine-end \{(.*?)^\}", text, re.M | re.S)
            require(match is not None, "unexpected examine script")
            entries = [s.strip() for s in match[1].splitlines()
                       if s.strip().startswith(("mmw ", "stm32h7x_dbgmcu_mmw "))]
        scripts[key] = dict(sha256=c.digest(cfg), debug_updates=entries)
    symbols = subprocess.check_output(["arm-none-eabi-nm", "-n", path], timeout=30).decode("utf8")
    symbol, = re.findall(r"(?m)^([a-fA-F0-9]{8}) T ss_kernel_thread_exit\r?$", symbols)
    return dict(openocd=c.digest(exe), scripts=scripts, linked=dict(elf=c.digest(path), thread_exit=int(symbol, 16)))


def summary(row):
    require(len(row["live"]) == 48 and all(len(x) == 71 for x in row["live"]), "wrong ADC population")
    controls = adc.REF*2
    wrong = Counter()
    phases = Counter()
    invalid_ref = 0
    for point in row["live"]:
        stage, valid = adc.live_label(point, "STM32F407VET6")
        phases[stage] += 1
        wrong.update(x for x, ref in zip(point[:23]+point[-23:], controls, strict=True) if x != ref)
        invalid_ref += int(not valid)
    result = dict(samples=48, control_words=48*46, control_bad_groups=invalid_ref, states=dict(phases),
                  substitutions={hex(k):v for k,v in wrong.items()}, original=c.identity(row["live"]))
    if "dhcsr" in row:
        asleep = [str(int(bool(a & 0x40000)))+str(int(bool(b & 0x40000))) for a,b in row["dhcsr"]]
        require(len(asleep) == 48 and row["dbg"] & 7 == 7, "debug control history")
        result["sleep_edges"] = dict(Counter(asleep))
    return result


def assess(facts):
    journal = c.read(c.RECORDS/"adc-idle.json")
    previous = c.read(c.RECORDS/"adc-witness.json")
    independent = c.read(c.RECORDS/"field30.json")["records"]["vcp"]
    verify(independent)
    results = {key: summary(journal[key]["group"]) for key in ("active", "wfi")}
    results["original"] = summary(previous["observation"])
    results["vcp"] = summary(independent["sample"])
    original = c.read(c.RECORDS/"origins.json")
    require(facts["openocd"] == original["executables"]["openocd"]["sha256"] and
            "openocd" in c.read(c.RECORDS/"origins32.json")["unchanged"]
            and facts["scripts"].keys() == set(SCRIPTS)
            and all(c.replay.digest(v["sha256"]) for v in facts["scripts"].values()), "different debugger")
    f4 = facts["scripts"][SCRIPTS[0]]["debug_updates"]
    h7 = facts["scripts"][SCRIPTS[2]]["debug_updates"]
    require("mmw 0xE0042004 0x00000007 0" in f4 and "mmw 0xE0042008 0x00001800 0" in f4
            and "stm32h7x_dbgmcu_mmw 0x004 0x00600000 0" in h7, "unknown debug setup")
    require(facts["linked"]["elf"] == independent["program"]["elf"]
            and results["active"]["substitutions"] == {} and results["active"]["control_bad_groups"] == 0,
            "control image mismatch")
    value = hex(facts["linked"]["thread_exit"] | 1)
    for label, count in (("original", 1300), ("wfi", 1278), ("vcp", 1373)):
        require(results[label]["substitutions"] == {value: count}, "different wrong words")
    return dict(populations=results, tool_identity=facts, C09="UNKNOWN", inferred_root_cause=None,
                substituted_value=value, repaired_samples=0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--elf", type=Path, help="already verified VCP witness ELF, offline only")
    parser.add_argument("--save", action="store_true")
    opt = parser.parse_args()
    require(not opt.save or opt.elf, "source binary required")
    proof = assess(tools(opt.elf) if opt.elf else c.read(DATA)["tool_identity"])
    if opt.save:
        c.write_new(DATA, proof)
        print("CHECK", c.identity(proof))
    else:
        require(proof == c.read(DATA) and c.identity(proof) == "e39138b6dcf0d23205ce4a5079ad4ef04a3ee074848725bc917677b804c65cc7", "changed C09 evidence")
    print("PASS 4 x 2208 reference comparisons. C09 unchanged,", proof["substituted_value"])
