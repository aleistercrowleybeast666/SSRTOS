"""Rebuild the nine fixture identities and replay field measurements without connecting a probe."""
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from hashlib import sha256
from unittest.mock import patch
import card_reference
import argparse
import tempfile

import alpha_support as c
import four_results as four
import lab_can
import lab_cards
import lab_restore
import lab_twins
import lab_vcp
import link_check
from alpha_support import require

SAVED = c.RECORDS / "field30.json"
PIN = "8e32f61bea51ea033d79b93d9cb04bb29b3385bcae3cea1fe0049890d53f5cba"
# Site, SDK input fingerprint, fixture factory, bench build and observation.
CASES = {
    "can_request": ("F4-A", c.lineage.CAMPAIGN, lab_can.make, ("can_request",), "can3/can_request", "can3-read1"),
    "can_reply": ("F4-B", c.lineage.CAMPAIGN, lab_can.make, ("can_reply",), "can3/can_reply", "can3-read1"),
    "vcp": ("F4-A", c.lineage.CAMPAIGN, lab_vcp.make, (), "vcp1", "vcp-read1"),
    "tf_h7": ("H7", c.lineage.PIO, lab_cards.make, ("h743zi", "Standard", False),
              "v4/h743zi-Standard", "v4/H7-Standard01"),
    "owner_a": ("F4-A", c.lineage.PIO, lab_cards.make, ("f407ve", "Protected", True),
                "v4/f407ve-Protected", "v4/F4-A-Protected02"),
    "owner_c": ("F4-C", c.lineage.CAN_PLL, lab_cards.make, ("f407ve", "Protected", True),
                "tf30/f407ve-Protected", "tf30/F4-C-06"),
    "restore_a": ("F4-A", c.lineage.PIO, lab_restore.make, ("f407ve",),
                  "v4/f407ve-restore", "v4/F4-A-Protected01"),
    "restore_h7": ("H7", c.lineage.PIO, lab_restore.make, ("h743zi",),
                   "v4/h743zi-restore", "v4/H7-Protected01"),
    "twins": ("H7", c.lineage.PIO, lab_twins.make, (), "v4/h743zi-twins3", "v4/H7-twins01"),
}


def can_row(folder, role):
    return dict(program=c.read(folder / (role + "-program.json")), sample=c.read(folder / (role + ".json")))


def collect(root):
    """For this run only. Verify the original manifests and binary LOAD sizes before archiving."""
    items = {}
    for key, (label, _, _, _, rel, obs) in CASES.items():
        row = can_row(root / obs, key) if key in lab_can.ROLES else c.read(root / obs / "observation.json")
        sdk = root / "v4/sdk" if rel.startswith("v4/") else c.ROOT
        out = root / rel / ".ss/build"
        ev = c.read(out / "evidence.json")
        for name in ("report.json", "toolchain.json"):
            require(ev["files"][name] == c.digest(out / name), "altered build report")
        summary = c.read(out / "report.json")
        require(summary["toolchain"] == c.read(out / "toolchain.json") and ev["toolchain"] in tool_ids()
                and ev["toolchain"] == ev["files"]["toolchain.json"] and ev["command_digest"] == ev["files"]["commands.json"]
                and summary["image"] == c.read(out / "image.json")
                and summary["status"] == row["program"]["status"]
                and (summary["status"] != "PROTECTED" or
                     summary["lean"]["theorems"] == row["program"]["lean_theorems"] > 0), "bad inputs")
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            c.write_new(tmp / "flash.json", row["program"])
            c.write_new(tmp / "observation.json", row["sample"])
            record = c.physical.collect(root / rel, tmp, sdk=sdk)
        record["sample"] = record.pop("observation")
        record["site"] = label
        if key == "vcp":
            record["vcp"] = row["vcp"]
        items[key] = record
    failed = {k: c.read(root / (v + ".json")) for k, v in {
        "tx": "v2/F4-A-Protected01/observation", "abort": "F4-A-trace-v2",
        "original": "check-v2b/F4-A", "again": "check-trace2/F4-A",
        "short": "v2/H7-twins01/observation", "worker": "can2-read1/worker"}.items()}
    failed.update({k: can_row(root / "can2-read1", k) for k in lab_can.ROLES})
    return dict(schema="ssrtos-field-1", records=items, prior=failed, silent=c.read(root / "can3/b_silent.json"),
                reference=c.digest(four.SAVED))


