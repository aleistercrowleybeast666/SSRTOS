"""Independent operation table versus public C, ARM SVC and compiled host rights."""
import argparse
import json
from pathlib import Path
import re
from common import ROOT, LOCAL, fingerprints, require, run, save, rust_environment

# ABI suffix, ARM SVC, family, package rights, operation used for the runtime check.
# Completion consumes an owner-scoped token and has no new transfer operation.
TABLE = [
    ("gpio_read", 80, "gpio", "read", "PinRead"),
    ("gpio_write", 81, "gpio", "write", "PinWrite"),
    ("uart_send_try", 82, "uart", "write", "UartTx"),
    ("uart_receive_try", 83, "uart", "read", "UartRx"),
    ("spi_transfer", 84, "spi", "read write", "SpiByte"),
    ("spi_transfer_word", 85, "spi", "read write", "SpiWord"),
    ("i2c_read", 86, "i2c", "read", "I2cRead"),
    ("i2c_write", 87, "i2c", "write", "I2cWrite"),
    ("can_send", 88, "can", "write", "CanSend"),
    ("can_receive_try", 89, "can", "read", "CanReceive"),
    ("pwm_write", 90, "timer", "write", "Pwm"),
    ("adc_read", 91, "analog", "read", "Adc"),
    ("dac_write", 92, "analog", "write", "Dac"),
    ("timer_read", 93, "timer", "read", "Timer"),
    ("flash_read", 94, "flash", "read", "FlashRead"),
    ("sdio_command", 95, "sd", "read write", "SdCommand"),
    ("uart_transmit_async", 96, "uart_dma", "write dma", "UartDma"),
    ("uart_completion_try", 97, "uart_dma", "write dma", None),
    ("fdcan_send_try", 98, "can", "write", "CanSend"),
    ("fdcan_receive_try", 99, "can", "read", "CanReceive"),
    ("qspi_identify", 120, "flash", "read", "QspiIdentify"),
    ("timer_configure", 122, "timer", "configure", "TimerCommand::Configure(1)"),
    ("timer_run", 123, "timer", "manage", "TimerCommand::Run(true)"),
    ("timer_reset", 124, "timer", "reset", "TimerCommand::Reset"),
    ("timer_query", 125, "timer", "read", "TimerCommand::Query(0)"),
    ("sd_read_try", 126, "sd", "read", "SdRead"),
]
MASKS = dict(read=1, write=2, configure=4, manage=8, reset=16, dma=32)
CONFIG = "tools/config/src/packages.rs"
ARM = "arch/arm/syscalls.S"
HEADER = "sdk/c/include/ss_driver.h"
RUNTIME = "arch/arm/driver.rs"


def parse_name(suffix):
    return "".join(word.capitalize() for word in suffix.split("_"))


def source_checks():
    header = (ROOT / HEADER).read_text(encoding="utf-8")
    config = (ROOT / CONFIG).read_text(encoding="utf-8")
    asm = (ROOT / ARM).read_text(encoding="utf-8")
    exported = re.findall(r"SsResult\s+ss_driver_(\w+)\s*\(", header)
    entries = re.findall(r"(?m)^ss_driver_(\w+):\s+ss_call (\d+)\b", asm)
    interfaces = re.search(r"pub enum DriverInterface \{([^}]+)\}", config)[1]
    names = [row[0] for row in TABLE]
    require(sorted(names) == sorted(exported) and len(set(names)) == len(names), "unmapped C operation")
    require(sorted(map(parse_name, names)) == sorted(re.findall(r"(\w+),", interfaces)), "unmapped package")
    require(len({row[1] for row in TABLE}) == len(TABLE), "duplicate SVC number")
    require(sorted((n, int(i)) for n, i in entries if n != "device_check") ==
            sorted((n, i) for n, i, *_ in TABLE), "ARM SVC drift")
    require(("device_check", "61") in entries, "permission query ABI drift")


def host_program():
    lines = ["use ss_config::{DriverUse,DriverInterface,Right};",
             "use ss_driver::{Operation,TimerCommand};", "fn main() {"]
    for name, _, _, rights, op in TABLE:
        names = ",".join("Right::" + s.capitalize() for s in rights.split())
        lines += [
            f'let u = DriverUse {{ device:"test".into(),interface:DriverInterface::{parse_name(name)},',
            'first:11, last:13, exclusive:true,settings:Default::default() };',
            'let p = u.permission();',
            f'assert_eq!(p.rights, vec![{names}], "{name}");',
            'assert_eq!((p.first,p.last,p.exclusive),(11,13,true));',
        ]
        if op:
            symbol = op if "::" in op else "Operation::" + op
            mask = sum(MASKS[s] for s in rights.split())
            lines.append(f'assert_eq!({symbol}.rights(),{mask},"{name}");')
    lines.append('println!("verified"); }')
    return "\n".join(lines)


def compile_probe():
    env = rust_environment()
    command = ["cargo", "build", "--message-format=json", "--offline", "--locked",
               "-p", "ss-config", "-p", "ss-driver", "--lib"]
    libraries = {}
    for line in run(*command, env=env).splitlines():
        message = json.loads(line)
        if message["reason"] == "compiler-artifact" and message["target"]["name"] in ("ss_config", "ss_driver"):
            name = message["target"]["name"]
            libraries[name] = Path(next(p for p in message["filenames"] if p.endswith(".rlib")))
    require(len(libraries) == 2, "missing host crate")
    LOCAL.mkdir(parents=True, exist_ok=True)
    probe = LOCAL / "driver_rights.rs"
    exe = LOCAL / "driver_rights.exe"
    probe.write_text(host_program(), encoding="utf-8", newline="\n")
    flags = [word for label, path in sorted(libraries.items()) for word in ("--extern", f"{label}={path}")]
    run("rustc", "--edition=2021", "-Dwarnings", probe, "-o", exe, *flags, "-L",
        "dependency=" + str(libraries["ss_config"].parent / "deps"), env=env)
    require(run(exe, env=env).strip() == "verified", "compiled policy check failed")


def main(check):
    source_checks()
    compile_probe()
    rules = json.loads((ROOT / "tests/assurance/driver_contracts.json").read_bytes())
    require(set(rules) == {r[2] for r in TABLE}, "driver families changed")
    for spec in rules.values():
        require(set(spec) == {"resource", "dma", "time", "failure", "endpoint", "wcet"}
                and spec["wcet"] is None and all(spec[f] for f in spec if f != "wcet"),
                "incomplete driver contract")
    save("drivers.json", {
        "scope": "ARM driver SVC numbers, configuration rights and host Operation/TimerCommand rights only",
        "contracts": rules, "runtime_dispatch_proven": False, "wcet_proven": False,
        "interfaces": {name: {"svc": svc, "family": family, "rights": rights.split(),
                              "check": op or "completion token: owner, thread and device"}
                       for name, svc, family, rights, op in TABLE},
        "inputs": fingerprints(["tests/assurance/contracts.py", "tests/assurance/driver_contracts.json",
                                CONFIG, ARM, HEADER, RUNTIME, "driver/src/lib.rs", "driver/src/sector.rs",
                                "kernel/src/protection.rs", "arch/arm/mpu.rs"]),
    }, check)
    print("PASS 26 C/ARM/package interfaces, 25 compiled operation rights and one token completion")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    main(parser.parse_args().check)
