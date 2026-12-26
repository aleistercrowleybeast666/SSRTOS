"""Test the identity and permission boundary of Protected starters against local ST inputs."""
from argparse import ArgumentParser
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import tomllib

from tier_b_lab import DB, ROOT, inventory, run_ss, save, sha
from vendor_cubemx_hal_ll import PACK_F4, PACK_H7, _REF_DIR
import cmsis
import target

CASES = {
    "STM32F446RET6": ("--pack", PACK_F4, None),
    "STM32H747XIH6": ("--pack", PACK_H7, "cm7_only_bcm4_off"),
    "STM32G0B1RET6": ("--header", _REF_DIR/"cmsis-device-g0/Include/stm32g0b1xx.h", None),
    "STM32WL55JCI6": ("--header", _REF_DIR/"cmsis-device-wl/Include/stm32wl55xx.h", "cm4_only_ese_off"),
    "STM32H563ZIT6": ("--header", _REF_DIR/"cmsis-device-h5/Include/stm32h563xx.h", None),
}


def change(text, key, value):
    original = r"[ \t]*true[ \t]*" if value is False else r"[ \t]*false[ \t]*" if value is True else ".*"
    result, count = re.subn(r"(?m)^"+key+r"[ \t]*="+original+"$", key+" = "+json.dumps(value), text)
    assert count == 1 and result != text, key
    return result


def check(folder, part, rows):
    opt, src, condition = CASES[part]
    args = ["--mcu", part, "--db", DB, opt, src]
    assessed = run_ss(["assess", *args])
    starter = assessed["protected_starter"]
    assert starter["secondary_condition"] == condition
    assert assessed["classification"]["key"] == "protected_capable"
    assert assessed["protected"]["adapter"] and assessed["physical"]["status"] == "UNKNOWN"
    assert assessed["protected_scope"] == "reset_cpu_mpu_compare"
    assert assessed["automatic_fallback"] is False
    p = folder/part
    run_ss(["new", p, starter["template"], "--shared-sdk", *args])
    run_ss(["validate",p])
    h = p/"hardware.toml"
    s = p/"system.toml"
    raw = h.read_text("utf8")
    sys = s.read_text("utf8")
    cfg = tomllib.loads(raw)
    desc = cfg["target"]
    row = inventory.lookup(rows,part)
    assert cfg["mcu"] == part and cfg["package"] == row["package"]
    assert desc["source"] == "cubemx+cmsis"
    assert tomllib.loads(sys)["mode"] == "Protected"
    assert not cfg.get("devices") and not cfg.get("vendor")
    assert desc["profile_sha256"] == target._profile_sha256(part, row["package"], desc)
    record = dict(mcu=part, template=starter["template"], secondary=condition, status="PASS",
                  hardware=sha(h), system=sha(s), header=desc["header_sha256"],
                  profile=desc["profile_sha256"], refused={})
    # Test an inconsistent profile whose internal checksum has been recomputed.
    for key, value in [("db_sha256","0"*64), ("header_sha256","1"*64),
                       ("irq_count",desc["irq_count"]-1)]:
        edited = change(raw, key, value)
        fresh = target._profile_sha256(part, row["package"], tomllib.loads(edited)["target"])
        edited = change(edited, "profile_sha256", fresh)
        h.write_text(edited, "utf8", newline="\n")
        e = run_ss(["validate",p], expect_ok=False)
        assert e["code"] in ("SS203","SS407"), e
        record["refused"][key] = e["code"]
    h.write_text(raw, "utf8", newline="\n")
    for key,value in [("opt","s"),("lto",True),("lean",False),("impact",False),
                      ("mpu",False),("enforce_permissions",False),("recovery",False)]:
        s.write_text(change(sys,key,value),"utf8",newline="\n")
        e = run_ss(["validate",p],expect_ok=False)
        record["refused"][key] = e["code"]
    s.write_text(sys, "utf8", newline="\n")
    run_ss(["validate",p])
    assert (sha(h),sha(s))==(record["hardware"],record["system"])
    if opt=="--header":
        assert sha(src) == desc["header_sha256"]
        alt = folder/src.name
        alt.write_bytes(src.read_bytes()+b"\n/* different local header revision */\n")
        wrong = ["--mcu",part,"--db",DB,"--header",alt]
        # A descriptor re-derived from changed header text is no longer a reviewed port.
        report = run_ss(["assess",*wrong])
        assert report["standard"]["adapter"] and not report["protected"]["adapter"]
        assert report["classification"]["blocker"]=="port_identity_mismatch",report
        dest = folder/("mismatch-"+part)
        e = run_ss(["new",dest,starter["template"],"--shared-sdk",*wrong],expect_ok=False)
        assert e["code"]=="SS407" and not dest.exists()
        record["refused"]["changed_header"] = e["code"]
    if part=="STM32F446RET6":
        owner = tomllib.loads(sys)["apps"][0]["name"]
        e = run_ss(["vendor",p,"--owner",owner,"--pack",src,"--select","TIM2=LL"],expect_ok=False)
        assert (sha(h),sha(s))==(record["hardware"],record["system"])
        record["refused"]["vendor_preview"] = e["code"]
    print("PASS",part,condition,len(record["refused"]),"negative inputs")
    return record


def primary_view():
    raw = '#if defined(CORE_CM0PLUS)\n#include "core_cm0plus.h"\n#else\n#include "core_cm4.h"\n#endif\n'
    assert "core_cm0plus.h" not in cmsis.primary_text(raw, "cm4")
    for bad in (raw.replace("CORE_CM0PLUS","CORE_CM0PLUS) || defined(OTHER"),
                raw.split("#endif")[0], raw+raw, raw.replace("core_cm4","core_cm7")):
        try:
            cmsis.primary_text(bad, "cm4")
        except ValueError:
            continue
        raise AssertionError("unreviewed primary core branch")


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    primary_view()
    rows=inventory.products(DB)
    with TemporaryDirectory(dir=ROOT/"target") as tmp:
        checks=[check(Path(tmp),mcu,rows) for mcu in CASES]
    save(args.out, __file__, dict(results=checks, invalid_branches=4,
         boundary="Host configuration and permission checks with local CMSIS files. No execution on silicon."))


if __name__=="__main__":
    main()