@lru_cache(maxsize=None)
def fixture(key):
    _, sdk, make, args, *_ = CASES[key]
    expected, hw, system = c.describe(make, *args)
    return expected, hw, system, c.identity(dict(project=expected, sdk=c.lineage.exact(sdk)))


@lru_cache(maxsize=1)
def reference():
    require(c.digest(four.SAVED) == four.SHA, "changed bare-metal reference")
    data = c.read(four.SAVED)
    return {k: four.check_reference(k, row) for k, row in data["reference"].items()}


@lru_cache(maxsize=1)
def tool_ids():
    return set(c.read(c.board_delta.BUILDS)["tools"])


def identity(key, record):
    label, sdk, *_ = CASES[key]
    project, hw, system, inputs = fixture(key)
    src, p, r = record["source"], record["program"], record["sample"]
    part = c.swd.DEVICES[hw["mcu"]]
    require(record["site"] == label and hw["mcu"] == c.prepare.BOARDS[four.PROFILES[label]][0]
            and p["model"] == hw["mcu"] and p["board"] == hw["mcu"] + "@" + hw["board"]
            and int(p["cpuid"], 16) >> 4 & 4095 == part.part and int(p["idcode"], 16) & 4095 == part.device
            and p["verified"] is True and p["flash_kib_observed"] == part.kib and p["rdp"] == "aa"
            and p["write_protection"] is False and p["mode"] == system["mode"]
            and p["status"] == p["mode"].upper() and p["artifact"] == "PASS", "different target or mode")
    require(src["project"] == project and src["sdk"] == sdk and src["inputs"] == inputs
            and src["toolchain"] in tool_ids() and all(c.replay.digest(x) for x in
                (record["hex"], record["bin"], p["elf"], p["config"], src["kernel"], src["commands"],
                 src["normalized"]["canonical"])) and src["normalized"]["rows"] > 0, "different build")
    require(record["rates"]["cpu_hz"] == record["rates"]["systick_hz"] == hw["cpu_hz"]
            and record["rates"]["source"] == "HSI" and not record["image"]["cache"]["compiled"]
            and 0 < record["image"]["ram"] <= hw["ram_bytes"], "clock, cache or footprint")
    if p["mode"] == "Protected":
        t = record["image"]["timer"]
        require(p["lean_theorems"] > 0 and t["forced_compare_vector"] is True and t["source"] == "TIM5_CH1"
                and t["unit_counts"] * system["kernel"]["tick_hz"] == record["rates"]["budget_hz"],
                "missing timer or configured proof")
    end = 0x08000000
    require(p["segments"][0][0] == hex(end), "no vectors")
    for a, length in p["segments"]:
        base = int(a, 16)
        require(end <= base < base+length <= 0x08020000, "outside bench allocation")
        end = base+length
    require(all(type(x) is int and 0 <= x < 2**32 for x in r["words"]), "invalid mailbox")
    if key == "vcp":
        require(all(p[k] == r[k] for k in ("board", "model", "elf", "cpuid", "idcode"))
                and c.replay.utc(p["observed_utc"]) <= c.replay.utc(r["observed_utc"])
                and r["matched_elf"] is True and r["matching_halted_copies"] == 2 and r["cfsr"] == 0
                and r["vtor"] == "0x8000000" and (r["systick_load"]+1)*system["kernel"]["tick_hz"]
                == hw["cpu_hz"], "sample or readback mismatch")
    else:
        four.sample(record, label, system["mode"])

