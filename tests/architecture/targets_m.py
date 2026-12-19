"""Build M-profile tests with the production reset and switching assembly."""
from dataclasses import dataclass
import os
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


@dataclass(frozen=True)
class Profile:
    target: str
    cpu: str
    model: str
    model_cpu: str
    part: str
    mhz: int
    code: int
    ram: int
    fpu: str = ""
    thumb1: bool = False


def profile(name):
    cpu = "cortex-" + name
    if name in ("m0","m0plus","m1"):
        return Profile("thumbv6m-none-eabi",cpu,"microbit","cortex-m0","c20",
                       16,0,0x20000000,thumb1=True)
    if name == "m3":
        return Profile("thumbv7m-none-eabi",cpu,"netduino2",cpu,"c23",
                       120,0x08000000,0x20000000)
    if name == "m4":
        return Profile("thumbv7em-none-eabihf",cpu,"netduinoplus2",cpu,"c24",
                       168,0x08000000,0x20000000,"fpv4-sp-d16")
    if name == "m7":
        return Profile("thumbv7em-none-eabihf",cpu,"mps2-an500",cpu,"c27",
                       25,0,0x20000000,"fpv5-d16")
    if name in ("m23","m33","m35p"):
        base = name == "m23"
        target = "thumbv8m.base-none-eabi" if base else "thumbv8m.main-none-eabihf"
        return Profile(target,cpu,"mps2-an505","cortex-m33","d21",
                       20,0x10000000,0x30000000,"" if base else "fpv5-sp-d16",base)
    assert name in ("m52","m55","m85")
    return Profile("thumbv8m.main-none-eabihf",cpu,"mps3-an547","cortex-m55","d22",
                   32,0,0x20000000,"fpv5-sp-d16")


PROFILES = {n: profile(n) for n in ("m4","m7","m0","m0plus","m3","m1","m23","m33",
                                   "m35p","m52","m55","m85")}


def build(folder, name, rust, inject):
    spec = PROFILES[name]
    clock = folder / "frequency.in"
    clock.write_text(str(spec.mhz*1000000)+"u32\n",encoding="ascii")
    elf = folder / ("scheduler.elf" if not inject else
                    "bad-fp.elf" if inject=="fp" else "bad-context.elf")
    cpu = spec.cpu + ("+nomve" if name in ("m52","m55","m85") else "")
    abi = (["-mfpu="+spec.fpu, "-mfloat-abi=hard"] if spec.fpu else ["-mfloat-abi=soft"])
    if spec.fpu:
        rust += ["--cfg","worker_fp"]
    if inject == "fp":
        assert spec.fpu
        rust += ["--cfg","inject_fp"]
    rust += ["--cfg","profile_m","-o",elf,"-Clink-arg=--threads=1",
             f"-Clink-arg=--defsym=CODE_BASE={spec.code}",
             f"-Clink-arg=--defsym=RAM_BASE={spec.ram}", f"-Clink-arg=-T{HERE/'arm_m.ld'}"]
    start = ROOT / "arch/arm" / ("entry_v6m.S" if spec.thumb1 else "entry.S")
    for path in (start,HERE/"worker_m.S"):
        obj = folder / (path.stem+".o")
        subprocess.run(["arm-none-eabi-gcc","-mthumb","-mcpu="+cpu,*abi,
                        "-DSS_IRQ_COUNT=32","-c",path,"-o",obj],check=True)
        rust += [f"-Clink-arg={obj}"]
    subprocess.run(rust,check=True,env={**os.environ,"SS_TEST_CLOCK":str(clock)})
    return elf


def machine(spec, elf):
    return ["qemu-system-arm","-M",spec.model,"-display","none","-monitor","none",
            "-nic","none","-no-reboot","-serial","none",
            "-icount","shift=5,align=off,sleep=off",
            "-semihosting-config","enable=on,target=native","-kernel",elf.name]
