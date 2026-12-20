"""Offline validation of public checkpoint records. Never opens a probe."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import tempfile
import tomllib

BASE = Path(__file__).resolve().parent
CHECKPOINTS = BASE / "checkpoints"
sys.path.insert(0, str(BASE.parent / "hardware"))
import accept
import adc_window
import guard
import prepare
import rollover
import service_load
import schedule_trace
import swd

KNOWN_FAILURES = {
    ("D9b", "f407ve-service_load"): "service load: missing or ambiguous control releases",
    ("D9a", "f407ve-service_load"): "service load: missing or ambiguous control releases",
    ("C0", "g474rc-stepped"): 0x8000000e, ("C0", "h743zi-stepped"): 0x8000000e,
    ("D2a", "h743zi-dma_recovery"): 0x80000002, ("D2b", "h743zi-dma_recovery"): 0x82010014,
    ("B5", "f407ve-lock_recovery"): 0x80000011, ("B5diag", "f407ve-lock_recovery"): 0x8003d104,
}
STAGES = {"R1-B2": "c14c661", "R1-B3": "bb0ae08", "R1-C0": "b7baf38"}
IDENTITY = ("board", "model", "cpuid", "idcode", "flash_kib_observed", "elf")
SUPPLEMENT = {"H7_TX", "meter", "meter-B5", "dma", "calendar", "calendar-B7", "meter-B7", "static"}


def require(valid, why):
    if not valid:
        raise ValueError(why)


def unique(pairs):
    result = {}
    for k, v in pairs:
        require(k not in result, "repeated JSON key " + k)
        result[k] = v
    return result


def read(path):
    def invalid(value):
        raise ValueError("nonfinite value " + value)
    return json.loads(path.read_bytes(), object_pairs_hook=unique, parse_constant=invalid)


def digest(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) and value != "0" * 64


def utc(value):
    t = datetime.fromisoformat(value)
    require(t.tzinfo == timezone.utc, "expected UTC")
    return t


@lru_cache(maxsize=128)
def plan(board, case):
    with tempfile.TemporaryDirectory(prefix="ss-replay-") as temp:
        work = prepare.prepare(board, case, Path(temp).resolve())
        return tuple(tomllib.loads((work / f"{name}.toml").read_text(encoding="utf8"))
                     for name in ("hardware", "system"))


def check_program(board, case, p):
    hw, system = plan(board, case)
    name = prepare.BOARDS[board][0]
    chip = swd.DEVICES[name]
    require(name == p["model"] == hw["mcu"] and p["board"] == name + "@SWD-HSI", "wrong target")
    require(re.fullmatch("[a-f0-9]{8}", p["cpuid"]) and int(p["cpuid"], 16) >> 4 & 4095 == chip.part
            and re.fullmatch("[a-f0-9]{8}", p["idcode"]) and int(p["idcode"], 16) & 4095 == chip.device,
            "wrong core or device")
    # Cap the image at the nominal capacity even when the density register reports more.
    physical = {chip.kib, 512} if board == "g474rc" else {chip.kib}
    require(p["flash_kib_observed"] in physical and p["verified"] is True and p["rdp"] == "aa"
            and p["write_protection"] is False and "probe" not in p, "device or preflight mismatch")
    require(digest(p["elf"]) and digest(p["config"]) and p["artifact"] == "PASS", "missing build identity")
    require(system["name"] == "bench_" + case and system["mode"] == p["mode"]
            and p["status"] == p["mode"].upper(), "wrong mode")
    if p["mode"] == "Protected":
        require(case in prepare.GUARD and type(p["lean_theorems"]) is int and p["lean_theorems"] > 0,
                "missing Protected checks")
    require(p["segments"] and p["segments"][0][0] == "0x8000000", "missing vectors")
    last = 0x08000000
    limit = last + min(hw["flash_bytes"], chip.kib * 1024)
    for base, size in p["segments"]:
        addr = int(base, 16)
        require(hex(addr) == base and type(size) is int and last <= addr < addr + size <= limit,
                "LOAD overlap or range")
        last = addr + size
    utc(p["observed_utc"])
    return hw, system


def check_failure(label, key, p, record):
    o = record["observation"]
    code = KNOWN_FAILURES[label, key]
    require(o["result"] == "FAIL", "historical failure cannot be upgraded")
    if label in ("D9a", "D9b"):
        raw = bytes.fromhex(o["raw_hex"])
        u = bytes.fromhex(o["updater_hex"])
        c = bytes.fromhex(o["control_hex"])
        require(o["elf"] == p["elf"] and o["matched_elf"] and sha256(raw).hexdigest() == o["raw_sha256"]
                and service_load.validate_reports(u, c) == o["summary"] and
                utc(o["observed_utc"]) >= utc(p["observed_utc"]), "inconsistent controller witness")
        trace = schedule_trace.decode(raw, 16_000_000, 1000, 2)
        require(trace["complete"] and trace["counter_status"] == 1, "missing original workload trace")
        end = o["summary"]["check_ticks"] + 1
        rows = [schedule_trace.ROW.unpack(bytes.fromhex(x)) for x in trace["rows_hex"]]
        rejected = [[v[0], v[1]] for v in rows if v[0] % 4 == 0 and (v[0] <= end) != (v[1] == 0)]
        require(rejected == o["unexpected"] == [[516, 0]], "lost ambiguous release")
        try:
            service_load.analyze(raw, u, c, 16_000_000)
        except ValueError as exc:
            require(str(exc) == o["reason"] == code, "failure reason changed")
            return
        raise ValueError("unexpected accept of ambiguous release")
    if label == "C0":
        regs = o["post_error_registers"]
        require(int(o["error"], 16) == code and int(regs["CFSR"], 16) == 0 and
                int(regs["CR1"], 16) == 9, "wrong UART diagnostic")
        return
    require(p["elf"] == o["elf"] and p["model"] == o["model"] and o["info"]["matched_elf"] is True
            and len(o["reads"]) == 2 and min(o["reads"]) >= 2 and o["words"][2] == code, "wrong failure")
    if key.endswith("lock_recovery"):
        require(o["words"][3] == 3 and o["words"][21] == 2 and o["info"]["halted_for_snapshots"],
                "missing lock recovery generation")
        if label == "B5":
            w = record["worker"]
            require(w["elf"] == p["elf"] and w["info"]["matched_elf"] and w["words"] == [42, 0, 4, 4, 0, 7, 1],
                    "missing worker diagnostic")


def check_image(p, record, hw, system):
    image, source = record["image"], record["source"]
    require(set(source) == {"commands", "inputs", "kernel", "toolchain"} and all(map(digest, source.values())),
            "missing source identity")
    # PT_LOAD may contain alignment padding between allocated sections.
    require(0 < image["flash"] <= sum(n for _, n in p["segments"]) and
            0 < image["ram"] <= hw["ram_bytes"], "size mismatch")
    if p["mode"] == "Protected":
        timer = image["timer"]
        expected = hw["cpu_hz"] // system["kernel"]["tick_hz"]
        require(timer["source"] == "TIM5_CH1" and timer["irq"] == 50 and timer["forced_compare_vector"] is True
                and timer["unit_counts"] == expected
                and timer["proven_stop_bound"] is None, "wrong hardware budget contract")
    else:
        timed = system["kernel"].get("frame_ticks", 0) or any(
            a.get("budget_ticks", 0) or any(t.get(k, 0) for t in a["threads"]
                                           for k in ("period_ticks", "deadline_ticks", "budget_ticks"))
            for a in system["apps"])
        expected = dict(source="SysTick", billing="tick sampling", hardware_status="N/A",
                        forced_compare_vector=False, proven_stop_bound=None) if timed else None
        require(image["timer"] == expected, "incorrect Standard timing declaration")


def check_standard(board, case, o, image):
    if case == "observer":
        snap = o["inspection"]
        require(sha256(bytes.fromhex(o["raw_hex"])).hexdigest() == snap["sha256"], "SSD1 content changed")
    if "snapshots" in o and "delta" in o:
        before, after = o["snapshots"]
        for key, delta in o["delta"].items():
            require(0 < delta < 0x80000000 and (after[key] - before[key]) % 2**32 == delta,
                    "inconsistent progress " + key)
    if case == "dma":
        cached = board == "h743zi"
        require(o["pads"] is False and o["timeout_then_completion"] and o["copied_bytes"] == 64
                and o["checked_cache_lines"] == (2 if cached else 0)
                and bool(o["ccr"] and int(o["ccr"], 16) & (1 << 16)) == cached
                and image["cache"]["data_requested"] == cached, "wrong DMA/cache evidence")
    elif case == "realtime":
        require((o["period_ticks"], o["tick_hz"], o["jobs_per_frame"]) == (40, 500, 2)
                and o["sampled_deadline_misses"] == o["sampled_exhaustions"] == 0
                and o["physical_wcet_proven"] is False, "bad workload timing")
        for snap in o["snapshots"]:
            require(snap["sequence"] == snap["rounds"] > 0 and
                    (snap["ticks"] - 40 * (snap["rounds"] - 1)) % 2**32 < 32, "bad release")
    elif case in ("adc", "timer"):
        adc, _, endpoint, timer, _ = prepare.ANALOG[board]
        require(o["timer"] == timer and len(o["batches"]) == 2, "wrong timer")
        for snap, batch in zip(o["snapshots"], o["batches"], strict=True):
            count = snap["rounds"]
            require(count == batch["rounds"] > 0, "torn status update")
            if case == "adc":
                samples = batch["samples"]
                require(o["adc"] == adc and o["source"] == "VREFINT" and o["endpoint"] == endpoint
                        and o["denied_neighbor"] and not o["pins"] and not o["calibrated_voltage"]
                        and len(samples) == 32 and sum(samples) / 32 == batch["mean"]
                        and 900 <= batch["minimum"] == min(samples) <= max(samples) == batch["maximum"] <= 3200
                        and 0 < batch["elapsed_us"] < 60000 and snap["conversions"] == count * 32,
                        "internal ADC batch mismatch")
            else:
                period = 1000 + 250 * (count % 4)
                require(o["channel"] == 1 and not o["routed_pads"] and o["internal_compare"]
                        and not o["external_waveform_measured"] and o["peer_checks_per_publication"] == 6
                        and snap["peer_sequence"] > 0 and batch["period_us"] == period
                        and batch["pulse_us"] == period * (1 + count % 7) // 8 and 0 <= batch["stopped"] < period
                        and batch["compared"] == batch["updated"] == 1, "internal timer mismatch")
    elif case == "frames":
        require(o["languages"] == ["C", "Rust"] and o["transfer_bytes"] == 5 and o["sources"] == 31
                and o["short_read_retry"] and o["timeout_checked"] and o["non_consuming_wait"]
                and o["partial_stream"], "frame/stream semantics")
    elif case == "blocks":
        require(o["checked_addresses"] and o["generation_checks"] and o["mpu"] and
                o["bytes_per_block"] == 64 and o["delta"]["returned_blocks"] == 3 * o["delta"]["rounds"],
                "block accounting")
    elif case == "events":
        require(o["links"] == 7 and o["consumers"] == 2 and o["consume_before_waitset"] and o["aggregate"],
                "event consumers")
    elif case == "fdcan":
        require(o["bus"] == "FDCAN1 internal loopback" and not o["external_transceiver"]
                and o["invalid_length_rejected"] and o["id_scope_checked"]
                and o["delta"]["frames"] == 17 * o["delta"]["rounds"], "FD loopback")


def verify(label, key, record):
    p, o = record["program"], record["observation"]
    board, case = key.split("-", 1)
    require(board in accept.BOARDS, "not a selected board")
    hw, system = check_program(board, case, p)
    if (label, key) in KNOWN_FAILURES:
        check_failure(label, key, p, record)
        return
    check_image(p, record, hw, system)
    require(all(o[k] == p[k] for k in IDENTITY) and "probe" not in o, "program/readback mismatch")
    require(utc(o["observed_utc"]) >= utc(p["observed_utc"]), "inconsistent observation date")
    accept.validate_observation(case, board, o, p["elf"])
    if case in prepare.GUARD:
        guard.replay(p, o, system)
    else:
        check_standard(board, case, o, record["image"])
    if "wrap" in record or label == "B3":
        w = record["wrap"]
        require(w["model"] == p["model"] and w["elf"] == p["elf"] and w["counter"] == "TIM5_CNT"
                and w["halted_for_wrap"] is False and w["frequency_measured"] is False
                and utc(w["after"]["utc"]) > utc(w["before"]["utc"]), "wrong wrap identity")
        rollover.replay(w)


def check_retry(data):
    """D15 kept the unsuccessful reads as well as the successful RAM packets."""
    name = "f407ve-lifecycle"
    row = data["runs"][name]
    recheck = data["retry_capture"]
    issues = data["acquisition_issues"]
    observed = row["observation"]
    require(recheck["elf"] == row["program"]["elf"] and recheck["matched_elf"] is True,
            "wrong retry firmware")
    require(len(issues) == 3 and all(i["case"] == name and i["elf"] == recheck["elf"]
            and i["result"] == "UNKNOWN" and i["attempt"] == n and i["halt_check"] is (n != 2)
            for n, i in enumerate(issues, 1)), "wrong failed retry scope")
    require([i["reason"] for i in issues] == ["no coherent lifecycle snapshot",
            "unexpected lifecycle header", "no coherent lifecycle snapshot"], "missing failed read")
    require(issues[1]["rejected_header"][:4] == [134218193]*4, "lost rejected header")
    raw = recheck["samples"]
    require(len(raw) == 2 and all(len(g) == 2 for g in raw)
            and sha256(json.dumps(raw, separators=(",", ":")).encode()).hexdigest() == recheck["raw_hash"],
            "incomplete retry readback")
    snapshots, event = guard.lifecycle_snapshots(raw)
    require(observed["halted_for_snapshots"] is True and snapshots == observed["snapshots"],
            "retry snapshots mismatch")
    fields = ("kind", "app", "thread", "generation", "tick", "pc", "sp", "status", "address", "exception_return")
    require([observed["events"][0][f] for f in fields] == list(event), "retry fault mismatch")


def check_adc_retries(data):
    """Keep invalid reads distinct from target failures and independent passes."""
    no_commit = "no complete publication between commit reads"
    failed = "failure during SWD publication "
    expected = {
        "f407ve-adc_window": [no_commit, no_commit, failed + "0x80001d1"],
        "g474rc-adc_window": [no_commit],
        "f407ve-adc_trace": [no_commit, no_commit, failed + "0x200"],
    }
    issues = data["acquisition_issues"]
    require(set(data["retry_readbacks"]) == expected.keys()
            and len(issues) == sum(map(len, expected.values())), "incomplete ADC read history")
    for name, reasons in expected.items():
        row = data["runs"][name]
        obs, firmware = row["observation"], row["program"]
        sample = data["retry_readbacks"][name]
        start, end = utc(firmware["observed_utc"]), utc(obs["observed_utc"])
        previous = [i for i in issues if i["case"] == name]
        require([i["reason"] for i in previous] == reasons, "lost rejection reason")
        for index, item in enumerate(previous, 1):
            interrupted = item["reason"] == no_commit
            require(item["attempt"] == index and item["elf"] == firmware["elf"]
                    and item["halt_check"] is interrupted
                    and item["result"] == ("UNKNOWN" if interrupted else "FAIL"),
                    "misclassified SWD read")
            require(("packet" in item) == (name == "f407ve-adc_trace" and index >= 2),
                    "unexpected raw read inventory")
            if "packet" in item:
                packet = item["packet"]
                start = check_adc_packet(packet, firmware, start, end, item["halt_check"])
                try:
                    swd.stable_publications(packet["rows"], packet["width"])
                except ValueError as exc:
                    require(str(exc) == item["reason"], "different rejection")
                else:
                    raise ValueError("rejected ADC read became valid")
        groups = []
        for packet in sample["packets"]:
            start = check_adc_packet(packet, firmware, start, end, True)
            groups.append(swd.stable_publications(packet["rows"], packet["width"]))
        capture = sample["capture"]
        require(len(groups) == 2 and all(len(g) == 2 and g[0] == g[1] for g in groups)
                and start <= utc(capture["observed_utc"]) <= end
                and capture["elf"] == firmware["elf"] and capture["matched_elf"] is True
                and groups == capture["samples"]
                and sha256(json.dumps(groups, separators=(",", ":")).encode()).hexdigest() == capture["raw_hash"],
                "inconsistent ADC retry or image")
        require(obs["halted_for_snapshots"] is True
                and obs["publication_checks"] == [dict(attempts=2, stable=2)] * 2
                and adc_window.snapshots(groups, obs["model"]) == obs["snapshots"],
                "ADC snapshots differ from original reads")


def check_adc_packet(packet, firmware, start, end, halted):
    timestamp = utc(packet["utc"])
    require(packet["elf"] == firmware["elf"] and start <= timestamp <= end
            and packet["width"] == adc_window.WORDS and len(packet["rows"]) == (2 if halted else 32),
            "inconsistent ADC packet identity, time or width")
    return timestamp


def review(directory=CHECKPOINTS):
    """Re-evaluate archived observations. A recorded FAIL stays FAIL."""
    result = {}
    for file in sorted(directory.glob("*.json")):
        label = file.stem
        if label in SUPPLEMENT:
            continue
        data = read(file)
        require(data.get("runs"), "empty checkpoint " + label)
        if label == "D15":
            check_retry(data)
        if label == "D17":
            check_adc_retries(data)
        for key, record in data["runs"].items():
            revision = record.get("revision", data.get("revision", ""))
            require(revision in STAGES or re.fullmatch(r"[0-9a-f]{7,40}(\+probe)?", revision),
                    "unidentified revision " + label)
            try:
                verify(label, key, record)
            except (KeyError, TypeError, ValueError, IndexError, AssertionError) as exc:
                raise ValueError(f"{label}/{key} {exc}") from exc
            result[label, key] = record
    require(KNOWN_FAILURES.keys() <= result.keys(), "a recorded failure is missing")
    return result


def check_supplements(records, directory):
    h7 = read(directory / "H7_TX.json")
    failing = records["D2b", "h743zi-dma_recovery"]["program"]
    diag = h7["diagnostic"]
    # Two programming operations on the same ELF: failure and breakpoint localization.
    dated = {**failing, "observed_utc": h7["program"]["observed_utc"]}
    require(utc(failing["observed_utc"]) <= utc(dated["observed_utc"]) <= utc(diag["utc"])
            and h7["program"] == dated and diag["elf"] == failing["elf"] and
            diag["core"]["flags"] == diag["core"]["r0"] == "00000031" and
            diag["registers"]["40020014"] == "00000000", "H743 branch is not the same specimen")
    for name in ("meter", "meter-B5", "meter-B7", "dma", "calendar", "calendar-B7"):
        m = read(directory / f"{name}.json")
        require(m["identical"] is True and m["rows"] > 0 and digest(m["trace_sha256"])
                and digest(m["actions_sha256"]) and m["axioms"], "invalid archived model result")
        if name == "calendar-B7":
            require({"edgeStep", "frameReset", "unitEdge", "indexFits", "activeWindow"} <= set(m["axioms"]),
                    "missing window index argument")
        if name.startswith("calendar"):
            require(m["hardware"] == "UNKNOWN" and m["physical_latency_bound"] is None
                    and set(m["statuses"]) == set("012345678") and sum(m["statuses"].values()) == m["rows"],
                    "inconsistent calendar scope")
        if name == "dma":
            require(m["hardware"] == "UNKNOWN" and m["model_status"] == m["status"] == "PASS"
                    and m["glue"]["status"] == "PASS", "inconsistent DMA scope")
    static = read(directory / "static.json")
    require(static["status"] == "PASS" and static["hardware_status"] == "UNKNOWN"
            and static["firmware_execution"] == static["lean_execution"] == "N/A" and
            all(x["status"] in ("PASS", "N/A") for x in static["checks"].values()), "wrong static scope")


def catalog(directory):
    # Canonicalise line endings and indentation. Identical on LF and CRLF checkouts.
    return {f.name: sha256(json.dumps(read(f), sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            for f in sorted(directory.glob("*.json"))}


def check_ledger(directory=CHECKPOINTS, ledger=BASE / "ledger.json", extend=False):
    old = read(ledger) if ledger.is_file() else {}
    current = catalog(directory)
    require(old.items() <= current.items(), "previous checkpoint modified or removed")
    if extend:
        ledger.write_text(json.dumps(current, sort_keys=True, indent=2) + "\n", encoding="ascii", newline="\n")
    else:
        require(old == current, "unindexed or missing checkpoint")
    return len(current)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--extend", action="store_true", help="add new, reviewed files to the offline ledger")
    args = parser.parse_args()
    records = review()
    check_supplements(records, CHECKPOINTS)
    files = check_ledger(extend=args.extend)
    counts = Counter(row["observation"]["result"] for row in records.values())
    report = dict(replay="PASS", files=files, recorded=counts, board_execution=False,
                  scope="Archived assertions and summary consistency only. No new hardware or WCET evidence.")
    print(json.dumps(report) if args.json else f"PASS offline replay, archived outcomes {dict(counts)}")


if __name__ == "__main__":
    main()
