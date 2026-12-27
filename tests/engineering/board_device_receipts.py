"""Publish pin-free hardware observations without private probe, unit or silicon identifiers."""
import argparse
from copy import deepcopy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

LAB = Path(__file__).resolve().parent
sys.path.insert(0, str(LAB.parent/"alpha"))
import port_devices as live
from port_devices import c, accept, images, guard, port_inputs, require

RESULT = LAB/"board-devices.json"
EXPECTED = {f"{site}-{case}" for site in live.PROFILES for case in images.CASES}


def inputs():
    files = [Path(__file__), Path(live.__file__), live.INDEX, Path(live.sites.__file__)]
    files += [c.ROOT/"tests/hardware"/(k+".py") for k in ("runner", "swd", "guard", "accept",
                                                          "adc_window", "stepped")]
    return {f.relative_to(c.ROOT).as_posix(): c.digest(f) for f in files}


def collect(source):
    rows, interruptions, installed = {}, [], {}
    for path in sorted(source.iterdir()):
        require(path.is_dir() and path.resolve().parent == source, "unexpected capture folder")
        if (path/"incomplete.json").exists():
            event = c.read(path/"incomplete.json")
            ref = c.read(path/"program.json")
            key = event["site"]+"-"+event["case"]
            require(path.name == "H7-adc_window-01" and key == "H7-adc_window"
                    and event["phase"] == "acquire" and event["reason"] == "RuntimeError"
                    and (event["site"], event["case"]) == (ref["site"], ref["case"])
                    and not (path/"checked.json").exists(), "unreviewed capture error")
            transcript = source.parent/("phys-"+path.name+".err")
            log = transcript.read_text("utf8", errors="replace")
            require(log.count("SS_DATA") == 2 and log.count("SS_LATER") == 1 and
                    "timed out while waiting for target halted" in log.split("SS_LATER")[1],
                    "unconfirmed second halt timeout")
            installed[key] = ref
            interruptions.append(dict(key=key, status="UNKNOWN", phase="second_halt_timeout",
                                      utc=event["utc"], elf=ref["program"]["elf"],
                                      log=c.digest(transcript), operation=c.digest(path/"program.json")))
            continue
        checked, program, raw = (c.read(path/(k+".json")) for k in ("checked", "program", "raw"))
        site, case = checked["site"], checked["case"]
        key = site + "-" + case
        repeat = key in installed
        require(not repeat or installed[key] == program, "different prior image")
        require(key in EXPECTED and path.name == key+("-02" if repeat else "-01") and key not in rows and
                checked["programmed"] is (not repeat) and checked["status"] == "PASS" and
                program == dict(site=site, case=case, program=raw["program"]) and
                raw["observation"] == c.read(path/"observation.json") and
                checked["raw"] == c.digest(path/"raw.json"), "different source record")
        require(live.replay(site, case, raw) == checked["delta"], "different on-site checks")
        for item in ("program", "observation"):
            for k in ("cpuid", "idcode"):
                del raw[item][k]
        rows[key] = dict(site=site, case=case, archive=checked["raw"], record=raw)
    return dict(schema=1, inputs=inputs(), sdk=port_inputs.SDK, results=rows, interruptions=interruptions,
                scope="Two sites, four internal profiles each. No hardware transfer to other parts.")


