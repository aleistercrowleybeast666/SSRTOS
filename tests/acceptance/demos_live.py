"""Offline checks for the exact demonstration images. Never opens a probe."""
import argparse
from hashlib import sha256
import json
import tomllib

from physical import ROOT, PUBLIC, check, collect, digest, prepare, replay, require
import demos


def multiboard_hardware(board):
    mcu, pins, mhz, _, ram = prepare.BOARDS[board]
    return (f'version = 1\nmcu = "{mcu}"\npackage = "LQFP{pins}"\nboard = "SWD-HSI"\n'
            f'cpu_hz = {mhz * 1000000}\nflash_bytes = 131072\nram_bytes = {ram * 1024}\n'
            'ram_bank = "Main"\nicache = false\ndcache = false\ndevices = []\n\n[pins]\n\n[external]\n')


def validate(board, case, row):
    origin = ROOT / "examples" / case
    hw_text = (multiboard_hardware(board) if case == demos.MULTI
               else (origin / "hardware.toml").read_text("utf8"))
    hw, system = tomllib.loads(hw_text), demos.template(case, "system")
    require(hw["mcu"] == prepare.BOARDS[board][0], "board and MCU do not agree")
    files = {"hardware.toml": sha256(hw_text.encode()).hexdigest(),
             "system.toml": digest(origin / "system.toml")}
    for app in system["apps"]:
        files.update({src: digest(origin / src) for src in app["sources"]})
    files.update({path.name: digest(path) for path in origin.glob("*.h")})
    require(files == row["source"]["project"], "demonstration inputs changed")
    demos.validate(hw, system)
    check(row, hw, system)
    p, o = row["program"], row["observation"]
    require(o["flash_kib_observed"] == p["flash_kib_observed"], "chip density changed")
    require(o["test"] == case, "wrong demonstration")
    return demos.replay(o)


def platform_identity(board, row):
    out = ROOT / "target/demos" / board / demos.MULTI / ".ss/build/toolchain.json"
    require(digest(out) == row["source"]["toolchain"], "compiler record changed")
    record = replay.read(out)
    return dict(tools=record["tools"], cpu=record["cpu"], abi=record["gcc_abi"],
                profile=record["profile_sha256"],
                libraries={k: v["sha256"] for k, v in record["runtime_libraries"].items()})


def check_platform(board, platform):
    profile = ROOT / "tools/profiles/protected-v1.toml"
    pinned = tomllib.loads(profile.read_text("utf8"))
    cpu, fpu = ("cortex-m7", "fpv5-d16") if board == "h743zi" else ("cortex-m4", "fpv4-sp-d16")
    expected = dict(pinned["libraries"], libgcc=pinned["libgcc"][cpu])
    flags = ["-mthumb", f"-mcpu={cpu}", f"-mfpu={fpu}", "-mfloat-abi=hard"]
    require(platform["cpu"] == cpu and platform["abi"] == flags
            and platform["libraries"] == expected and platform["profile"] == digest(profile),
            "different platform ABI, profile or runtime library")
    for key, tool in (("gcc", "gcc"), ("rust_commit", "rustc"), ("lean", "lean"), ("binutils", "ld")):
        require(pinned[key] in platform["tools"][tool], "compiler version mismatch")


def multiboard(path, capture=False):
    boards = ("f407ve", "g474rc", "h743zi")
    if capture:
        rows = {board: collect(ROOT / "target/demos" / board / demos.MULTI,
                               ROOT / "target/live" / (board + "-multiboard")) for board in boards}
        for board, row in rows.items():
            row["platform"] = platform_identity(board, row)
    else:
        rows = replay.read(path)
    require(set(rows) == set(boards), "all three reference boards required")
    require(len({row["source"]["sdk"] for row in rows.values()}) == 1, "inconsistent SDK")
    require(rows["f407ve"]["source"]["toolchain"] == rows["g474rc"]["source"]["toolchain"],
            "inconsistent Cortex-M4 toolchain records")
    for board, row in rows.items():
        check_platform(board, row["platform"])
        require(row["platform"]["tools"] == rows["f407ve"]["platform"]["tools"], "different tools")
    require(len({row["program"]["elf"] for row in rows.values()}) == 3, "duplicated board firmware")
    for board, row in rows.items():
        summary = validate(board, demos.MULTI, row)
        print(board, row["program"]["elf"][:12], summary["delta"])
    if capture:
        with path.open("x", encoding="utf8", newline="\n") as dest:
            json.dump(rows, dest, sort_keys=True, separators=(",", ":"))
            dest.write("\n")
    print("PASS same application and system inputs, three guarded target images")
    return rows


def peripheral(board, case, capture=False):
    path = PUBLIC / (case + ".json")
    if capture:
        row = collect(ROOT / "target/demos" / board / case, ROOT / "target/live" / (board + "-" + case))
    else:
        row = replay.read(path)
    checked = validate(board, case, row)
    if capture:
        with path.open("x", encoding="utf8", newline="\n") as dest:
            json.dump(row, dest, sort_keys=True, separators=(",", ":"))
            dest.write("\n")
    print("PASS", case, row["program"]["elf"][:12], checked)
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", action="store_true", help="archive already verified local observations")
    parser.add_argument("--case", choices=sorted(demos.CASES), default=demos.MULTI)
    args = parser.parse_args()
    if args.case == demos.MULTI:
        multiboard(PUBLIC / "multiboard.json", args.collect)
    elif args.case == demos.DISPLAY:
        peripheral("f407ve", demos.DISPLAY, args.collect)
