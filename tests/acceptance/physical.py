"""Bounded-size board receipts. Neither collection nor replay opens a probe."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import tomllib

import baseline
import relocate
import replay
from replay import guard, prepare, require, swd
import clock_bench

ROOT = baseline.ROOT
PUBLIC = Path(__file__).resolve().parent / "validation"
SCHEMA = "ssrtos-board-observation-1"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def collect(project, directory, *, sdk=ROOT):
    """Only consume already verified logs, preserving the actual build-time input IDs."""
    program, obs = (replay.read(directory / (n + ".json")) for n in ("flash", "observation"))
    out = project / ".ss/build"
    manifest, image = (replay.read(out / (n + ".json")) for n in ("evidence", "image"))
    for name in ("image.json", "commands.json", "firmware.elf", "firmware.hex", "firmware.bin"):
        require(digest(out / name) == manifest["files"][name], "file no longer matches " + name)
    require(not image["simulation"] and not manifest["simulation"] and image["outcome"] == "IMAGE_CONSISTENT"
            and image["elf_sha256"] == program["elf"] == manifest["files"]["firmware.elf"]
            and image["configuration_sha256"] == program["config"] and image["mode"] == program["mode"],
            "inconsistent build, flash and sample identities")
    segs = swd.flash_ranges((out / "firmware.elf").read_bytes(), program["model"], 131072)
    require(program["segments"] == [[hex(addr), len(raw)] for addr, raw in segs], "wrong load ranges")
    require(not (set(program) | set(obs)) & {"probe", "serial", "path", "port"}, "remove private fields")
    commands = relocate.canonical((out / "commands.json").read_bytes(), str(project.resolve()), str(sdk.resolve()))
    source = dict(inputs=baseline.identity(manifest["inputs"]), sdk=baseline.identity(manifest["inputs"]["sdk"]),
                  toolchain=manifest["toolchain"], kernel=manifest["kernel"], commands=manifest["command_digest"],
                  normalized=commands, project=manifest["inputs"]["project"])
    for name, value in source["project"].items():
        require(digest(project / name) == value, "changed project file " + name)
    size = dict(flash=image["flash"]["programmed_bytes"], ram=image["ram"]["loaded_or_reserved"],
                timer=image["time_enforcement"], cache=image["cache"])
    return dict(schema=SCHEMA, program=program, observation=obs, source=source, image=size,
                rates=image.get("clock_tree"), hex=image["hex_sha256"], bin=image["bin_sha256"])


def check_identity(row, hw, system):
    p, o = row["program"], row["observation"]
    part = swd.DEVICES[hw["mcu"]]
    require(row["schema"] == SCHEMA and all(p[k] == o[k] for k in ("board", "model", "elf", "cpuid", "idcode"))
            and p["model"] == hw["mcu"] and p["board"] == hw["mcu"] + "@" + hw["board"]
            and int(p["cpuid"], 16) >> 4 & 4095 == part.part and int(p["idcode"], 16) & 4095 == part.device,
            "probe/model/board mismatch")
    sizes = {part.kib, 512} if p["model"] == "STM32G474RCT6" else {part.kib}
    require(p["flash_kib_observed"] in sizes and p["verified"] is True and p["rdp"] == "aa"
            and p["write_protection"] is False and p["artifact"] == "PASS" and p["mode"] == system["mode"]
            and p["status"] == p["mode"].upper() and "probe" not in p and "probe" not in o,
            "bad preflight or missing artifact checks")
    require(p["mode"] != "Protected" or p["lean_theorems"] > 0, "missing configuration proof")
    require(p["segments"][0][0] == "0x8000000" and 0 < hw["flash_bytes"] <= part.kib * 1024, "wrong memory")
    last = 0x8000000
    for addr, size in p["segments"]:
        base = int(addr, 16)
        require(last <= base < base + size <= 0x8000000 + min(131072, hw["flash_bytes"]), "unexpected LOAD")
        last = base + size
    require(0 < row["image"]["flash"] <= 131072 and 0 < row["image"]["ram"] <= hw["ram_bytes"], "bad size")
    src = row["source"]
    keys = ("inputs", "sdk", "toolchain", "kernel", "commands")
    require(all(replay.digest(value) for value in [p["elf"], p["config"], row["bin"], row["hex"],
            src["normalized"]["canonical"], *(src[k] for k in keys), *src["project"].values()]), "invalid digest")
    require(replay.utc(o["observed_utc"]) >= replay.utc(p["observed_utc"]) and o["matched_elf"] is True
            and o["result"] == "PASS" and o["vtor"] == "0x8000000" and o["cfsr"] == 0
            and (o["systick_load"] + 1) * system["kernel"]["tick_hz"] == hw["cpu_hz"], "wrong execution")


def check(row, hw, system):
    check_identity(row, hw, system)
    o, rates = row["observation"], row["rates"]
    require(o["frequency_measured"] is False and o["test"] == system["name"], "wrong observation")
    require(hw["cpu_hz"] == rates["cpu_hz"] == rates["systick_hz"], "invalid SysTick")
    if system["mode"] == "Protected":
        meter = row["image"]["timer"]
        require(meter["unit_counts"] * system["kernel"]["tick_hz"] == rates["budget_hz"]
                and meter["forced_compare_vector"] and meter["proven_stop_bound"] is None,
                "bad quota frequency or unsupported time claim")


def clock(board, case, source, row):
    require(source in ("pll", "hsi") and case in ("core", "quota", "timer"), "invalid fixture")
    with tempfile.TemporaryDirectory(prefix="clock-replay-") as tmp:
        d = clock_bench.project(board, case, source == "pll", Path(tmp).resolve())
        inputs = {p.name: digest(p) for p in d.iterdir() if p.is_file() and p.name != ".bench-generated"}
        require(inputs == row["source"]["project"], "different clock fixture inputs")
        hw, s = (tomllib.loads((d / (n + ".toml")).read_text("utf8")) for n in ("hardware", "system"))
    check(row, hw, s)
    p, o = row["program"], row["observation"]
    model = hw["mcu"]
    require(o["halted_for_snapshots"] and o["flash_kib_observed"] == p["flash_kib_observed"], "snapshot")
    pll = clock_bench.confirmed(o, model)
    require((pll is not None) == (source == "pll") and (pll or o["hsi_field"] is True), "clock readback")
    require(clock_bench.profile(model, {"clock_tree": row["rates"]}) == pll, "wrong clock plan")
    counter = pll.counter if pll else hw["cpu_hz"]
    require(row["rates"]["budget_hz"] == counter, "clock tree and timer disagree")
    if case == "quota":
        guard.validate_plan(hw, s)
        guard.replay(p, o, s)
        require(o["trace"]["summary"]["coalesced_ticks"] == 0, "lost ticks")
    else:
        require(set(o["delta"]) == {"rounds", "ticks", "work" if case == "core" else "peer_sequence"},
                "missing functional progression")
        replay.check_standard(board, case, o, row["image"])
    return len(o.get("trace", {}).get("rows", []))


def rerun(board, case, row):
    """Re-materialize the reviewed pin-free fixture, including its generated inputs."""
    with tempfile.TemporaryDirectory(prefix="rerun-") as tmp:
        d = prepare.prepare(board, case, Path(tmp).resolve())
        inputs = {p.name: digest(p) for p in d.iterdir() if p.is_file() and p.name != ".bench-generated"}
        require(inputs == row["source"]["project"], "different regression fixture inputs")
        hw, system = (tomllib.loads((d / (n + ".toml")).read_text("utf8")) for n in ("hardware", "system"))
    require(not any(hw.get(k) for k in ("pins", "sdram", "clock", "vendor", "external")), "unreviewed pads")
    protected = system["mode"] == "Protected"
    if protected:
        guard.validate_plan(hw, system)
    program = row["program"]
    previous = replay.utc(program["observed_utc"])
    intervals = 0
    last_round = 0
    minimum = {("f407ve", "adc_window"): 2, ("g474rc", "records"): 1}.get((board, case), 0)
    require(len(row.get("repeat", [])) >= minimum, "missing repeated observation")
    for o in [row["observation"], *row.get("repeat", [])]:
        check(dict(row, observation=o), hw, system)
        now = replay.utc(o["observed_utc"])
        require(now > previous and o["halted_for_snapshots"] and o["hsi_field"]
                and o["flash_kib_observed"] == program["flash_kib_observed"], "regression snapshot")
        previous = now
        if protected:
            guard.replay(program, o, system)
        else:
            replay.check_standard(board, case, o, row["image"])
        if case in ("adc_window", "records"):
            require(o["snapshots"][0]["rounds"] > last_round, "progress lost between sessions")
            last_round = o["snapshots"][1]["rounds"]
        intervals += len(o.get("trace", {}).get("rows", []))
    return intervals


def regressions(path, capture=None):
    if capture:
        data = {}
        for key in capture:
            directory = ROOT / "target/live" / key
            row = collect(ROOT / "target/next-regression" / key, directory)
            if key == "f407ve-adc_window":
                row["repeat"] = [replay.read(directory / (n + ".json")) for n in ("repeat", "confirm")]
            if key == "g474rc-records":
                row["repeat"] = [replay.read(directory / "repeat.json")]
            data[key] = row
    else:
        data = replay.read(path)
    require(data, "no regression data")
    count = 0
    for key, row in data.items():
        board, case = key.split("-")
        count += rerun(board, case, row)
        print(key, row["program"]["elf"][:12], row["observation"].get("delta"))
    if capture:
        with path.open("x", encoding="utf8", newline="\n") as dest:
            json.dump(data, dest, sort_keys=True, separators=(",", ":"))
            dest.write("\n")
    print(f"PASS {len(data)} pin-free regressions including {count} recorded intervals")
    return data


def clocks(path, capture):
    if capture:
        rows = {}
        for key in capture:
            board, case, source = key.split("-")
            d = ROOT / "target/clock" / source / (board + "-" + case)
            rows[key] = collect(d, ROOT / "target/live" / key)
    else:
        rows = replay.read(path)
    count = sum(clock(*key.split("-"), row) for key, row in rows.items())
    if capture:
        with path.open("x", encoding="utf8", newline="\n") as dest:
            json.dump(rows, dest, sort_keys=True, separators=(",", ":"))
            dest.write("\n")
    print(f"PASS replayed {len(rows)} guarded board runs including {count} dispatch intervals")
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, default=PUBLIC / "clock-m4.json")
    parser.add_argument("--collect", nargs="+", help="write a new file from selected local case IDs")
    parser.add_argument("--regression", action="store_true", help="check pin-free HSI regression fixtures")
    args = parser.parse_args()
    (regressions if args.regression else clocks)(args.file, args.collect)
