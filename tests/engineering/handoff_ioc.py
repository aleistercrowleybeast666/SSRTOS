"""Compare import, assessment, preview and creation on one immutable local IOC."""
from argparse import ArgumentParser
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from arm_fixture import EXE, ROOT, need, sha

sys.path.insert(0, str(ROOT / "tools/stm32"))
from inventory import db_path, database_version

BOARD = (ROOT / "tests/host/fixtures/l476-reference.ioc").read_text("utf8")
CASES = {
    "plain": (BOARD, [], True),
    "explicit_native": (BOARD, ["--enable", "USART2"], False),
    "endpoint": (BOARD, ["--endpoints", "USART2=1"], False),
    "conflicting_mcu": (BOARD, ["--mcu", "STM32F446RET6"], False),
    "family": (BOARD.replace("Family=STM32L4", "Family=STM32F4"), [], False),
    "package": (BOARD.replace("LQFP64", "LQFP100"), [], False),
    "model": (BOARD.replace("STM32L476RGTx", "STM32L476ZGTx"), [], False),
    "group": (BOARD.replace("STM32L476R(C-E-G)Tx", "STM32L475R(C-E-G)Tx"), [], False),
    "custom_clock": (BOARD, ["--hse-hz", "8000000", "--hse-mode", "crystal"], False),
    "double_pin": (BOARD+"PA2-WKUP.Signal=I2C4_SCL\n", [], False),
    "custom_pin": (BOARD+"PK15.Signal=GPIO_Output\n", [], False),
    "reset_clock": (BOARD+"RCC.HCLKFreq_Value=80000000\n", ["--keep-clock"], True),
    "wildcard": (BOARD.replace("STM32L476RGT6", "STM32L476RGTx"), ["--mcu", "STM32L476RGT6"], True),
    "native_as_tier_b": (BOARD.replace("STM32L476RGT6", "STM32F407VET6"),
                          ["--mcu", "STM32L476RGT6"], False),
}


def invoke(*args):
    r = subprocess.run([EXE, *args, "--json"], cwd=ROOT, capture_output=True, timeout=80)
    output = json.loads(r.stdout)
    need(output["ok"] == (r.returncode == 0), "inconsistent status")
    return output.get("data") if output["ok"] else output


def run(before, db):
    results = {}
    with TemporaryDirectory(prefix="ss-review-") as name:
        work = Path(name)
        source = work / "导入 sample.ioc"
        for key, (body, flags, expect) in CASES.items():
            source.write_text(body, "utf8", newline="\n")
            target = work / key
            digest = sha(source)
            opts = ["--db", str(db), *flags]
            q = invoke("assess", source, *opts)
            starters = [q.get("standard", {}).get("starter", {})]
            starters += list(q.get("standard", {}).get("templates", {}).values())
            assessed = [s.get("status") == "PASS" for s in starters]
            argv = ("new", target, "minimal", "--ioc", source, "--shared-sdk", *opts)
            p = invoke(*argv, "--preview")
            preview = "review" in p
            results[key] = dict(expected=expect, assessment_allowed=any(assessed),
                                preview_allowed=preview,
                                verdict="PASS" if all(x == expect for x in assessed+[preview]) else "FAIL")
            need(not target.exists() and sha(source) == digest, "preview side effects")
            if before:
                continue
            need(results[key]["verdict"] == "PASS", (key, results[key], q.get("inventory_error"), p.get("message")))
            isolated = q.get("protected", {}).get("starter", {})
            need((isolated.get("status") == "PASS") == expect, (key, isolated))
            pargs = ("new", work/(key+"_protected"), "protected_app", "--ioc", source, "--shared-sdk", *opts)
            plan = invoke(*pargs, "--preview")
            need(("review" in plan) == expect, (key, plan.get("message")))
            results[key]["protected_allowed"] = "review" in plan
            need(q.get("protected_evidence", {}).get("status") != "PASS", key)
            need(q.get("physical", {}).get("status") != "PASS", key)
            if expect:
                need(q["pins"]["PA2"] == "USART2_TX" and not p["ioc"]["active"], "reference pins only")
                need("USART2" in q["reference_only"]["instances"], "missing inactive device")
                if key == "reset_clock":
                    need(q["clock"]["status"] == "reset_only" and q["clock"]["hz"] == 4000000, key)
                if key == "plain":
                    source.write_text(body + "# changed\n", "utf8", newline="\n")
                    stale = invoke(*argv, "--review", p["review"])
                    need(stale.get("ok") is False and not target.exists(), "stale proposal accepted")
                    source.write_text(body, "utf8", newline="\n")
                made = invoke(*argv, "--review", p["review"])
                need(made.get("created") and (target/"cubemx/board.ioc").read_bytes() == source.read_bytes(), key)
                verify = invoke("assess", target)
                need(verify["standard"]["configuration"] == "PASS" and
                     verify["protected"]["adapter"] is True and verify["artifact"]["status"] != "PASS", key)
                need(verify["protected"]["configuration"]=="FAIL", key)
                created=invoke(*pargs, "--review", plan["review"])
                need(created.get("created"), key)
                actual=invoke("assess", work/(key+"_protected"))
                need(actual["protected"]["configuration"]=="PASS" and not actual["devices"],key)
                need(actual["physical"]["status"]=="UNKNOWN" and actual["artifact"]["status"]=="UNKNOWN",key)
            else:
                actual = invoke(*argv)
                need(actual.get("ok") is False and not target.exists(), "invalid project materialized")
                rejected=invoke(*pargs)
                need(rejected.get("ok") is False and not (work/(key+"_protected")).exists(),key)
    return {"schema": 1, "scope": "local host and fresh shared-SDK templates only",
            "phase": "inherited" if before else "fixed", "cli": sha(EXE),
            "db": database_version(db), "cases": results}


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--before", action="store_true", help="record the actual inherited behavior")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--db", type=Path)
    args = parser.parse_args()
    data = run(args.before, db_path(args.db))
    if args.out:
        with args.out.open("x", encoding="utf8", newline="\n") as out:
            json.dump(data, out, sort_keys=True, indent=2)
            out.write("\n")
    print(data["phase"], len(CASES), "mismatches", [k for k, v in data["cases"].items() if v["verdict"] == "FAIL"])