@lru_cache(maxsize=1)
def compare128():
    # Reconstruct the archived SRAM control for review only. It had permission
    # to restore a complete known alternate pattern. Both runs took the first
    # exit after comparing all 128 original words. No automatic flashing path.
    s = card_reference.SOURCE.read_text("ascii").replace(
        "static SdCheckResult Card_TestRestore", "__attribute__((unused)) static SdCheckResult Card_TestRestore")
    s = s.replace("    return Card_TestRestore();\n", """    const volatile uint32_t *previous_report = (const volatile uint32_t *)(uintptr_t)0x2001c000u;
    const volatile uint32_t *saved = previous_report + 16u;
    if (previous_report[0] != 0x43415244u || previous_report[3] != 16u ||
        previous_report[15] != 0x43544d54u) { return SD_WRITE_LOCK; }
    unsigned matches = 0u;
    unsigned alternate = 0u;
    for (unsigned i = 0; i < 128u; ++i)
    {
        uint32_t v = saved[i];
        if (v == s_page[i]) { ++matches; }
        if ((v ^ (i >= 56u && i < 64u ? 0x5a5a5a5au : 0u)) == s_page[i]) { ++alternate; }
    }
    s_card.phase = 10u;
    if (matches == 128u) { s_card.restored = 1u; return SD_OK; }
    if (alternate != 128u) { return SD_WRITE_LOCK; }
    s_card.tested = 1u;
    for (unsigned i = 0; i < 128u; ++i) { s_original[i] = saved[i]; }
    r = Card_Program(s_original);
    if (r != SD_OK) { return r; }
    r = Card_Read(TEST_LBA, s_page);
    if (r != SD_OK) { return r; }
    for (unsigned i = 0; i < 128u; ++i) { if (saved[i] != s_page[i]) { return SD_RESTORE_CHECK; } }
    s_card.restored = 1u;
    return SD_OK;
""")
    return sha256(s.encode("ascii")).hexdigest(), s


def rebuild_control(data):
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp)/"compare128.c"
        source.write_text(compare128()[1], "ascii", newline="\n")
        with patch.object(card_reference, "SOURCE", source):
            card_reference.build(Path(tmp), "f407ve", True)
        require(c.digest(Path(tmp)/"ref.bin") == data["prior"]["original"]["image"], "control build drift")


def attempts(prior, items):
    # Preserve failing tests as failing trials. Independent bare-metal rereads
    # are observations after failure, never a substitute for a verified write.
    tx, abort = prior["tx"], prior["abort"]
    w = four.sample(tx, "F4-A", "Protected")
    require(w[2:4] == [9, 16] and w[14] == 14 and tx["program"]["elf"] == abort["elf"]
            and tx["program"]["elf"] != items["restore_a"]["program"]["elf"]
            and abort["regs"][-1][1:3] == [80, 480] and abort["regs"][-1][4] == 24,
            "missing transmit underrun")
    original = c.read(four.SAVED)["reference"]["F4-A"]["words"]
    for key in ("original", "again"):
        item = prior[key]
        w = item["words"]
        require(item["instance"] == "F4-A" and item["copies"] == 2 and item["verified"] is True
                and item["write_restore"] is True and w[1:4] == [0, 10, 17] and w[13:15] == [0, 1]
                and item["source"] == compare128()[0] and item["image"] == prior["original"]["image"]
                and w[6:9] == original[6:9], "missing post-abort read")
    times = [tx["sample"]["utc"], prior["original"]["utc"], abort["utc"], prior["again"]["utc"],
             items["restore_a"]["program"]["observed_utc"]]
    require(sorted(times, key=c.replay.utc) == times and len(set(times)) == len(times), "bad abort chronology")
    w = four.sample(prior["short"], "H7", "Protected")
    require(w[4:7] == [16, 11, 28] and w[15] == 1 and
            prior["short"]["program"]["elf"] != items["twins"]["program"]["elf"], "lost short window")
    require(four.sample(prior["can_request"], "F4-A", "Standard")[2] == 42 and
            four.sample(prior["can_reply"], "F4-B", "Standard")[2:4] == [14, 2048] and
            prior["worker"]["words"][2:4] == [90, 2048] and prior["worker"]["readback"] is True,
            "lost CAN control failure")


