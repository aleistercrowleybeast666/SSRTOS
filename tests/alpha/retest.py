"""Observe a verified, already flashed internal fixture. No media, external UART or CAN peers."""
from pathlib import Path
from datetime import datetime, timezone
import tempfile
import time
import alpha_support as c
from alpha_support import require, identity, swd, physical, board_delta as bd, lineage
import controller_case as controller
import dma_cache
import demos_live
import demos
import alpha_delta as delta
import guard

CASES = frozenset(("device", "adc_window", "adc_trace", "io_trace", "stepped", "timer", "timer-pll",
                   "dma", "dma_recovery", "fdcan", "controller", "cached_dma", "multiboard", "records", "ram_fatfs", "ram_littlefs"))


def context(key, ref, sdk, folder):
    board, case = key.split('-', 1)
    require(board in c.BOARDS and case in CASES, "no unreviewed application")
    item = delta.entry(ref, key, folder, sdk)
    require("elf" in item, "previous image already reviewed")
    row, extra = delta.expand(ref, key, item, sdk)
    hw, system = c.config(folder)
    model = c.prepare.BOARDS[board][0]
    require(hw["mcu"] == model and not hw.get("external") and not hw.get("vendor")
            and row["project"] == c.files(folder), "unexpected wiring or input")
    expected = {"PB8": "CAN1_RX"} if key == "f407ve-controller" else {}
    require(hw.get("pins", {}) == expected, "external output not allowed")
    for d in hw.get("devices", []):
        name, settings = d["name"], d["settings"]
        require(name in {"CAN1", "FDCAN1", "ADC1", "ADC3", "TIM1", "TIM2", "SPI1", "USART2"},
                "device out of scope")
        if name == "USART2":
            require(settings.get("internal_test") == 1, "routed UART")
        if name.endswith("CAN1"):
            require(settings.get("external") == 0, "external CAN")
    out = folder / ".ss/build"
    image = c.read(out / "image.json")
    raw = (out / "firmware.elf").read_bytes()
    segments = swd.flash_ranges(raw, model, min(hw["flash_bytes"], 131072))
    require(row["elf"] == image["elf_sha256"] == physical.sha256(raw).hexdigest()
            and all(0x08000000 <= a < a + len(b) <= 0x08020000 for a, b in segments),
            "load segment or identity")
    if case == "multiboard" or case in demos.MEDIA:
        demos.validate(hw, system)
    if system["name"] in guard.CASES:
        guard.validate_plan(hw, system)
        guard.validate_layout(image, system["name"], model)
    if case == "controller":
        guard.check_instruction(c.read(controller.AFTER)["runs"][board]["udf_pc"], segments)
    if case == "cached_dma":
        guard.check_instruction(dma_cache.PC, segments)
        require(image["dma_staging"] == c.read(dma_cache.RECORD)["stage"], "DMA staging changed")
    return row, extra, image, segments


def board_check(key, row, extra, program, serial):
    board = key.split("-")[0]
    require(program["elf"] == row["elf"] and program["verified"] and program["config"] == row["config"]
            and program["mode"] == row["mode"] and program["model"] == c.prepare.BOARDS[board][0]
            and program["lean_theorems"] == extra["theorems"], "unverified program")
    core = swd.confirm_core(serial, program["model"])
    require(all(program[k] == v for k, v in core.items()), "different core or device")
    return core


