"""Prepare or check external endpoint projects. This command never contacts hardware."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import tomllib

import alpha_support as c
from alpha_support import require

# role number, board, controller, pin map, options, allowed range
PLAN = {
    "can_request": (1, "f407ve", "CAN1", "PB8:RX PB9:TX", "external = 1", 291, 292),
    "can_reply": (2, "g474rc", "FDCAN1", "PA11:RX PA12:TX", "external = 1, rx_id = 291", 291, 292),
    "uart_receive": (3, "f407ve", "USART2", "PA2:TX PA3:RX", "baud = 115200, rx_irq = 1", 0, 0),
    "uart_send": (4, "g474rc", "USART2", "PA2:TX PA3:RX", "baud = 115200", 0, 0),
    "spi_nor": (5, "f407ve", "SPI1", "PA4:CS PA5:SCK PA6:MISO PA7:MOSI", "stepped = 1", 0, 0),
    "i2c_register": (6, "f407ve", "I2C1", "PB6:SCL PB7:SDA", "stepped = 1", 72, 72),
    "tf_read": (7, "f407ve", "SDIO", "PC8:D0 PC12:CK PD2:CMD", "read_blocks = 1", 0, 0),
}
PAIRS = {"can": ("can_reply", "can_request"), "uart": ("uart_receive", "uart_send")}
SAVED = c.RECORDS / "links.json"
SOURCE = c.HERE / "links/endpoint.c"


def write(file, text):
    file.write_text(text, "utf8", newline="\n")


def make(dest, key):
    role, board, ctrl, connection, settings, first, last = PLAN[key]
    mcu, package, mhz, _, ram = c.prepare.BOARDS[board]
    pins = {name: f"{ctrl}_{af}" for name, af in (item.split(":") for item in connection.split())}
    irq = "irq = 38\n" if role == 3 else ""
    signals = "\n".join(f'{k} = "{v}"' for k, v in pins.items())
    dest.mkdir(parents=True)
    hw = f"""version = 1
mcu = "{mcu}"
package = "LQFP{package}"
board = "Link-{key.replace('_', '-')}"
cpu_hz = {mhz * 1000000}
flash_bytes = 131072
ram_bytes = {ram * 1024}

[pins]
{signals}

[[devices]]
name = "{ctrl}"
{irq}pins = {json.dumps(list(pins))}
settings = {{ init = 1, {settings} }}
"""
    rights = '["read"]' if role == 7 else '["read", "write"]'
    grant = f'{{ device = "{ctrl}", rights = {rights}, first = {first}, last = {last}, exclusive = true }}'
    if role in (1, 2):
        tx, rx = (first, last) if role == 1 else (last, first)
        grant = ", ".join(f'{{ device = "{ctrl}", rights = ["{right}"], first = {ident}, last = {ident}, exclusive = true }}'
                          for right, ident in (("write", tx), ("read", rx)))
    sys = f"""version = 1
name = "link_{key}"
mode = "Standard"

[kernel]
tick_hz = 1000
enforce_permissions = true
mpu = true
recovery = true

[build]
opt = "s"
lto = false

[[apps]]
name = "link"
sources = ["endpoint.c"]
ram_bytes = 8192
flash_bytes = 8192
recovery = "stop_app"
threads = [{{ entry = "Link_Run", priority = 6, stack_bytes = 4096 }}]
permissions = [{grant}]
"""
    if role == 7:
        template = c.ROOT / "examples/sd_read/hardware.toml"
        spec = tomllib.loads(template.read_text("utf8"))
        require(dict(spec, board=tomllib.loads(hw)["board"], flash_bytes=131072) == tomllib.loads(hw),
                "SDIO no longer matches known read-only profile")
    write(dest / "hardware.toml", hw)
    write(dest / "system.toml", sys)
    write(dest / "link_role.h", f"""#ifndef __LINK_ROLE_H