def replay(data):
    items, silent = data["records"], data["silent"]
    require(data["schema"] == "ssrtos-field-1" and items.keys() == CASES.keys()
            and data["reference"] == four.SHA, "missing trial or original")
    for key, record in items.items():
        identity(key, record)
    attempts(data["prior"], items)
    lab_can.verify(items)
    a, b = (items[k] for k in lab_can.ROLES)
    require(silent["verified"] is True and silent["model"] == b["program"]["model"]
            and silent["elf"] == "a5465cf87b144263428f77768d1d718b816221675eac3520143a8a77977b2557"
            and c.replay.utc(silent["observed_utc"]) < c.replay.utc(a["program"]["observed_utc"])
            < c.replay.utc(b["program"]["observed_utc"]) <= c.replay.utc(a["sample"]["utc"])
            and a["sample"]["words"][9] > 0, "offline or controller pressure not observed")
    states = lab_vcp.verify(items["vcp"])
    require(states == {"invalid/bad": 28, "open/bad": 10, "complete/bad": 8, "split/bad": 2},
            "online collection changed")
    for key in ("tf_h7", "owner_a", "owner_c"):
        item = items[key]
        if key.startswith("owner_"):
            require(item["sample"]["words"][3:5] == [48, 48], "incomplete read or companion log")
        require(lab_cards.verify(item, item["program"]["mode"], reference()[item["site"]]) == "PASS",
                "no independent comparison")
    p = items["owner_c"]["program"]
    require(p["reverified_after_interruption"] is True and p["completed_empty_tail"] == [3, 4],
            "missing C interruption")
    for key in ("restore_a", "restore_h7"):
        lab_restore.verify(items[key]["sample"]["words"])
    lab_twins.verify(items["twins"]["sample"]["words"], reference()["H7"])


def negatives(data):
    count = 0
    for key in CASES:
        for area, field, value in (("source", "sdk", "0"*64), ("program", "verified", False),
                                   ("program", "observed_utc", "2099-01-01T00:00:00+00:00"),
                                   ("source", "toolchain", "0"*64)):
            row = deepcopy(data["records"][key])
            row[area][field] = value
            count += link_check.reject(identity, key, row)
    for key, fields in {"can_request": [2, 3, 4, 5, 10, 11], "can_reply": [4, 8],
                        "tf_h7": [6], "owner_c": [3, 7], "owner_a": [4, 6],
                        "restore_a": [3, 5, 6, 7, 12, 14], "restore_h7": [6, 7],
                        "twins": [4, 5, 6, 8, 9, 10, 11, 13, 14, 20]}.items():
        for i in fields:
            bad = deepcopy(data)
            bad["records"][key]["sample"]["words"][i] ^= 1
            count += link_check.reject(replay, bad)
    for field in (1, 2, 3, 26):
        bad = deepcopy(data)
        bad["records"]["vcp"]["vcp"][field] ^= 1
        count += link_check.reject(replay, bad)
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rebuild-control", action="store_true")
    parser.add_argument("--negative", action="store_true")
    args = parser.parse_args()
    require(c.digest(SAVED) == PIN, "unreviewed archive")
    data = c.read(SAVED)
    replay(data)
    print("PASS", len(CASES), "fixtures, two verified write/restore cycles, one dual-owner recovery,",
          "4096 CAN exchanges, independent ADC capture. SWD live reference failed 48/48.")
    if args.rebuild_control:
        rebuild_control(data)
    if args.negative:
        print("PASS", negatives(data), "rejection cases")
