"""Offline checks of build selection, Rust cfg filtering and ELF name matching."""
from copy import deepcopy
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "acceptance"))
import config_complexity as screen
from replay import read, require


def blocked(call):
    try:
        call()
    except ValueError:
        return
    raise AssertionError("incorrect scope accepted")


def main():
    data = read(screen.SAVED)
    rows = screen.review(data)
    functions = {screen.name(row): row for row in rows}
    require(len(set(map(screen.symbol, rows))) == 27, "colliding names")
    flags = {"ss_queue", "ss_mpu", 'feature="timer-control"'}
    for expr, expected in [
        ("all(ss_queue,not(ss_dynamic))", True), ("any(ss_queue,ss_event,ss_mutex)", True),
        ("not(ss_mpu)", False), ("all(ss_queue,any(ss_event,ss_dynamic))", False),
        ('any(test,feature="timer-control")', True), ('any(test,feature="sd-read")', False)
    ]:
        require(screen.enabled(expr, flags) is expected, expr)
    for expr in ("", "not()", "not(ss_queue,ss_mpu)", "all(ss_mpu", "ss_mpu)", "xor(ss_queue,ss_mpu)",
                 'cfg!(ss_mpu)', "any(ss_mpu,broken)", "any(ss_a,,ss_b)"):
        blocked(lambda: screen.enabled(expr, flags))
    for key, fn, score in [
        ("f407ve-device", "f407.transfer", 72), ("f407ve-adc_trace", "f407.transfer", 77),
        ("g474rc-records", "apps.port_call", 20), ("h743zi-quota", "mpu.check_layout", 17),
        ("f407ve-services", "ss_shell.Shell_Execute", 66),
    ]:
        cfg = data["rows"][key]["flags"]
        require(screen.eligible(functions[fn], cfg) and screen.projected(functions[fn], cfg) == score, key)
    f4 = data["rows"]["f407ve-device"]
    require(not screen.eligible(functions["f103.init"], f4["flags"])
            and not screen.eligible(functions["h743.transfer"], f4["flags"]), "cross-chip assignment")
    for action in ("feature", "cpu", "mode", "missing", "outside", "score", "address", "zero", "symbol"):
        copy = deepcopy(data)
        item = copy["rows"]["f407ve-device"]
        if action == "feature":
            item["flags"]["runtime"].remove("ss_driver")
        elif action == "cpu":
            item["flags"]["runtime"].remove("ss_f407")
        elif action == "mode":
            item["flags"]["runtime"].remove("ss_cycle_budget")
        elif action == "missing":
            del copy["rows"]["f407ve-device"]
        elif action == "outside":
            item["scores"]["h743.transfer"] = 25
        elif action == "score":
            item["scores"]["f407.transfer"] = True
        elif action == "address":
            item["symbols"]["f407.transfer"][0] = 0x08020000
        elif action == "zero":
            item["symbols"]["f407.transfer"][1] = 0
        else:
            item["symbols"]["h743.transfer"] = item["symbols"]["f407.transfer"]
        blocked(lambda: screen.review(copy))
    print("PASS 27 unique symbol names, 6 predicates, 5 projected scores, 2 chip exclusions, 18 rejected inputs")


if __name__ == "__main__":
    main()
