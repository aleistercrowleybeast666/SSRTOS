"""Independently check the device-related feature flags selected in one build."""
import json
from pathlib import Path


def check_features(image, *, protected=False, bus=False, rx=False, adc=False):
    commands = json.loads((Path(image["elf"]).parent / "commands.json").read_bytes())

    def cfg(crate):
        rows = [cmd for cmd in commands if "--crate-name" in cmd
                and cmd[cmd.index("--crate-name") + 1] == crate]
        assert len(rows) == 1, (crate, len(rows))
        args = rows[0]
        return {arg for key, arg in zip(args, args[1:]) if key == "--cfg"}

    platform, runtime = cfg("ss_stm32"), cfg("runtime")
    asm, = [cmd for cmd in commands if any(Path(arg).name == "syscalls.S" for arg in cmd)]
    for enabled, feature, rust, assembly in [
            (protected, "guarded-control", None, None),
            (bus, "stepped-bus", "ss_bus", "-DSS_BUS"),
            (rx, "uart-rx", "ss_uart_rx", "-DSS_UART_RX"),
            (adc, "stepped-adc", "ss_adc_step", None)]:
        flag = f'feature="{feature}"'
        assert (flag in platform) == enabled, (flag, platform)
        if rust:
            assert (rust in runtime) == enabled, (rust, runtime)
        if assembly:
            assert (assembly in asm) == enabled, (assembly, asm)