#define __LINK_ROLE_H
#define ALPHA_ROLE {role}
#define LINK_DEVICE SS_DEVICE_{ctrl}
#endif
""")
    shutil.copyfile(SOURCE, dest / SOURCE.name)


def ss(*args):
    cli = os.environ.get("SSRTOS_CLI", "ss")
    p = subprocess.run([cli, *args, "--json"], capture_output=True, timeout=300)
    require(p.returncode == 0, (p.stdout + p.stderr).decode("utf8", "replace")[-620:])
    return json.loads(p.stdout)["data"]


def prepare(root, key):
    folder = root / key
    make(folder, key)
    ss("validate", folder)
    ss("build", folder)
    return audit(root, key)


def audit(root, key):
    d = root / key
    fixture = c.describe(make, key)
    out = d / ".ss/build"
    code = c.digest(out / "firmware.elf")
    out, image, segments = c.confirmed(d, fixture, code)
    verifier = Path(shutil.which(os.environ.get("SSRTOS_CLI", "ss"))).with_name("ss-verify.exe" if os.name == "nt"
                                                                               else "ss-verify")
    subprocess.run([verifier, d, "build"], capture_output=True, check=True, timeout=90)
    hw = fixture[1]
    with tempfile.TemporaryDirectory() as tmp:
        report = c.swd.application_symbol(out, Path(tmp), image, "link", "s_link_report", 44)
    plan = ss("flash", d, "--adapter", "cmsis-dap", "--probe", "PLAN00",
              "--confirm", hw["mcu"] + "@" + hw["board"])
    require(plan["dry_run"] and plan["command"] == c.swd.program_command("PLAN00", hw["mcu"]),
            "flash plan mismatch")
    return dict(board=PLAN[key][1], files=c.identity(fixture[0]), elf=code, config=image["configuration_sha256"],
                flash=sum(len(x) for _, x in segments), pins=hw["pins"], symbol=hex(report),
                check="PASS", board_status="UNKNOWN", action="dry_run")


def check(data, *, fresh=False):
    sdk = c.lineage.current() if fresh else c.lineage.campaign()
    require(data["profiles"].keys() == PLAN.keys() and data["sdk"] == c.identity(sdk)
            and not data["executed"], "unexpected profile inventory")
    for k, rec in data["profiles"].items():
        files, hw, _ = c.describe(make, k)
        require(rec["files"] == c.identity(files) and rec["pins"] == hw["pins"] and rec["board"] == PLAN[k][1]
                and rec["check"] == "PASS" and rec["board_status"] == "UNKNOWN" and rec["action"] == "dry_run"
                and c.replay.digest(rec["elf"]) and c.replay.digest(rec["config"])
                and 0 < rec["flash"] <= 131072 and 0x20000000 <= int(rec["symbol"], 16) <= 0x20020000 - 44,
                "fixture drift " + k)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    action = p.add_mutually_exclusive_group()
    action.add_argument("--prepare", type=Path)
    action.add_argument("--audit", type=Path)
    p.add_argument("--profile", choices=PLAN)
    p.add_argument("--out", type=Path, help="new output file, all profiles only")
    args = p.parse_args()
    if not (args.prepare or args.audit):
        require(not (args.out or args.profile), "use --prepare/--audit")
        check(c.read(SAVED))
        print("PASS external test software only. Wiring and device results UNKNOWN.")
    else:
        roots = (args.prepare or args.audit).resolve()
        require(not args.out or not args.profile, "all profiles required")
        profiles = {}
        for item in [args.profile] if args.profile else PLAN:
            record = (prepare if args.prepare else audit)(roots, item)
            profiles[item] = record
            print(item, record["elf"][:12], record["pins"], "dry run only", flush=True)
        if args.out:
            summary = dict(executed=False, sdk=c.identity(c.lineage.current()), profiles=profiles)
            check(summary, fresh=True)
            c.write_new(args.out, summary)
