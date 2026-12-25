"""F407 ADC paired control. The comparison change is confined to a private test SDK."""
import argparse
from hashlib import sha256
from pathlib import Path
import re
import shutil
from copy import deepcopy
import tempfile
import subprocess
from collections import Counter

import alpha_support as c
from alpha_support import require, swd
import adc
import capture
import diagnostic as diag

MODEL = "STM32F407VET6"
BASE = c.RECORDS / "adc-witness.json"
SAVED = c.RECORDS / "adc-idle.json"
ENTRY = "arch/arm/entry.S"
TEST_ELF = "64d5217035309bab6ac46e71edc2c59229186e89ab870ab4a3817a00e9d9d947"
BINS = {
    "active": "165393ab290e1cb7a5938f837844d29c0653fe6685aca04c94967000a4ee1e8f",
    "wfi": "c1f460bb01390dfc81d682cef4150723f5b8d42cfcca6ea86ae89ab01c7d0fff",
}



def active_entry():
    src = (c.ROOT / ENTRY).read_bytes()
    old = b"ss_arch_idle:\n    wfi\n    b ss_arch_idle\n"
    require(src.count(old) == 1, "changed idle instruction")
    return src.replace(old, old.replace(b"wfi", b"nop"))


def sdk_map(*, archived=False):
    sdk = c.lineage.campaign() if archived else c.lineage.current()
    return {**sdk, ENTRY: sha256(active_entry()).hexdigest()}


def stage(root):
    root.mkdir(parents=True, exist_ok=False)
    sdk = root / "sdk"
    for name in c.lineage.current():
        dest = sdk / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if name == ENTRY:
            dest.write_bytes(active_entry())
        else:
            shutil.copyfile(c.ROOT / name, dest)
    for path in (c.ROOT / "tests/hardware").glob("*.py"):
        dest = sdk / "tests/hardware" / path.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)
    (root / "EXPERIMENTAL.txt").write_text(
        "Isolated F407 ADC measurement, idle sleep suppressed. Never distribute this SDK or image.\n",
        encoding="ascii")
    adc.make(root / "project")
    diag.command(root, "build")


def check_build(root, reference):
    fixture = c.describe(adc.make)
    old = c.read(BASE)
    c.check_receipt(old, fixture)
    ref_out, ref_image, ref_ranges = c.confirmed(reference, fixture, old["program"]["elf"])
    sdk, folder = root / "sdk", root / "project"
    out = folder / ".ss/build"
    c.lineage.baseline.file_map(sdk, sdk_map(), "idle comparison")
    require(c.files(sdk / "tests/hardware") == {f.name: c.digest(f) for f in
            (c.ROOT / "tests/hardware").glob("*.py")}, "different bench tools")
    require(c.files(folder) == fixture[0], "different witness application")
    diag.command(root, "verify")
    image, e = c.read(out / "image.json"), c.read(out / "evidence.json")
    before = c.read(ref_out / "evidence.json")
    require(not image["simulation"] and image["mode"] == "Protected" and image["outcome"] == "IMAGE_CONSISTENT"
            and e["inputs"] == dict(project=fixture[0], sdk=sdk_map())
            and e["toolchain"] == before["toolchain"] and e["images"] == before["images"]
            and image["applications"] == ref_image["applications"]
            and image["configuration_sha256"] == ref_image["configuration_sha256"],
            "unexpected change outside the idle fixture")
    for name in ("firmware.elf", "firmware.bin", "firmware.hex", "image.json", "commands.json", "report.json"):
        require(c.digest(out / name) == e["files"][name], "changed " + name)
    bins = []
    for controller, value in (("wfi", ref_out), ("active", out)):
        bins.append((value / "firmware.bin").read_bytes())
        entry = subprocess.check_output(["arm-none-eabi-nm", "-n", str(value / "firmware.elf")], text=True)
        loc, = re.findall(r"(?m)^([a-fA-F0-9]+) T ss_arch_idle$", entry)
        call, = re.findall(r"(?m)^([a-fA-F0-9]+) T ss_kernel_thread_exit$", entry)
        require(int(call, 16) == 0x80001d0, "changed Thumb entry")
        if controller == "wfi":
            address = int(loc, 16)
        else:
            require(address == int(loc, 16), "moved idle")
    ranges = swd.flash_ranges((out / "firmware.elf").read_bytes(), MODEL, 131072)
    delta = []
    for (a, first), (b, second) in zip(ref_ranges, ranges, strict=True):
        require(a == b and len(first) == len(second), "different segments")
        delta.extend([a+i, x, y] for i, (x, y) in enumerate(zip(first, second)) if x != y)
    require(delta == [[address, 0x30, 0]], "unexpected Flash difference " + str(delta[:4]))
    require(address == 0x08000616 and bins[0][0x616:0x618] == b"\x30\xbf"
            and bins[0][:0x616] + b"\0" + bins[0][0x617:] == bins[1]
            and all(len(b) == 124132 for b in bins), "unexpected binary difference")
    for blob, kind in zip(bins, ("wfi", "active")):
        require(sha256(blob).hexdigest() == BINS[kind], "changed " + kind + " binary")
    return out, image, ranges, address


