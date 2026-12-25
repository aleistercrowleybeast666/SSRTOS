"""Review the former combined endpoint rows without using them as positive evidence."""
from copy import deepcopy

import alpha_support as c
from alpha_support import require
import endpoints
import field30
import four_results as four
import lab_cards
import link_check
import scope

HISTORY = c.RECORDS / "field-history.json"
PIN = "e19917b08949dfa91b885f7d7d83b9919e9f7c618798c1a31695bc8319f85932"
REASONS = {
    "external-optional": "原记录合并通用 SPI/I²C、串口/CAN 与 SD 缺件。分项复审，组合事务 A22c 仍未覆盖。",
    "alpha-card": "接卡前的单线工程。外部只读 A30 按实际读回另核，Protected 撤销与恢复 B13h 单列。",
    "alpha-peers": "准备阶段的镜像与替身。实物对端按同一编号分别评估，替身不作实物证据。",
    "alpha-four": "保留首轮对照、失败与换卡记录。A28、A30 只采纳相符制品的实测，B13h 不沿用二者的结论。",
}
# Pairs are cumulative. An opposite direction or a single endpoint cannot stand in.
NEEDED = {
    "A28": {"first_can_request", "first_can_reply", "first_uart_send", "first_uart_receive",
            "first_back_send", "first_back_receive", "can_request", "can_reply"},
    "A30": {"tf_h7"},
}


def history(data):
    require(data["schema"] == "ssrtos-earlier-endpoints-1"
            and data["source"] == scope.CURRENT.relative_to(c.ROOT).as_posix()
            and data["revision"] == "b1a06c5bb72997210a5348155dfdd8e9eabc3cd9"
            and data["sha256"] == "ef81e6178dc7c62b7f41bf9e7fff642e9689264112cf96701528d80cf4105690"
            and [r["id"] for r in data["rows"]] == list(REASONS), "predecessor set")
    claims = set()
    for row in data["rows"]:
        require(row["status"] == "UNKNOWN" and row["inputs"] and c.replay.digest(row["input_id"])
                and c.digest(c.ROOT / row["record"]) == row["sha256"], "earlier endpoint claim")
        claims.update(row["claims"])
    require(claims == {"A22c", "A28", "A30", "B13h"}, "scope of earlier claims")
    return [dict(original=r, reason=REASONS[r["id"]]) for r in data["rows"]]


def match(key, current, actual):
    require(key in NEEDED and NEEDED[key] <= current.keys() & actual.keys(), "incomplete " + key)
    for name in NEEDED[key]:
        trial, build = actual[name], current[name]
        program = trial["program"]
        require(program["verified"] is True and program["mode"] == build["mode"] == "Standard"
                and all(build[f] == program[f] for f in ("elf", "config"))
                and build["sdk"] == c.lineage.CAN_PLL and trial["sample"]["readback"] is True,
                "not the same verified external image " + name)


def review():
    require(c.digest(HISTORY) == PIN, "unreviewed endpoint history")
    rows = history(c.read(HISTORY))
    # Replays the raw pairs, the independent RAM program, the failed transfers,
    # the read-only grant and all old -> new command / ELF / BIN / HEX checks.
    current = endpoints.load()["current"]
    actual = {k: r for k, _, _, r in endpoints.cases()}
    for key in NEEDED:
        match(key, current, actual)
    expected = four.check_reference("H7", c.read(four.SAVED)["reference"]["H7"])
    card = actual["tf_h7"]
    require(expected == field30.reference()["H7"] and card["site"] == "H7"
            and lab_cards.verify(card, "Standard", expected) == "PASS",
            "cross-mode agreement does not replace a bare-metal reference")
    return rows


def controls():
    original = c.read(HISTORY)
    negatives = 0
    for index in range(len(REASONS)):
        for field, value in (("status", "PASS"), ("sha256", "0"*64)):
            bad = deepcopy(original)
            bad["rows"][index][field] = value
            negatives += link_check.reject(history, bad)
    current = c.read(endpoints.SAVED)["current"]
    actual = {k: r for k, _, _, r in endpoints.cases()}
    for key, trials in NEEDED.items():
        for name in trials:
            negatives += link_check.reject(match, key, current, {k: v for k, v in actual.items() if k != name})
            for field, value in (("elf", "0"*64), ("config", "0"*64), ("mode", "Protected"), ("verified", False)):
                bad = dict(actual[name], program={**actual[name]["program"], field: value})
                negatives += link_check.reject(match, key, current, {**actual, name: bad})
    negatives += link_check.reject(match, "B13h", current, actual)
    negatives += link_check.reject(match, "A22c", current, actual)
    card = actual["tf_h7"]
    wrong = card["sample"]["words"][6] ^ 1
    negatives += link_check.reject(lab_cards.verify, card, "Standard", wrong)
    return negatives


if __name__ == "__main__":
    print("PASS", len(review()), "original UNKNOWN rows, paired exchanges, H7 independent read check,",
          controls(), "rejections. No general SPI / I2C or Protected storage conclusion.")
