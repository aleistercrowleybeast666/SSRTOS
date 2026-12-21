"""H743 instruction-cache comparison. Default checks archives. --witness briefly halts and resumes, never flashes."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import re
import tempfile
import time
import tomllib

import board_delta
import measured
from physical import PUBLIC, ROOT, baseline, check_identity, collect, prepare, replay, require, swd
from measured import samples

MODEL = "STM32H743ZIT6"
KEY = "h743zi-benchmark"
RESULTS = PUBLIC / "icache.json"


def project(enabled):
    with tempfile.TemporaryDirectory(prefix="ss-icache-") as tmp:
        d = prepare.prepare("h743zi", "benchmark", Path(tmp).resolve())
        if enabled:
            with (d / "hardware.toml").open("ab") as f:
                f.write(b"icache = true\n")
        files = {p.name: measured.digest(p) for p in d.iterdir() if p.name != ".bench-generated"}
        hw, cfg = [tomllib.loads((d / (k + ".toml")).read_text("utf8")) for k in ("hardware", "system")]
    require(hw == {"board": "SWD-HSI", "mcu": MODEL, "version": 1, "package": "LQFP144",
                   "cpu_hz": 64000000, "flash_bytes": 131072, "ram_bytes": 524288,
                   **({"icache": True} if enabled else {})}
            and cfg["name"] == "benchmark" and cfg["mode"] == "Standard"
            and cfg["kernel"]["cycle_trace"] and cfg["kernel"]["tick_hz"] == 1000, "unsupported experiment")
    return files, hw, cfg


def verify(row, enabled):
    files, hw, cfg = project(enabled)
    check_identity(row, hw, cfg)
    src, obs, flashed = row["source"], row["observation"], row["program"]
    cache = row["image"]["cache"]
    builds = replay.read(board_delta.BUILDS)
    ref = builds["runs"][KEY]
    require(src["project"] == files and src["sdk"] == baseline.identity(builds["sdk"]) and
            src["inputs"] == baseline.identity({"sdk": builds["sdk"], "project": files})
            and src["toolchain"] == ref["source"]["toolchain"]
            and row["rates"] == builds["extra"][KEY]["rates"], "different workload, clocks or tools")
    if not enabled:
        board_delta.same_receipt(KEY, ref, builds["extra"][KEY], row)
    require(cache["compiled"] is cache["instruction_requested"] is enabled and cache["data_requested"] is False,
            "wrong requested cache")
    require(obs["clock_hz_configured"] == 64000000 and obs["hsi_field"] is obs["halted_for_sampling"] is True
            and obs["flash_kib_observed"] == flashed["flash_kib_observed"] == 2048, "capture conditions")
    measured.dwt(obs, hw["cpu_hz"])
    witness = row["readback"]
    require(witness["elf"] == flashed["elf"] and witness["sha256"] == obs["sha256"]
            and witness["finish_address"] == obs["finish_address"] and witness["matched_elf"] is True
            and all(witness[k] == obs[k] for k in ("idcode", "cpuid", "cfsr", "systick_load", "hsi_field",
                                                   "vtor", "rcc_cfgr_raw", "flash_kib_observed", "benchmark_completed"))
            and replay.utc(witness["observed_utc"]) >= replay.utc(obs["observed_utc"])
            and int(witness["ccr"], 16) & 0x30000 == (0x20000 if enabled else 0),
            "different counter table, processor or cache readback")


def witness(d, log, probe, expected):
    """Re-read the sealed counters and SCB_CCR during the same pause. Do not reset or arm new counters."""
    row = collect(d, log)
    p, o = row["program"], row["observation"]
    require(p["model"] == MODEL and p["elf"] == expected and re.fullmatch("[a-f0-9]{64}", expected)
            and "readback" not in row, "expected a verified H743 bench and exact ELF")
    enabled = row["image"]["cache"]["instruction_requested"]
    files, _, _ = project(enabled)
    build, extra, _, sdk = board_delta.inspect(d, verify=True)
    require(build["project"] == files and sdk == replay.read(board_delta.BUILDS)["sdk"]
            and build["elf"] == expected and p["verified"] is True, "verify image before observing")
    board_delta.same_receipt(KEY, build, extra, row)
    out = d / ".ss/build"
    area = replay.read(out / "image.json")["cycle_trace"]
    require(area["bytes"] == samples.LENGTH and area["format"] == "SSC1"
            and 0x24000000 <= area["address"] <= 0x24080000 - samples.LENGTH, "wrong trace range")
    segs = swd.flash_ranges((out / "firmware.elf").read_bytes(), MODEL, 131072)
    finish = int(o["finish_address"], 16)
    require(0x24000000 <= finish <= 0x2407fffc and not finish % 4, "wrong finish address")
    nonwriting = swd.cycle_plan(MODEL, area["address"], samples.LENGTH, segs, finish)
    # Add exactly one read to the existing plan between halt and the unconditional resume.
    mark = 'echo [format "SS_CLOCK '
    extra_read = 'echo [format "SS_CCR %08x" [ss_read 0xe000ed14 32]]\n'
    script = "\n".join(nonwriting)
    require(script.count(mark) == 1, "different DWT readback plan")
    with tempfile.TemporaryDirectory(prefix="ss-ccr-") as scratch:
        tmp = Path(scratch)
        (tmp / "capture.cfg").write_text(script.replace(mark, extra_read + mark) + "\n", "ascii", newline="\n")
        cmd = swd.interface(probe) + ["-f", "target/" + swd.DEVICES[MODEL].target + ".cfg",
                                      "-c", "adapter speed 1000", "-f", "capture.cfg"]
        core = swd.confirm_core(probe, MODEL)
        require(all(core[k] == p[k] for k in ("cpuid", "idcode")), "unexpected reference device")
        output = swd.invoke(cmd, cwd=tmp, timeout=90)
        status = swd.cycle_status(output, MODEL, 63999, finish, core)
        ccr, = re.findall(r"(?m)^SS_CCR ([0-9a-fA-F]{8})\s*$", output)
        counters = samples.compare(tmp, segs, 64000000)
    require(counters["all_slots_filled"] and counters["metrics"] == o["metrics"], "changed original samples")
    status = {k: status[k] for k in ("idcode", "cpuid", "cfsr", "systick_load", "hsi_field", "vtor",
                                      "rcc_cfgr_raw", "flash_kib_observed", "benchmark_completed", "finish_address")}
    row["readback"] = dict(**status, elf=expected, sha256=counters["sha256"], ccr=hex(int(ccr, 16)),
                           observed_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), matched_elf=True)
    verify(row, enabled)
    return row


def check(data, negative=False):
    require(set(data) == {"off", "on"}, "expected two cache settings")
    for k, row in data.items():
        verify(row, k == "on")
    off, on = data["off"], data["on"]
    require(all(off["program"][k] == on["program"][k] for k in ("model", "board", "cpuid", "idcode"))
            and all(off["program"][k] != on["program"][k] for k in ("config", "elf"))
            and off["source"]["kernel"] != on["source"]["kernel"], "mixed board or duplicate images")
    if negative:
        for section, field, value in (("readback", "ccr", "0x200"), ("readback", "ccr", "0x70200"),
                                      ("readback", "sha256", off["observation"]["sha256"]),
                                      ("source", "project", off["source"]["project"]),
                                      ("observation", "wcet", 1234), ("program", "elf", off["program"]["elf"])):
            altered = deepcopy(on)
            altered[section][field] = value
            try:
                verify(altered, True)
            except ValueError:
                continue
            raise AssertionError("accepted " + field)


def save(path, content):
    with path.open("x", encoding="utf8", newline="\n") as f:
        json.dump(content, f, sort_keys=True, separators=(",", ":"))
        f.write("\n")


def main():
    arg = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = arg.add_mutually_exclusive_group()
    mode.add_argument("--witness", nargs=4, metavar=("PROJECT", "LOG", "PROBE", "ELF"))
    mode.add_argument("--pair", nargs=2, metavar=("OFF", "ON"), type=Path)
    arg.add_argument("--output", type=Path)
    args = arg.parse_args()
    if bool(args.witness or args.pair) != bool(args.output):
        arg.error("write a new file with --output only when collecting")
    if args.witness:
        d, logs, serial, elf = args.witness
        record = witness(Path(d).resolve(), Path(logs), serial, elf)
        save(args.output, record)
        print("PASS counter digest and CCR", record["readback"]["ccr"], elf)
        return
    data = (dict(zip(("off", "on"), map(replay.read, args.pair))) if args.pair else replay.read(RESULTS))
    check(data, True)
    if args.pair:
        save(args.output, data)
    print("PASS two H743 configurations, 14 x 32 DWT counters each, six rejection tests")


if __name__ == "__main__":
    main()
