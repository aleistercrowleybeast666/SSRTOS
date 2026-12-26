"""Create a separate, explicitly instrumented SDK. Never patch the normal SDK or kernel."""
from pathlib import Path
from hashlib import sha256
import argparse
import os
import tempfile
import shutil
import json
import subprocess
import alpha_support as c
from alpha_support import require, identity, swd
import mix
import port_inputs

# RCC_CSR/RCC_RSR, remove flags, cold-power flags, software reset flag, ledger ID.
# The silicon family and the diagnostic layout version are both included in this ID.
PARTS = {
    'f407ve': (0x40023874, 24, 0x0a000000, 28, 0x44530141),
    'g474rc': (0x40021094, 23, 0x08000000, 28, 0x44530147),
    'h743zi': (0x580244d0, 16, 0x00a00000, 24, 0x44530174),
}
ENTRY = "arch/arm/entry.S"


def plan(board):
    model, _, _, _, kib = c.prepare.BOARDS[board]
    end = swd.DEVICES[model].ram + kib * 1024
    status, clear, power, software, magic = PARTS[board]
    return dict(address=end-512, supervisor=end-49152, power=power, magic=magic,
                status=status, rmvf=1 << clear, software=1 << software)


def entry(board):
    text = (c.ROOT / ENTRY).read_text('ascii')
    patch = (c.HERE / 'reset_stamp.S.in').read_text('ascii')
    mark = "Reset_Handler:\n    cpsid i\n"
    for k, v in plan(board).items():
        patch = patch.replace("@" + k.upper() + "@", hex(v))
    require("@" not in patch and text.count(mark) == 1, "entry site changed")
    return text.replace(mark, mark + patch).encode("ascii")


def inputs(board, *, archived=False, ports=False):
    require(not (archived and ports), "mixed diagnostic revisions")
    if ports:
        require(board in ("f407ve", "h743zi"), "no port monitor for this board")
        sdk = port_inputs.inputs()
    else:
        sdk = c.lineage.campaign() if archived else c.lineage.current()
    return {**sdk, ENTRY: sha256(entry(board)).hexdigest()}


def stage(path, board, *, ports=False):
    require(board in PARTS and not path.exists(), "use a fresh empty destination")
    sdk = path / "sdk"
    # A physically separate tree avoids accidental inclusion in a released SDK.
    source = inputs(board, ports=ports)
    if ports:
        port_inputs.check_host()
    for key in source:
        file = sdk / key
        file.parent.mkdir(exist_ok=True, parents=True)
        if key != ENTRY:
            shutil.copyfile(c.ROOT / key, file)
        else:
            file.write_bytes(entry(board))
    for src in (c.ROOT / "tests/hardware").glob("*.py"):
        dest = sdk / "tests/hardware" / src.name
        dest.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(src, dest)
    mix.make(path / "project", board, True)
    (path / "EXPERIMENTAL.txt").write_text(
        "Diagnostic SDK only. Excludes upper 16 KiB, reads prior report on retained boots, "
        "clears RCC reset flags. Never distribute this SDK or flash another project.\n", "ascii")


def fixture_for(board, pll, duplex):
    if duplex is None:
        return c.describe(mix.make, board, True, pll)
    import duplex_can
    require(board == "f407ve" and pll and duplex in duplex_can.ROLES, "wrong CAN trial profile")
    return c.describe(duplex_can.make, duplex)


def matching_tools(board, toolchain, ports):
    if ports:
        return port_inputs.toolchain(board, toolchain)
    return toolchain in c.read(c.board_delta.BUILDS)["tools"]


def checked(path, board, verify=True, *, edges=False, duplex=None, ports=False):
    require(not (duplex and edges), "separate experimental images")
    sdk, project = path / "sdk", path / "project"
    require(not (ports and edges), "separate timing and port images")
    if ports:
        port_inputs.check_host()
    expected = inputs(board, ports=ports)
    if edges:
        from edges import inputs as measured_inputs
        expected = measured_inputs(board)
    c.lineage.baseline.file_map(sdk, expected, "instrumented SDK")
    fixture, hw, cfg = fixture_for(board, True, duplex)
    require(c.files(project) == fixture, "diagnostic project changed")
    if verify:
        command(path, "verify")
    out = project / ".ss/build"
    image, ev = (c.read(out / (n + ".json")) for n in ("image", "evidence"))
    require(ev["inputs"] == dict(sdk=expected, project=fixture) and image["mode"] == "Protected"
            and not image["simulation"] and image["outcome"] == "IMAGE_CONSISTENT"
            and matching_tools(board, ev["toolchain"], ports)
            and ev["toolchain"] == ev["files"]["toolchain.json"], "wrong image")
    for f in ("firmware.elf", "firmware.bin", "firmware.hex", "commands.json", "image.json",
              "toolchain.json", "report.json"):
        require(ev["files"][f] == c.digest(out / f), "altered " + f)
    model, cfg = hw["mcu"], plan(board)
    ranges = swd.flash_ranges((out / "firmware.elf").read_bytes(), model, 131072)
    require(all(0x08000000 <= a < a + len(data) <= 0x08020000 for a, data in ranges), "flash range")
    end = swd.DEVICES[model].ram + hw["ram_bytes"]
    require(end + 16384 == cfg["address"] + 512
            and all(p["partition"]["ram"] + p["partition"]["ram_bytes"] <= end
                    for p in image["applications"]) and not hw.get("dcache"), "reset ledger overlap")
    with tempfile.TemporaryDirectory() as tmp:
        address = swd.application_symbol(out, Path(tmp), image, "supervisor", "s_mix_report", 144)
        require(address == cfg["supervisor"], "different supervisor layout " + hex(address))
        if duplex:
            watch = swd.application_symbol(out, Path(tmp), image, "supervisor", "s_can_watch", 72)
            require(watch == address + 144, "different CAN counters layout " + hex(watch))
    return out, image, ranges