def check(key, entry):
    site, case, row = entry["site"], entry["case"], entry["record"]
    require(key == site+"-"+case and key in EXPECTED and c.replay.digest(entry["archive"]),
            "wrong device sample")
    board = live.PROFILES[site]
    with TemporaryDirectory() as tmp:
        hw, system, expected = live.fixture(board, case, Path(tmp).resolve())
    p, o, image, src = (row[k] for k in ("program", "observation", "image", "source"))
    elf, binary, config, item = live.contract(board, case)
    forbidden = {"serial", "probe", "uid", "cpuid", "idcode", "port", "path"}
    require(not forbidden.intersection(set(p) | set(o)), "private identifier")
    require(p["model"] == o["model"] == hw["mcu"] and p["board"] == o["board"] == hw["mcu"]+"@SWD-HSI"
            and p["flash_kib_observed"] == o["flash_kib_observed"] == c.swd.DEVICES[hw["mcu"]].kib
            and p["verified"] is True and p["write_protection"] is False and p["rdp"] == "aa"
            and p["mode"] == o["mode"] == "Protected" and p["artifact"] == "PASS"
            and p["lean_theorems"] == item["checks"] and p["config"] == config
            and p["elf"] == o["elf"] == elf and row["bin"] == binary and c.replay.digest(row["hex"])
            and src["project"] == expected and src["sdk"] == port_inputs.SDK
            and all(c.replay.digest(src[k]) for k in ("kernel", "commands", "inputs", "toolchain"))
            and c.replay.utc(p["observed_utc"]) < c.replay.utc(o["observed_utc"]), "mismatched image")
    end = 0x08000000
    require(p["segments"][0][0] == hex(end), "wrong image base")
    for addr, size in p["segments"]:
        require(end <= int(addr, 16) < int(addr, 16)+size <= 0x08020000, "outside bench flash")
        end = int(addr, 16) + size
    clock = hw["cpu_hz"]
    require(image["flash"] == item["flash"] and 0 < image["ram"] <= hw["ram_bytes"]
            and image["timer"] == dict(source="TIM5_CH1", irq=50, forced_compare_vector=True,
                                       billing="dispatch intervals", hardware_status="UNKNOWN",
                                       proven_stop_bound=None, unit_counts=clock//500)
            and not image["cache"]["instruction_requested"] and not image["cache"]["data_requested"]
            and clock == row["rates"]["cpu_hz"] == row["rates"]["budget_hz"]
            and o["hsi_field"] is True and o["interval_s"] == 3 and int(o["ccr"], 16) & 0x30000 == 0
            and o["halted_before_sampling"] and o["halted_for_snapshots"], "clock or sampling mismatch")
    accept.validate_observation(case, board, o, elf)
    guard.replay(p, o, system)
    return o["delta"]


def verify(data):
    require(data["schema"] == 1 and data["inputs"] == inputs() and data["sdk"] == port_inputs.SDK
            and set(data["results"]) == EXPECTED, "incomplete device receipt")
    require(len(data["interruptions"]) == 1, "missing incomplete acquisition")
    event = data["interruptions"][0]
    row = data["results"]["H7-adc_window"]["record"]
    require(event["key"] == "H7-adc_window" and event["phase"] == "second_halt_timeout"
            and event["status"] == "UNKNOWN" and event["elf"] == row["program"]["elf"]
            and c.replay.digest(event["log"]) and c.replay.digest(event["operation"])
            and c.replay.utc(row["program"]["observed_utc"]) <= c.replay.utc(event["utc"])
            < c.replay.utc(row["observation"]["observed_utc"]), "lost first attempt")
    return {key: check(key, sample) for key, sample in data["results"].items()}


def controls(data):
    total = 0
    for key, sample in data["results"].items():
        tests = [(("program", "elf"), "0"*64), (("program", "verified"), False),
                 (("program", "config"), "0"*64), (("observation", "hsi_field"), False),
                 (("observation", "matched_elf"), False), (("observation", "halted_for_snapshots"), False),
                 (("observation", "delta", "rounds"), 0), (("observation", "interval_s"), 0),
                 (("image", "timer", "irq"), 1), (("image", "timer", "proven_stop_bound"), 1)]
        for path, value in tests:
            changed = deepcopy(sample)
            obj = changed["record"]
            for part in path[:-1]:
                obj = obj[part]
            require(obj[path[-1]] != value, "invalid negative case")
            obj[path[-1]] = value
            try:
                check(key, changed)
            except ValueError:
                total += 1
            else:
                raise ValueError("replay accepted modified record")
    print("PASS", total, "rejected changes")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--source", type=Path, help="optional private capture root")
    parser.add_argument("--out", type=Path, help="create new public receipt")
    parser.add_argument("--negative", action="store_true")
    args = parser.parse_args()
    require(__debug__ and (not args.out or args.source), "source directory required when writing")
    result = collect(args.source.resolve(strict=True)) if args.source else c.read(RESULT)
    print("PASS", verify(result))
    if args.negative:
        controls(result)
    if args.out:
        c.write_new(args.out, result)
    elif args.source:
        require(c.read(RESULT) == result, "stored device record changed")


if __name__ == "__main__":
    main()