def symbols(out, image, tmp):
    result = {}
    for name, key, size in (("words", "s_bench_report", 92), ("witness", "s_adc_witness", 132),
                            ("reference", "s_adc_reference", 92)):
        addr = swd.application_symbol(out, tmp, image, "supervisor", key, size)
        result[name] = (addr, size)
    require(result["words"][0] == 0x20018060 and result["reference"][0] == 0x20018000, "changed addresses")
    return result


def running(serial, ids):
    ctrl = f'[read_memory {ids["reference"][0]:#x} 32 23]'
    addr = ids["words"][0]
    commit = f'[read_memory {addr+28:#x} 32 1]'
    dh = '[read_memory 0xe000edf0 32 1]'
    command = f'echo "SS_PAIR {dh} {ctrl} {commit} [read_memory {addr:#x} 32 23] {commit} {ctrl} {dh}"'
    steps = ["init", *swd.identity(MODEL, core_only=True),
             'echo "SS_IDLE [read_memory 0xe0042004 32 1]"',
             "for {set j 0} {$j < 6} {incr j} {",
             "for {set i 0} {$i < 8} {incr i} {" + command + "}", "sleep 43", "}", "shutdown"]
    with tempfile.TemporaryDirectory() as tmp:
        output = c.connection(serial, MODEL, Path(tmp), steps)
    dbg, = re.findall(r"(?m)^SS_IDLE (\w+)\s*$", output)
    rows = [[int(n, 0) for n in line.split()] for line in
            re.findall(r"(?m)^SS_PAIR ([0-9a-fA-Fx ]+)\s*$", output)]
    require(len(rows) == 48 and all(len(s) == 73 for s in rows), "incomplete live reads")
    return dict(live=[r[1:-1] for r in rows], dhcsr=[[r[0], r[-1]] for r in rows],
                dbg=int(dbg, 0), utc=c.now())


def hold(serial, ids, code, installed):
    require(code["model"] == MODEL and code["verified"] and
            code["segments"] == [[hex(a), len(v)] for a, v in installed], "different board or locations")
    reads = [*swd.identity(MODEL), *c.dump_segments(installed, "seg")]
    for index in (0, 1):
        reads.extend(f"dump_image {k}{index}.bin {addr:#x} {size}" for k, (addr, size) in ids.items())
    reads.append('echo "SS_CHECK [read_memory 0xe000ed28 32 1] [read_memory 0xe000ed08 32 1] [read_memory 0xe000e014 32 1]"')
    commands = ["init", *swd.identity(MODEL, core_only=True), "halt 3000",
                "set failed [catch {\n" + "\n".join(reads) + "\n} details]", "resume",
                "if {$failed} {echo $details; shutdown error}", "shutdown"]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        output = c.connection(serial, MODEL, path, commands)
        c.verify_segments(path, installed, "seg")
        target, = re.findall(r"(?m)^SS_LIVE (\w+) (\w+) (\d+)\s*$", output)
        require(target == (code["cpuid"], code["idcode"], str(code["flash_kib_observed"])), "changed MCU")
        regs, = re.findall(r"(?m)^SS_CHECK ([0-9a-fA-Fx ]+)\s*$", output)
        cfsr, vtor, load = [int(v, 0) for v in regs.split()]
        record = dict(cfsr=cfsr, vtor=hex(vtor), systick_load=load, matching_halted_copies=2, observed_utc=c.now())
        for key, (_, size) in ids.items():
            a = (path / (key+"0.bin")).read_bytes()
            require(a == (path / (key+"1.bin")).read_bytes() and len(a) == size, "mismatched halted copies")
            record[key] = capture.words(a)
        return record