def read_case(key, folder, args, program, serial, seconds=1.37):
    row, extra, image, segments = args
    core = board_check(key, row, extra, program, serial)
    board, case = key.split("-", 1)
    model, name = program["model"], extra["name"]
    out = folder / ".ss/build"
    with tempfile.TemporaryDirectory() as tmp:
        loc = Path(tmp)
        if case == "controller":
            addr = swd.application_symbol(out, loc, image, "supervisor", "s_bench_report", 64)
            info, groups = swd.read_status(serial, model, addr, 16, seconds, segments, loc,
                                           halt_check=board != "h743zi", phase_scan=True, bracket_commit=True)
            report = dict(elf=row["elf"], info=info, groups=groups, address=addr, utc=c.now())
            return dict(report=report, flash=program, segment_padding=image["flash"]["segment_padding_bytes"],
                        udf_pc=c.read(controller.AFTER)["runs"][board]["udf_pc"])
        if case == "cached_dma":
            info, groups = swd.read_status(serial, model, dma_cache.STAGE, 16, seconds, segments, loc,
                                           phase_scan=True, bracket_commit=True)
            report = dict(elf=row["elf"], info=info, groups=groups, utc=datetime.now(timezone.utc).isoformat())
            dma_cache.check_progress(report, row["elf"])
            pair = dma_cache.sample_pair(serial, segments, row["elf"], loc)
            return dict(core=core, report=report, pair=pair)
        halt = case != "dma"
        if not halt:
            core = swd.identify(serial, model)
        if name == demos.MULTI or name in demos.MEDIA:
            (loc / "firmware.elf").write_bytes((out / "firmware.elf").read_bytes())
            result = demos.observe(serial, model, out, loc, image, segments, name, seconds, halt)
        elif name in guard.CASES:
            result = guard.observe(serial, model, out, loc, image, segments, name, seconds, halt)
        else:
            local = loc / "firmware.elf"
            local.write_bytes((out / "firmware.elf").read_bytes())
            result = swd.observe(serial, model, local, segments, name, seconds, halt, image, out)
        return dict(board=program["board"], model=model, **core, elf=row["elf"], **result,
                    observed_utc=c.now())


def assemble(key, project, program, args, observations):
    row, extra, image, segments = args
    if key.endswith("-controller"):
        return observations[0]
    if key.endswith("-cached_dma"):
        return dict(schema="ssrtos-h743-cache-1", flash=program, report=observations[0]["report"],
                    pair=observations[0]["pair"], repeat=observations[1], stage=image["dma_staging"],
                    segment_padding=image["flash"]["segment_padding_bytes"])
    record = c.receipt(program, project, observations[0])
    if extra["name"] in demos.MEDIA:
        record["qemu"] = c.read(project / ".ss/qemu.json")
    if len(observations) > 1:
        record["repeat"] = observations[1:]
    return record


def validate(key, row, extra, record, sdk, tools):
    board, case = key.split("-", 1)
    require(case in CASES, "unlisted trial")
    if case == "controller":
        old = c.read(controller.AFTER)["runs"][board]
        return controller.check_case(board, dict(record, row=row, extra=extra), old, sdk, tools)
    if case == "cached_dma":
        return dma_cache.check(dict(record, row=row, extra=extra), sdk=sdk)
    bd.same_receipt(key, row, extra, record)
    require(record["source"]["sdk"] == identity(sdk)
            and all(row["source"][k] == record["source"][k] for k in bd.SRC_FIELDS), "mixed SDK or build")
    if case == "multiboard":
        return demos_live.validate(board, demos.MULTI, record)["delta"]
    if case in demos.MEDIA:
        hw, system = (demos.template(case, name) for name in ("hardware", "system"))
        require(record["source"]["project"] == demos.media_fixture.digests(case[4:]), "changed RAM medium")
        demos.validate(hw, system)
        physical.check(record, hw, system)
        p, o, sim = record["program"], record["observation"], record["qemu"]
        extra_inputs = {n: c.digest(c.ROOT / n) for n in
                        ("tests/simulation/include/ss_probe.h", "tests/simulation/include/ss_context_probe.h")}
        require(sim["inputs"] == identity(dict(sdk={**sdk, **extra_inputs}, project=row["project"]))
                and o["flash_kib_observed"] == p["flash_kib_observed"] and o["test"] == case
                and o["model"] == "STM32F407VET6" and o["halted_for_snapshots"] and o["hsi_field"],
                "unexpected media fixture")
        require(c.replay.digest(sim["elf"]) and c.replay.digest(sim["report"]) and sim["elf"] != p["elf"]
                and sim["log"].startswith(f"PASS SSRTOS {case} firmware self-test on netduinoplus2 ")
                and all(s in sim["log"] for s in ("THREAD 0 ", "THREAD 1 ", "RESULT 0 FAULTS 0")),
                "incomplete file system simulation")
        return demos.replay(o)["delta"]
    if case == "timer-pll":
        physical.clock(board, "timer", "pll", record)
    else:
        bd.live_check(key, record)
        if case in {"io_trace", "adc_trace", "adc_window", "stepped", "device", "dma_recovery", "records"}:
            physical.rerun(board, case, record)
    return record["observation"]["delta"]


