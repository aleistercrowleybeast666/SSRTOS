"""Offline physical evidence replay. Test the aliases and fail-closed binding rules here."""
from copy import deepcopy
from pathlib import Path
import argparse
import tempfile

import alpha_support as c
import bench_sites as sites
import card_reference
import lab_cards
import lab_links
import link_check
from alpha_support import require

SAVED = c.RECORDS / "four-fixtures.json"
SHA = "1cbc87c09bd64897e59a207ae4f11e0d4e46de1f21914bed3e11bd593c2523dd"
PROFILES = {"H7": "h743zi", **{f"F4-{k}": "f407ve" for k in "ABC"}}


def sample(event, label, mode):
    p, r = event["program"], event["sample"]
    require(p["verified"] is True and p["artifact"] == "PASS" and p["mode"] == mode
            and p["model"] == c.prepare.BOARDS[PROFILES[label]][0]
            and (mode != "Protected" or p["lean_theorems"] > 0)
            and all(c.replay.digest(p[k]) for k in ("elf", "config"))
            and c.replay.utc(p["observed_utc"]) <= c.replay.utc(r["utc"])
            and r["readback"] is True and r["copies"] == 2 and r["vtor"] == "08000000"
            and r["cfsr"] == r["hfsr"] == "00000000", "capture or date mismatch")
    return r["words"]


def check_reference(label, data):
    w = data["words"]
    require(data["instance"] == label and data["profile"] == PROFILES[label] and data["verified"] is True
            and data["copies"] == 2 and data["write_restore"] is True and data["source"] == c.digest(card_reference.SOURCE)
            and c.replay.digest(data["image"]) and len(w) == 16 and all(type(x) is int and 0 <= x < 2**32 for x in w)
            and w[:4] == [0x53445231, 0, 9, 17] and w[4] == (0x140 if label == "H7" else 0x540)
            and w[5] == 8 and w[7] == w[8] and w[11:] == [15, 4, 1, 1, 0x43544d54],
            "missing read, write verification or original restore")
    return w[7]


def replay(data):
    require(data["schema"] == "ssrtos-four-fixtures-1" and c.lineage.exact(data["sdk"])
            and data["links"].keys() == lab_links.PAIRS.keys() and len(data["attempts"]) == 5, "campaign coverage")
    for group, assignments in lab_links.PAIRS.items():
        pair = data["links"][group]
        require(pair.keys() == assignments.keys(), "missing endpoint")
        link_check.pair("uart" if group == "back" else group,
                        {role.replace("back_", "uart_"): sample(pair[role], label, "Standard")
                         for role, label in assignments.items()})
    require(data["links"]["back"]["back_receive"]["program"]["reverified_after_interruption"]
            and all(e["sample"]["words"][2] or not e["sample"]["words"][-1]
                    for e in data["attempts"].values()), "interruption or failures lost")
    require(set(data["reference"]) == {"F4-A", "F4-C", "H7"}, "wrong restoration scope")
    expected = {k: check_reference(k, v) for k, v in data["reference"].items()}
    for k in PROFILES:
        row = data["card_std"][k]
        words = sample(row, k, "Standard")
        if k in ("F4-A", "F4-C"):
            require(lab_cards.verify(row, "Standard", expected[k]) == "PASS", "reference mismatch")
        else:
            require(words[2:5] == [42, 0, 0], "initial error lost")
        row = data["card_protected"][k]
        require(sample(row, k, "Protected")[2:4] == [3, 0] and
                data["trace"][k]["elf"] == row["program"]["elf"], "initial Protected error lost")
    require(all(sample(x, k, "Protected")[2:4] == [3, 0] for k, x in data["wide"].items()), "window control")
    b = data["bare_recheck"]
    require(b["swap-F4-B"]["words"][1:6] == [4, 2, 8, 1, 0]
            and b["count-H7"]["words"][1:5] == [8, 3, 17, 0x140]
            and b["count-H7"]["words"][13:15] == [128, 0]
            and b["fixed-H7"]["words"][7] == expected["H7"]
            and lab_cards.verify(data["swap"]["F4-A"], "Standard", b["swap-F4-A"]["words"][7]) == "PASS"
            and data["swap"]["F4-B"]["sample"]["words"][2:4] == [42, 0], "swap or H7 control")
    for k, (cmd, flags, left) in {"F4-A": (17, 96, 380), "F4-C": (17, 96, 380),
                                  "F4-B": (8, 4, 0), "F4-B-swap": (55, 1, 0),
                                  "H7": (17, 96, 480), "F4-A-wide": (17, 96, 380)}.items():
        r = data["trace"][k]["regs"][-1]
        require((r[0] & 63, r[1] & 255, r[2]) == (cmd, flags, left), "abort trace changed")


def negative(data):
    count = 0
    row = dict(profile="f407ve", probe="TESTF4", uid=[1, 2, 3])
    other = dict(row, probe="TESTF5", uid=[4, 5, 6])
    sites.validate({"left": row, "right": other})
    for key, bad in [("uid", [1, 2, 3]), ("probe", "testf4"), ("probe", ""), ("uid", [0, 0, 0]),
                     ("uid", [0, True, 1]), ("uid", [-1, 0, 1]), ("profile", "unknown"),
                     ("khz", -1), ("khz", 10000)]:
        count += link_check.reject(sites.validate, {"a": row, "b": {**other, key: bad}})
    for name in ("A", "x/y", "COM1\\", "", "../bench"):
        count += link_check.reject(sites.validate, {"a": row, name: other})
    ctx = sites.bind(dict(board="f407ve", model="STM32F407VET6", confirm="fixture"), "left", row)
    plan = dict(board="fixture", dry_run=True, command=c.swd.program_command(row["probe"], ctx["model"]))
    code = sites.narrow(plan, ctx)[-1]
    require(code.index("reset halt") < code.index("different test unit") < code.index("flash write_image")
            and code.count("different test unit") == 3 and code.index("verify_image") > code.index("SS_BOUND"),
            "missing same-session protection")
    count += link_check.reject(sites.narrow, dict(plan, dry_run=False), ctx)
    count += link_check.reject(sites.narrow, dict(plan, command=["wrong"]), ctx)
    for key in ("uart", "back", "can"):
        fake = deepcopy(data)
        event = next(iter(fake["links"][key].values()))
        event["sample"]["words"][5] ^= 1
        count += link_check.reject(replay, fake)
    for k in data["reference"]:
        for i in (1, 3, 5, 7, 11, 12, 13, 14, 15):
            fake = deepcopy(data["reference"][k])
            fake["words"][i] ^= 1
            count += link_check.reject(check_reference, k, fake)
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rebuild-reference", action="store_true")
    args = parser.parse_args()
    require(c.digest(SAVED) == SHA, "unreviewed four-board archive")
    data = c.read(SAVED)
    replay(data)
    if args.rebuild_reference:
        for p in ("f407ve", "h743zi"):
            with tempfile.TemporaryDirectory() as tmp:
                card_reference.build(Path(tmp), p, True)
                require(all(v["image"] == c.digest(Path(tmp)/"ref.bin") for v in data["reference"].values()
                            if v["profile"] == p), "reference binary drift")
    print("PASS: original attempts, 3 pairs, 3 restored blocks,", negative(data), "negative controls")
