"""Independently check the device-related feature flags selected in one build."""
import hashlib
import json
import subprocess
import tomllib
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
    src = Path(image["elf"]).parents[2]
    desc = tomllib.loads((src / "hardware.toml").read_text(encoding="utf8"))
    expected = {"fixed-ip"}
    for dev in desc.get("devices", []):
        settings = dev.get("settings", {})
        if settings.get("init") != 1:
            continue
        name = dev["name"].rstrip("123")
        if name in {"SPI", "I2C", "ADC"}:
            family = name.lower()
            expected.add("ip-" + family)
            staged = protected or settings.get("stepped") == 1
            if not staged:
                expected.add("ip-scalar-" + family)
            elif family != "adc":
                expected.add("ip-step-" + family)
        elif name == "TIM":
            expected.add("ip-timer")
        elif name == "USART":
            expected.add("ip-uart")
        else:
            raise AssertionError(("extend independent test family table", name))
    selected = {key[9:-1] for key in platform if key.startswith(('feature="ip-', 'feature="fixed-'))}
    assert expected == selected, (src.name, expected, selected)
    symbols = subprocess.check_output(["arm-none-eabi-nm", "-C", image["elf"]], text=True)
    for family in ("spi", "i2c"):
        if "ip-step-" + family not in selected:
            assert "ss_stm32::bus::Controller<R>::" + family + "\n" not in symbols
        if "ip-scalar-" + family not in selected:
            assert "ss_stm32::bus_v1::" + family + "\n" not in symbols
    assert "ss_stm32::f407::F407<R>::sd_command" not in symbols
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


def reject_changes(project):
    """Re-seal deliberately altered logs in the newly created test fixture."""
    from editor import run
    out = project / ".ss/build"
    commands, manifest, stamp = [out / f for f in ("commands.json", "evidence.json", ".complete")]
    originals = {file: file.read_bytes() for file in (commands, manifest, stamp)}
    try:
        for change in ("missing", "added", "doubled", "joined", "absent"):
            rows = json.loads(originals[commands])
            row, = [c for c in rows if "--crate-name" in c and c[c.index("--crate-name") + 1] == "ss_stm32"]
            if change == "missing":
                i = row.index('feature="fixed-ip"')
                assert row[i - 1] == "--cfg"
                del row[i - 1:i + 1]
            elif change == "added":
                row.extend(["--cfg", 'feature="ip-scalar-spi"'])
            elif change == "joined":
                row.append('--cfg=feature="ip-flash"')
            elif change == "absent":
                rows.remove(row)
            else:
                rows.append(row.copy())
            commands.write_bytes(json.dumps(rows).encode())
            evidence = json.loads(originals[manifest])
            digest = hashlib.sha256(commands.read_bytes()).hexdigest()
            evidence["files"]["commands.json"] = evidence["command_digest"] = digest
            manifest.write_bytes(json.dumps(evidence).encode())
            stamp.write_bytes(hashlib.sha256(manifest.read_bytes()).hexdigest().encode() + b"\n")
            run("verify", project, error="SS447")
    finally:
        for file, buf in originals.items():
            file.write_bytes(buf)
    run("verify", project)
    print("PASS five re-sealed platform feature changes refused", flush=True)
