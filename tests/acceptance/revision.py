"""Selective evidence reuse for the device recovery change. No probes or firmware writes.

The baseline, failures and measurements stay immutable. Reconstruct the exact
current records from build receipts, including raw and root-normalized commands.
Changed images require a separate successful hardware record.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path

import baseline
import board_delta as bd
import physical
from baseline import identity, replay, require, ROOT

PUBLIC = bd.PUBLIC
SDK = PUBLIC / "device-revision.json"
REBUILT = PUBLIC / "device-builds.json"
RETEST = PUBLIC / "device-reruns.json"
CLOSE = PUBLIC / "device-observations.json"
PIN = "1a7123b11afaf1be88ad17d504795380aa5815e4"
OLD = "5d96bca87aba2a1a7795e140e1230b4b6b5877eb9a8c9289a86cc9575efeb5ed"
CURRENT = "b99ac7beaf93b4d6ea45c0d8579900b45b9e764c6bb4f886cd05dddb8c25dc1b"
CHANGED = {f"{b}-{profile}" for b in bd.B
           for profile in ("timer", "timer-pll", "adc_trace", "adc_window")}
POSITION = {"f407ve-io_trace", "f407ve-stepped"}
CACHE = "h743zi-cached_dma"
INSN = "h743zi-benchmark-icache"


import sys
sys.path.append(str(ROOT / "tests/alpha"))
import lineage


def current_sdk():
    return lineage.current()


def device_sdk():
    ref, change = replay.read(bd.BUILDS), replay.read(SDK)
    require(identity(ref) == OLD and change["reference"] == OLD and change["revision"] == PIN,
            "different reference or runtime revision")
    before = ref["sdk"]
    patch = change["changes"]
    require(set(patch) <= before.keys() and all(before[k] != v for k, v in patch.items()),
            "unexpected SDK membership or unchanged patch input")
    sdk = {**before, **patch}
    require(identity(sdk) == CURRENT == change["sdk"], "unrecognized SDK revision")
    # This record describes an earlier, pinned SDK. Validate its chain to
    # today's exact files separately. Never use its digest to authorize a flash.
    require(sdk == lineage.historical(), "historical SDK mismatch")
    current_sdk()
    return sdk


def archived():
    """Include the two separately verified H743 cache projects."""
    ref = replay.read(bd.BUILDS)
    case = replay.read(PUBLIC / "h743-dma.json")
    require(identity(case) == "2b2280a0b110bebbe24a9959e8939f948ac7d11ffc74ec4ea049d8d1146ed79a",
            "unreviewed DMA configuration")
    ref["runs"][CACHE], ref["extra"][CACHE] = case["row"], case["extra"]
    pair = replay.read(PUBLIC / "icache.json")
    require(identity(pair) == "f56edf81e75c4457fda5955df7976b31b756feece4af099e485abd61666d81a4",
            "unreviewed instruction cache project")
    case = pair["on"]
    src, p = case["source"], case["program"]
    row = dict(elf=p["elf"], mode=p["mode"], config=p["config"], project=src["project"],
               image=case["image"], source={k: src[k] for k in bd.SRC_FIELDS})
    extra = dict(rates=case["rates"], name=ref["extra"]["h743zi-benchmark"]["name"],
                 bin=case["bin"], hex=case["hex"], theorems=p["lean_theorems"],
                 route=dict(raw=src["commands"], row=identity(row), **src["normalized"]))
    ref["runs"][INSN], ref["extra"][INSN] = row, extra
    return ref


def check_flags(project, previous):
    """The updated internal timer must be the only extra compiler switch."""
    commands = replay.read(project / ".ss/build/commands.json")
    added = []
    for row in commands:
        if "ss_own_tim" not in row:
            continue
        slot = row.index("ss_own_tim")
        require(slot > 0 and row[slot - 1] == "--cfg" and row[0] == "rustc"
                and row[3] == "--crate-name" and "ss_timer_control" in row,
                "unexpected timer selection")
        added.append(row[4])
        del row[slot-1:slot+1]
    require(added in (["runtime"], ["image_1", "runtime"]), "missing timer selection")
    raw = (json.dumps(commands, ensure_ascii=False, indent=2) + "\n").encode()
    prior = bd.relocate.canonical(raw, str(project.resolve()), str(ROOT))
    require(prior == {k: previous[k] for k in bd.ROUTE}, "additional argument change")
    return dict(added=added, previous=prior["canonical"])


def collect(folder):
    """Read existing fresh builds. Never write over a prior acceptance record."""
    ref = archived()
    sdk = device_sdk()
    receipts = {}
    for key, old in ref["runs"].items():
        project = folder / key
        row, extra, tools, built = bd.inspect(project)
        require(built == sdk and tools == ref["tools"][old["source"]["toolchain"]], "toolchain or SDK " + key)
        rec = dict(commands=row["source"]["commands"], rebuilt=identity([row, extra]))
        if key in CHANGED:
            flags = check_flags(project, ref["extra"][key]["route"])
            rec.update(row=row, extra=extra, flags=flags)
        elif key in POSITION:
            diff = position_change(key, project, ref)
            rec.update(row=row, extra=extra, position=diff)
        receipts[key] = rec
        # Exact equality with the reconstructed compact entry is required.
        require(reconstruct(ref, key, rec, sdk) == (row, extra), "unaccounted differences " + key)
    return dict(schema="ssrtos-rebuild-1", revision=PIN, sdk=CURRENT, reference=OLD, cases=receipts)


def position_change(key, project, ref):
    """Compare every BIN byte with the preserved previous project."""
    import struct
    old_project = bd.directory(ROOT / "target/reconcile", key, "guard-io" if key.endswith("io_trace") else "")
    before, after = (p / ".ss/build/firmware.bin" for p in (old_project, project))
    require(bd.digest(before) == ref["extra"][key]["bin"], "wrong former image")
    a, b = before.read_bytes(), after.read_bytes()
    require(len(a) == len(b), "different image lengths")
    offset, = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
    ptr, count, line, col = struct.unpack_from("<IIII", a, offset - 8)
    addr = ptr - 0x08000000
    source = a[addr:addr+count].decode("ascii").replace("\\", "/")
    require(0 <= addr < offset and source == "/sdk/arch/arm/driver.rs" and line == 253 and col == 80
            and struct.unpack_from("<I", b, offset)[0] == 249, "unrecognized location change")
    return dict(source=source, offset=offset, before=line, after=249, column=col)


def require_delta(key, old, previous, record):
    row, extra = record["row"], record["extra"]
    detail = "position" if key in POSITION else "flags"
    require(record.keys() == {"row", "extra", "commands", "rebuilt", detail},
            "missing or extra fields " + key)
    require(row["elf"] != old["elf"] and row["source"]["kernel"] != old["source"]["kernel"]
            and extra["hex"] != previous["hex"] and extra["bin"] != previous["bin"]
            and row["source"]["toolchain"] == old["source"]["toolchain"]
            and all(row[name] == old[name] for name in ("project", "config", "mode"))
            and all(extra[f] == previous[f] for f in ("rates", "theorems", "name"))
            and row["image"] == {**old["image"], "flash": row["image"]["flash"]},
            "unexplained source or resource change " + key)
    prior, current = previous["route"], extra["route"]
    if key in POSITION:
        where = record["position"]
        require(where == dict(source="/sdk/arch/arm/driver.rs", offset=97108 if key.endswith("io_trace") else 95412,
                              before=253, after=249, column=80)
                and 8 <= where["offset"] < old["image"]["flash"] and row["image"] == old["image"]
                and all(prior[n] == current[n] for n in bd.ROUTE),
                "unexpected change to bus workload " + key)
    else:
        expected = ["image_1", "runtime"] if "-timer" in key else ["runtime"]
        require(record["flags"] == dict(added=expected, previous=prior["canonical"])
                and current["canonical"] != prior["canonical"]
                and current["rows"] == prior["rows"] and current["substitutions"] == prior["substitutions"],
                "wrong timer change " + key)


def reconstruct(ref, key, record, sdk):
    old, previous = ref["runs"][key], ref["extra"][key]
    inputs = identity(dict(project=old["project"], sdk=sdk))
    if key in CHANGED | POSITION:
        require_delta(key, old, previous, record)
        row, extra = record["row"], record["extra"]
    else:
        # A compact unchanged record cannot supply new binaries, arguments,
        # clocks or sizes. Only the SDK input set and the raw path spelling vary.
        require(record.keys() == {"commands", "rebuilt"}, "unexpected replacement " + key)
        source = dict(old["source"], inputs=inputs, commands=record["commands"])
        row = dict(old, source=source)
        route = dict(previous["route"], raw=source["commands"], row=identity(row))
        extra = dict(previous, route=route)
    bd.verify_extra(row, extra)
    require(inputs == row["source"]["inputs"] and row["source"]["commands"] == record["commands"]
            and identity([row, extra]) == record["rebuilt"], "different rebuilt inputs or output " + key)
    return row, extra


def validate_rebuild(data, ref, sdk):
    require(data["schema"] == "ssrtos-rebuild-1" and data["revision"] == PIN and data["sdk"] == CURRENT
            and data["reference"] == OLD and data["cases"].keys() == ref["runs"].keys(), "incomplete rebuild")
    rows, extra = {}, {}
    for key, record in data["cases"].items():
        rows[key], extra[key] = reconstruct(ref, key, record, sdk)
    return dict(ref, runs=rows, extra=extra, sdk=sdk, revision=PIN)


def verify_live(key, data, sample):
    row, extra = data["runs"][key], data["extra"][key]
    bd.same_receipt(key, row, extra, sample)
    source = sample["source"]
    require(source["sdk"] == CURRENT and all(row["source"][k] == source[k] for k in bd.SRC_FIELDS),
            "observation must be on this build " + key)
    b, case = key.split("-", 1)
    if case == "timer-pll":
        physical.clock(b, "timer", "pll", sample)
    else:
        if case != "timer":
            physical.rerun(b, case, sample)
        bd.live_check(key, sample)


def active():
    return validate_rebuild(replay.read(REBUILT), archived(), device_sdk())


def full_set():
    """Include the separately witnessed cache and controller configurations."""
    import controller_case
    import dma_cache
    import cache_pair
    rebuilt = active()
    checked, live, blocks = combine(rebuilt, replay.read(RETEST))
    matches = bd.check(checked, live, blocks=blocks)
    cache_pair.check(replay.read(PUBLIC / "icache.json"), True)
    dma_cache.check(replay.read(PUBLIC / "h743-dma.json"))
    matches[CACHE], matches[INSN] = ("PASS", "h743-dma"), ("PASS", "icache")
    fresh = replay.read(controller_case.AFTER)
    controller_case.check(fresh, rebuilt["sdk"])
    for name, record in fresh["runs"].items():
        key = name + "-controller"
        rebuilt["runs"][key], rebuilt["extra"][key] = record["row"], record["extra"]
        matches[key] = ("PASS", controller_case.AFTER.stem)
    require(matches.keys() == rebuilt["runs"].keys(), "incomplete configuration set")
    return rebuilt, matches


def check_close(data, samples, record):
    """Retain chronology of the two discarded SWD attempts and the final core images."""
    require(record["schema"] == "ssrtos-observations-1" and record["revision"] == PIN
            and record["restored"].keys() == {b + "-core-hsi" for b in bd.B}, "incomplete restore")
    for key, sample in record["restored"].items():
        b = key.split("-", 1)[0]
        bd.same_receipt(key, data["runs"][key], data["extra"][key], sample)
        physical.clock(b, "core", "hsi", sample)
        require(sample["source"]["sdk"] == CURRENT and
                all(sample["source"][k] == data["runs"][key]["source"][k] for k in bd.SRC_FIELDS)
                and all(replay.utc(s["observation"]["observed_utc"]) < replay.utc(sample["program"]["observed_utc"])
                        for k, s in samples.items() if k.startswith(b + "-")), "wrong final build " + key)
    adc = samples["f407ve-adc_window"]
    incident = record["f407ve"]
    require(incident["elf"] == adc["program"]["elf"] and incident["status"] == "OPEN"
            and incident["sample"] == "UNKNOWN" and incident["operation"] == "FAIL"
            and incident["code"] == "SS721" and incident["paused"] == [[0, 549, 0, 0, 0]] * 2
            and adc["observation"]["snapshots"][-1]["rounds"] < 549 < adc["repeat"][0]["snapshots"][0]["rounds"]
            and incident["online"]["repeated_word"] == "0x80001d1" and incident["online"]["copies"] == 20
            and incident["online"]["words"] == 23 and incident["online"]["round_word"] == "0x2210",
            "lost rejected ADC sample")


def board_inputs():
    return combine(active(), replay.read(RETEST))


def combine(builds, new):
    data = {**builds, "runs": builds["runs"].copy(), "extra": builds["extra"].copy()}
    for extra in (CACHE, INSN):
        data["runs"].pop(extra)
        data["extra"].pop(extra)
    # Keep the former receipts, including PLL and rejected attempts, unchanged.
    blocks, live = bd.label_rows(), replay.read(bd.CURRENT)
    require(new.keys() == CHANGED | POSITION, "incomplete board retest")
    check_close(data, new, replay.read(CLOSE))
    for key, sample in new.items():
        verify_live(key, data, sample)
        prior = live.pop(key) if key in live else blocks[key][1]
        require(replay.utc(sample["program"]["observed_utc"]) >
                replay.utc(prior["observation"]["observed_utc"]),
                "older observation substituted " + key)
        blocks[key] = (RETEST.stem, sample)
    return data, live, blocks


def local_cases(folder, observations):
    """Read only designated cases. A failed or incomplete observation cannot replace a receipt."""
    result = {}
    for key in sorted(CHANGED | POSITION):
        project, logs = folder / key, observations / ("s7-private-" + key)
        sample = physical.collect(project, logs)
        repeats = sorted(logs.glob("extra-*.json"))
        require([p.name for p in repeats] == (["extra-1.json", "extra-2.json"]
                if key == "f407ve-adc_window" else []), "unexpected observations " + key)
        if repeats:
            sample["repeat"] = [replay.read(path) for path in repeats]
        result[key] = sample
    return result


def negative(data, ref, sdk, samples):
    """Even self-consistent receipts cannot change the selected route or borrow a former observation."""
    rejected = 0

    def refuses(label, callback, *args):
        nonlocal rejected
        try:
            callback(*args)
        except (ValueError, KeyError):
            rejected += 1
        else:
            raise ValueError("unexpectedly accepted " + label)

    for field in ("sdk", "reference", "revision"):
        refuses(field, validate_rebuild, dict(data, **{field: "0" * len(data[field])}), ref, sdk)
    missing = data["cases"].copy()
    missing.pop(CACHE)
    refuses("missing D-cache build", validate_rebuild, dict(data, cases=missing), ref, sdk)
    for field in ("commands", "rebuilt", "extra"):
        bad = dict(data["cases"][INSN], **{field: "0" * 64})
        refuses("compact " + field, reconstruct, ref, INSN, bad, sdk)
    for key, field, value in [
        ("f407ve-io_trace", "position", {"offset": 2}),
        ("h743zi-adc_trace", "flags", {"added": ["image_1", "runtime"]}),
        ("f407ve-timer-pll", "flags", {"previous": "0" * 64}),
        ("g474rc-timer", "row", {"mode": "Protected"}),
        ("g474rc-adc_window", "row", {"elf": ref["runs"]["g474rc-adc_window"]["elf"]}),
        ("f407ve-timer", "extra", {"rates": ref["extra"]["f407ve-timer-pll"]["rates"]}),
    ]:
        rec = deepcopy(data["cases"][key])
        rec[field].update(value)
        rec["extra"]["route"]["row"] = identity(rec["row"])
        rec["rebuilt"] = identity([rec["row"], rec["extra"]])
        refuses(key + " " + field, reconstruct, ref, key, rec, sdk)
    built = validate_rebuild(data, ref, sdk)
    key = "f407ve-adc_window"
    short = dict(samples[key], repeat=samples[key]["repeat"][:1])
    refuses("incomplete repeat", verify_live, key, built, short)
    for key in sorted(samples):
        sample = samples[key]
        for part, field, value in [("observation", "matched_elf", False),
                                   ("program", "elf", ref["runs"][key]["elf"]),
                                   ("source", "sdk", identity(ref["sdk"]))]:
            altered = {**sample, part: {**sample[part], field: value}}
            refuses(key + " " + field, verify_live, key, built, altered)
    print("PASS", rejected, "rejection controls")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--collect", type=Path, help="directory with verified KEY subfolders")
    parser.add_argument("--live", type=Path, help="saved receipts only, no hardware access")
    parser.add_argument("--check", action="store_true", help="compare local receipts if --collect is set")
    parser.add_argument("--negative", action="store_true")
    args = parser.parse_args()
    if bool(args.collect) != bool(args.live):
        parser.error("use --collect and --live together")
    ref, sdk = archived(), device_sdk()
    if args.collect:
        folder = args.collect.resolve(strict=True)
        data, samples = collect(folder), local_cases(folder, args.live.resolve(strict=True))
        if args.check:
            require(data == replay.read(REBUILT) and samples == replay.read(RETEST),
                    "rebuilt or local observations differ")
    else:
        data, samples = replay.read(REBUILT), replay.read(RETEST)
    rebuilt = validate_rebuild(data, ref, sdk)
    projects, live, blocks = combine(rebuilt, samples)
    verdicts = bd.check(projects, live, blocks=blocks)
    require(all(verdicts[key] == ("PASS", RETEST.stem) for key in samples), "missing actual rerun")
    if args.negative:
        negative(data, ref, sdk, samples)
    if args.collect and not args.check:
        require(not REBUILT.exists() and not RETEST.exists(), "will not overwrite a previous result")
        for dest, obj in ((REBUILT, data), (RETEST, samples)):
            with dest.open("x", encoding="utf8", newline="\n") as stream:
                json.dump(obj, stream, sort_keys=True, separators=(",", ":"))
                stream.write("\n")
    print("PASS device archive", len(rebuilt["runs"]), "rebuilt,", len(rebuilt["runs"]) - len(samples),
          "unchanged artifacts,", len(samples), "new verified device observations")


if __name__ == "__main__":
    main()
