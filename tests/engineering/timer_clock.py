"""Reproduce the nominal 1 MHz timer prescaler defect (offline, no outputs)."""
from pathlib import Path
import argparse
import json
import struct
import tempfile

import timer_build
from arm_fixture import build, command, need, table, sha, EXE
from clock_build import preview, config

def fixture(n=12_500_000):
    plan=preview("STM32F407VET6",dict(source="HSE",hse_hz=n,cpu_hz=n,options=dict(vdd_min_mv=2700)),"solve")
    files=config("f407",False,plan)
    files["hardware.toml"]+='\n[pins]\nPA6="TIM3_CH1"\n[[devices]]\nname="TIM3"\npins=["PA6"]\nsettings={init=1,period_us=1000,pwm=1}\n'
    files["system.toml"]=files["system.toml"].replace("permissions = [","permissions = [\n    {device=\"TIM3\",rights=[\"read\",\"manage\"],exclusive=true},\n    {device=\"TIM3\",first=1,last=1,rights=[\"write\"],exclusive=true}")
    return files


def trial(before):
    with tempfile.TemporaryDirectory() as t:
        p = Path(t)
        files = fixture()
        extra = {}
        if not before:
            hw = files["hardware.toml"]
            (p / "system.toml").write_text(files["system.toml"], "utf8")
            for spec, message in [
                ("period_us=1000", "integral MHz"),
                ("frequency_hz=998", "exact integer"),
                ("period_ns=12", "source cycles"),
                ("period_us=1000,frequency_hz=1000", "select one"),
                ("frequency_hz=100000,counter_mode=3", "even number"),
            ]:
                (p / "hardware.toml").write_text(hw.replace("period_us=1000", spec), "utf8")
                command("validate", p, reject=message)
            files["hardware.toml"] = hw.replace("period_us=1000", "prescaler=24,period_counts=500")
            raw = p / "raw"
            extra["manual_counts"] = build(raw, files)
            clock = command("platform", raw)["timers"]["TIM3"]
            need(clock["nominal_hz"] == 1000 and clock["psc"] == 24 and clock["arr"] == 499, clock)
            files["hardware.toml"] = hw.replace("period_us=1000", "frequency_hz=1000")
        result = build(p, files, None if before else (
            "IP_ROUTES", [16,20,24,32], "native instance parameters mismatch"))
        platform = command("platform", p)
        rate = platform["clocks"]["peripheral_hz"]["TIM3"]
        timer = struct.unpack("<10I", table(p/".ss/build/firmware.elf", "IP_ROUTES"))
        source, psc, n = timer[4:7]
        need(rate == source == 12500000 and n*(psc+1) == (12000 if before else 12500), timer)
        if not before:
            clock = platform["timers"]["TIM3"]
            need(clock == command("editor", p)["timers"]["TIM3"], "Studio projection")
            need(clock["units"] == "count" and clock["psc"] == psc == 0 and
                 clock["arr"] == n-1 and clock["nominal_hz"] == 1000, clock)
            for board in ["g474", "f407"]:
                q = p / board
                case = timer_build.fixture(board, True)
                case["hardware.toml"] = case["hardware.toml"].replace(
                    "period_us=1000", "period_ns=1000000,counter_mode=3")
                built = build(q, case)
                times = command("platform", q)["timers"]
                center = times["TIM3"]
                need(times["TIM2"]["nominal_hz"] is None and times["TIM1"]["units"] == "us", times)
                need(center["center_aligned"] and center["nominal_hz"] == 1000 and
                     2*(center["psc"]+1)*center["arr"]*1000 == center["source_hz"], center)
                extra[board+"_center"] = {"compile_and_verify": built, "timer": center}
        return {"scope":"ARM artifact, no hardware or measured waveform","ss":sha(EXE),
                "phase":"before" if before else "corrected","compile_and_verify":result,
                "timer_source_hz":source,"prescaler":psc,"arr":n-1,"requested_us":1000,
                "nominal_from_registers_us":n*(psc+1)*1000000//source,
                "period_us_rejected":not before,"timing_contract":"FAIL" if before else "PASS", **extra}

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before",action="store_true",help="historical build only")
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    result=trial(args.before)
    if args.out:
        with args.out.open("x",encoding="utf8",newline="\n") as stream:
            json.dump(result,stream,sort_keys=True,indent=2)
            stream.write("\n")
    print(result["timing_contract"],result["prescaler"],result["arr"],result["nominal_from_registers_us"])