def stats(row):
    counts = adc.summarize({**row["accepted"], **row["group"], "model": MODEL})
    live = row["group"]["live"]
    faults = [v for r in live for g in (r[:23], r[-23:]) for i, v in enumerate(g) if v != adc.REF[i]]
    complete = [r[27] for r in live if adc.live_label(r, MODEL) == ("complete", True)]
    return dict(categories=counts, wrong=len(faults),
                errors=dict(sorted(Counter(hex(v) for v in faults).items())),
                complete=complete, first_sleep=sum(bool(a & 0x40000) for a, b in row["group"]["dhcsr"]),
                last_sleep=sum(bool(b & 0x40000) for a, b in row["group"]["dhcsr"]))


def bench(root, reference, before, serial, folder):
    """Explicit paired test with the matched HSI starter on entry and exit."""
    import night
    import time
    folder.mkdir(parents=True, exist_ok=False)
    initial = c.read(c.RECORDS / "installed.json")["boards"]["f407ve"]
    original = c.read(BASE)
    armed = False
    current = swd.confirm_core(serial, MODEL)
    require(all(v == initial["program"][k] == original["program"][k] for k, v in current.items()), "board")

    def ctx(path, sdk, elf):
        hw, config = c.config(path)
        built = path / ".ss/build"
        image = c.read(built / "image.json")
        require(hw["mcu"] == MODEL and hw["board"] == "SWD-HSI" and image["elf_sha256"] == elf
                and c.digest(built / "firmware.elf") == elf and not image["simulation"], "role mismatch")
        segments = swd.flash_ranges((built / "firmware.elf").read_bytes(), MODEL, 131072)
        require(segments and all(0x08000000 <= a < a+len(data) <= 0x08020000 for a, data in segments),
                "programming bounds")
        item = dict(project=path, sdk=sdk, probe=serial, board="f407ve", model=MODEL,
                    confirm=MODEL + "@SWD-HSI", ranges=segments, code=elf, config=image["configuration_sha256"])
        dry = night.command(item)
        require(dry["dry_run"] and dry["board"] == item["confirm"]
                and dry["command"] == swd.program_command(serial, MODEL), "unexpected program plan")
        return item

    def check_core(context):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            swd.invoke(swd.memory_command(serial, MODEL, c.dump_segments(context["ranges"], "base"),
                                         core_only=True), cwd=path, timeout=30)
            c.verify_segments(path, context["ranges"], "base")

    require(c.files(before) == initial["source"]["project"]
            and not c.config(before)[0].get("devices"), "different baseline")
    restore = ctx(before, c.ROOT, initial["program"]["elf"])
    out, image, _, addr = check_build(root, reference)
    active = ctx(root / "project", root / "sdk", image["elf_sha256"])
    normal = ctx(reference, c.ROOT, original["program"]["elf"])
    require(addr == 0x08000616 and active["code"] == TEST_ELF,
            "unreviewed diagnostic build")
    check_core(restore)
    print("PASS preflight, complete HSI match and one loaded byte at", hex(addr), flush=True)
    try:
        for name, item in (("active", active), ("wfi", normal)):
            out = item["project"] / ".ss/build"
            with tempfile.TemporaryDirectory() as tmp:
                ids = symbols(out, c.read(out / "image.json"), Path(tmp))
            armed = True
            flashed = night.program(item)
            print("PASS program and verify", name, flashed["elf"][:12], flush=True)
            row = dict(program=flashed, binding=diag.binding(out), rejected=[])
            c.write_new(folder / (name+"-program.json"), flashed)
            time.sleep(46)
            row["group"] = running(serial, ids)
            c.write_new(folder / (name+"-group.json"), row["group"])
            for i in range(6):
                obs = hold(serial, ids, flashed, item["ranges"])
                c.write_new(folder / (name + "-stop-" + str(i) + ".json"), obs)
                if obs["words"][7] == 0:
                    row["rejected"].append(obs)
                    continue
                row["accepted"] = obs
                break
            row["summary"] = stats(row)
            c.write_new(folder / (name+".json"), row)
            info = row["summary"]
            print(name, info["categories"], "wrong", info["wrong"], "errors", info["errors"],
                  "internal", row["accepted"]["witness"][1], flush=True)
    finally:
        if armed:
            restored = night.program(restore)
            c.write_new(folder / "restore-program.json", restored)
            check_core(restore)
            ids = {"words": (swd.address_of(before / ".ss/build/firmware.elf", "s_bench_report",
                                             32, 0x20000000, 0x20020000), 32)}
            time.sleep(.7)
            snapshots = [hold(serial, ids, restored, restore["ranges"]) for _ in range(2)]
            c.write_new(folder / "restore.json", dict(program=restored, snapshots=snapshots))
            require(all(x["cfsr"] == 0 and x["words"][2] == 0 and x["words"][3] == x["words"][7]
                        for x in snapshots) and snapshots[0]["words"][3] < snapshots[1]["words"][3],
                    "check restored HSI progress")
            print("PASS HSI restored and verified", [x["words"][3] for x in snapshots], flush=True)