def binding(out):
    image, ev, report = (c.read(out / (key + ".json")) for key in ("image", "evidence", "report"))
    return dict(inputs=identity(ev["inputs"]), kernel=ev["kernel"], commands=ev["command_digest"],
                toolchain=ev["toolchain"], elf=image["elf_sha256"], image=c.digest(out / "image.json"),
                config=image["configuration_sha256"], verified=report["verification"]["status"],
                lean=report["lean"]["theorems"], flash=image["flash"]["programmed_bytes"],
                segment_padding=image["flash"]["segment_padding_bytes"],
                ram=image["ram"]["loaded_or_reserved"], charge=image["time_enforcement"]["unit_counts"],
                segments=[[hex(x["lma"]), x["file_bytes"]] for x in image["segments"] if x["file_bytes"]])


def check_binding(board, meta, flashed, *, pll=True, edges=False, archived=False, duplex=None, ports=False):
    model = c.prepare.BOARDS[board][0]
    dev = swd.DEVICES[model]
    clock = mix.profile(board)
    project, _, _ = fixture_for(board, pll, duplex)
    require(not (ports and edges), "separate timing and port images")
    sdk = inputs(board, archived=archived, ports=ports)
    if edges:
        from edges import inputs as measured_inputs
        sdk = measured_inputs(board, archived=archived)
    require(meta["inputs"] == identity(dict(sdk=sdk, project=project))
            and matching_tools(board, meta["toolchain"], ports)
            and all(c.replay.digest(meta[k]) for k in ("elf", "kernel", "commands", "image", "config"))
            and meta["verified"] == "PASS" and meta["lean"] > 0
            and 0 < meta["ram"] <= 1024 * (c.prepare.BOARDS[board][-1] - 16)
            and meta["charge"] * 500 == (clock.counter if pll else c.prepare.BOARDS[board][2]*1000000),
            "unverified project, counter or toolchain")
    require(flashed["model"] == model and "probe" not in flashed
            and flashed["board"] == model + ("@SWD-PLL" if pll else "@SWD-HSI")
            and int(flashed["cpuid"], 16) >> 4 & 4095 == dev.part
            and int(flashed["idcode"], 16) & 4095 == dev.device
            and flashed["flash_kib_observed"] in ((256, 512) if board == "g474rc" else (dev.kib,))
            and flashed["verified"] is True and flashed["write_protection"] is False
            and flashed["rdp"] == "aa" and flashed["artifact"] == "PASS"
            and flashed["mode"] == "Protected" and flashed["status"] == "PROTECTED"
            and flashed["lean_theorems"] == meta["lean"]
            and all(flashed[k] == meta[k] for k in ("elf", "config", "segments")), "target mismatch")
    end = 0x08000000
    size = 0
    for base, length in flashed["segments"]:
        start = int(base, 16)
        require(end <= start < start + length <= 0x08020000, "bad internal Flash segment")
        end = start + length
        size += length
    require(0 < meta["flash"] == size - meta["segment_padding"] and 0 <= meta["segment_padding"] < size, "segment count")


def command(path, action):
    require(action in ("build", "verify"), "local build commands only")
    env = dict(os.environ, SSRTOS_SDK=str((path / "sdk").resolve()))
    p = subprocess.run([env.get("SSRTOS_CLI", "ss"), action, str(path / "project"), "--json"],
                       capture_output=True, env=env, timeout=300)
    require(p.returncode == 0, (p.stdout + p.stderr).decode("utf8", "replace")[:960])
    return json.loads(p.stdout)["data"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board", choices=PARTS)
    parser.add_argument("path", type=Path)
    parser.add_argument("--build", action="store_true", help="create, build and verify (no flash)")
    parser.add_argument("--port-sdk", action="store_true", help="pinned post-Alpha bench source and release tools")
    args = parser.parse_args()
    path = args.path.resolve()
    if args.build:
        stage(path, args.board, ports=args.port_sdk)
        command(path, "build")
    out, image, _ = checked(path, args.board, ports=args.port_sdk)
    print("PASS diagnostic", args.board, image["elf_sha256"], identity(inputs(args.board)))