def check(data):
    builds, changed = delta.load()
    runs = data["runs"]
    require(runs.keys() == changed and data["schema"] == "ssrtos-alpha-targets-1"
            and data["comparison"] == c.digest(delta.DATA), "missing or stale retest")
    for key, record in runs.items():
        validate(key, builds["runs"][key], builds["extra"][key], record, builds["sdk"], builds["tools"])
    require(identity(data["rejected"]) == "e11db49ff9f7bba161a3f118ea2d64941722aaf93a6ac8dcc84216f1d044e36a",
            "missing or changed observation incidents")
    for incident in data["rejected"]:
        key = incident["key"]
        receipt = runs[key]
        flash = receipt.get("program", receipt.get("flash"))
        require(incident["elf"] == flash["elf"] and incident["reason"].strip()
                and incident["sample"] >= 0 and incident["attempt"] >= 0
                and c.replay.utc(flash["observed_utc"]) <= c.replay.utc(incident["utc"]),
                "unbound observation rejection")
        if "observation" in receipt:
            sample = [receipt["observation"], *receipt.get("repeat", [])][incident["sample"]]
            require(c.replay.utc(incident["utc"]) < c.replay.utc(sample["observed_utc"]),
                    "failure was not followed by a matching observation")
    return builds, changed


def collect(path):
    builds, changed = delta.load()
    runs, failures = {}, []
    for key in sorted(changed):
        folder = path / key
        runs[key] = c.read(folder / "receipt.json")
        for e in sorted(folder.glob("err*.json")):
            failures.append(c.read(e))
    data = dict(schema="ssrtos-alpha-targets-1", comparison=c.digest(delta.DATA),
                runs=runs, rejected=failures)
    check(data)
    return data


def negative(data, builds):
    """Each case must reject its own predecessor, not merely a random hash."""
    from copy import deepcopy
    import refresh
    old = refresh.reference()
    count = 0

    def rejects(fn, *args):
        nonlocal count
        try:
            fn(*args)
        except (ValueError, AssertionError):
            count += 1
            return
        raise AssertionError("invalid transfer accepted " + str(args[0])[:60])

    for key, record in data["runs"].items():
        def trial(sample):
            validate(key, builds["runs"][key], builds["extra"][key], sample, builds["sdk"], builds["tools"])

        changed = deepcopy(record)
        changed["program" if "program" in changed else "flash"]["elf"] = old["runs"][key]["elf"]
        rejects(trial, changed)
        if "source" in record:
            rejects(trial, dict(record, source=dict(record["source"], sdk=identity(old["sdk"]))))
            rejects(trial, dict(record, observation=dict(record["observation"], matched_elf=False)))
        if isinstance(record.get("repeat"), list):
            rejects(trial, dict(record, repeat=record["repeat"][:-1]))
        if key.endswith("cached_dma"):
            rejects(trial, dict(record, pair=dict(record["pair"], matched=False)))
    print("PASS", count, "invalid evidence transfers rejected")


def full_set():
    import revision
    old, prior = revision.full_set()
    require(identity(old) == delta.REFERENCE, "unconfirmed previous run set")
    builds, changed = check(c.read(c.RECORDS / "retest.json"))
    matches = {}
    for key, row in builds["runs"].items():
        if key in changed:
            matches[key] = ("PASS", "Alpha recheck")
        else:
            old_extra, extra = old["extra"][key], builds["extra"][key]
            require(prior[key][0] == "PASS" and
                    bd.verify_compatibility(row, extra["route"], old["runs"][key], old_extra["route"]) and
                    {**old_extra, "route": extra["route"]} == extra,
                    "incompatible old witness " + key)
            matches[key] = prior[key]
    return builds, matches


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--negative", action="store_true")
    opts = parser.parse_args()
    data = c.read(c.RECORDS / "retest.json")
    builds, changed = check(data)
    if opts.negative:
        negative(data, builds)
    print("PASS", len(changed), "renewed and", len(builds["runs"]) - len(changed), "exact matches")