def check_capture(data, original, starter, diagnostic_inputs):
    """Replay the recorded contrast only. Do not infer safety from the observed rates."""
    baseline = original["program"]
    source = original["source"]
    require(set(data) == {"active", "wfi", "restore", "starter", "bins", "delta", "C09"}
            and data["C09"] == "UNKNOWN" and data["bins"] == BINS
            and data["delta"] == [[0x8000616, 0x30, 0]], "recorded scope")
    first = data["starter"]
    expected = ([0x20020000, 0x80002b5] + [0x80003bd] * 5 + [0] * 4
                + [0x8000339, 0x80003bd, 0, 0x8000375, 0x8000365] + [0x80003d9] * 7)
    reads = first["observations"]
    require(first["elf"] == starter["elf"] and first["dbg"] == 7 and len(reads) == 48
            and all(len(row) == 54 and row[:23] == expected == row[-23:] and row[23:26] == [1397965617, 1, 0]
                    and row[29] == 255 and 0x80001d1 not in row[23:31] for row in reads)
            and sum(row[26] == row[30] for row in reads) == 40, "separate Standard control")
    previous = c.replay.utc(first["utc"])
    require(c.replay.utc(original["observation"]["observed_utc"]) < previous
            and c.replay.utc(starter["observed_utc"]) < previous, "order")
    for name, tag, count in (("active", TEST_ELF, 0), ("wfi", baseline["elf"], 1278)):
        row = data[name]
        program, meta = row["program"], row["binding"]
        sample, observation = row["group"], row["accepted"]
        require(program == {**baseline, "elf": tag, "observed_utc": program["observed_utc"]}
                and not row["rejected"] and sample["dbg"] == 7 and observation["systick_load"] == 31999
                and observation["vtor"] == "0x8000000", name + " target")
        require(previous < c.replay.utc(program["observed_utc"]) < c.replay.utc(sample["utc"])
                <= c.replay.utc(observation["observed_utc"]), "capture order")
        previous = c.replay.utc(observation["observed_utc"])
        inputs = diagnostic_inputs if name == "active" else source["inputs"]
        require(meta["inputs"] == inputs and meta["toolchain"] == source["toolchain"]
                and meta["elf"] == tag and meta["lean"] == program["lean_theorems"] == 141
                and meta["verified"] == "PASS" and meta["segments"] == program["segments"]
                and meta["config"] == program["config"] and meta["charge"] == 32000
                and (meta["flash"], meta["ram"], meta["segment_padding"]) == (102246, 50808, 28)
                and all(c.replay.digest(meta[k]) for k in ("kernel", "image", "commands"))
                and (meta["kernel"] == source["kernel"]) == (name == "wfi")
                and (meta["commands"] == source["commands"]) == (name == "wfi"), "image binding")
        flags = sample["dhcsr"]
        require(len(flags) == 48 and all(len(pair) == 2 and all(n in (0x1010001, 0x1050001)
                for n in pair) for pair in flags), "DHCSR capture")
        healthy = {"complete_control_ok": 40, "split_control_ok": 2, "open_control_ok": 6}
        rejected = {"complete_control_bad": 5, "split_control_bad": 1, "open_control_bad": 8,
                    "invalid_control_bad": 34}
        summary = stats(row)
        require(row["summary"] == summary and observation["witness"][1] == 598 and summary["wrong"] == count
                and summary["errors"] == ({"0x80001d1": count} if count else {})
                and summary["categories"] == (rejected if count else healthy)
                and (summary["first_sleep"], summary["last_sleep"]) == ((31, 27) if count else (0, 0))
                and sum(a == b == 0x1010001 for a, b in flags) == (7 if count else 48)
                and len(summary["complete"]) == (0 if count else 40), "paired controls")
    final = data["restore"]
    after = final["program"]
    require(after == {**starter, "observed_utc": after["observed_utc"]} and len(final["snapshots"]) == 2
            and previous < c.replay.utc(after["observed_utc"]), "matching HSI restore")
    previous = c.replay.utc(after["observed_utc"])
    for snapshot, tick in zip(final["snapshots"], (655, 704), strict=True):
        words = snapshot["words"]
        require(snapshot["vtor"] == "0x8000000" and snapshot["systick_load"] == 15999
                and snapshot["matching_halted_copies"] == 2 and snapshot["cfsr"] == 0 and len(words) == 8
                and words[:4] == [1397965617, 1, 0, tick] and words[6:] == [255, tick]
                and previous <= c.replay.utc(snapshot["observed_utc"]), "restore progress")
        previous = c.replay.utc(snapshot["observed_utc"])


def replay():
    data = c.read(SAVED)
    original = c.read(BASE)
    starter = c.read(c.RECORDS / "installed.json")["boards"]["f407ve"]["program"]
    c.check_receipt(original, c.describe(adc.make))
    diagnostic_inputs = c.identity(dict(project=original["source"]["project"], sdk=sdk_map(archived=True)))
    check_capture(data, original, starter, diagnostic_inputs)
    cases = [("C09",), ("delta", 0, 0), ("starter", "observations", 0, 0),
             ("restore", "program", "elf"), ("restore", "snapshots", 1, "words", 3)]
    for name in ("active", "wfi"):
        cases.extend([(name, "binding", "inputs"), (name, "program", "verified"),
                      (name, "summary", "wrong"), (name, "group", "dbg"),
                      (name, "accepted", "witness", 4), (name, "accepted", "reference", 10)])
        cases += [(name, "group", "live", j, 0) for j in range(48)]
        cases += [(name, "group", "dhcsr", j, 1) for j in range(48)]
    for case in cases:
        other = deepcopy(data)
        target = other
        for field in case[:-1]:
            target = target[field]
        value = target[case[-1]]
        target[case[-1]] = "PASS" if isinstance(value, str) else value ^ 1
        try:
            check_capture(other, original, starter, diagnostic_inputs)
        except ValueError:
            continue
        raise ValueError("accepted change " + str(case))
    print("PASS F407 idle contrast, bad reference words active 0 / WFI 1278 of 2208, HSI restored,",
          len(cases), "rejections. C09 UNKNOWN")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=Path, help="create an isolated diagnostic build, no probe")
    parser.add_argument("--compare", type=Path, nargs=2, metavar=("ISOLATED", "REFERENCE"))
    args = parser.parse_args()
    if args.stage:
        stage(args.stage.resolve())
    if args.compare:
        check_build(*(p.resolve() for p in args.compare))
    replay()
