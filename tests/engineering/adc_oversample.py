"""Check production ADC oversampling routes and reject overflow or wider channel grants."""
from pathlib import Path
import argparse
import tomllib

from arm_fixture import build, command, need, suite
import compact_adc
import scan_build


def fixture(path, key):
    target = key.split("_")[0]
    if target in ("c031", "c071", "g071"):
        files = compact_adc.fixture(path, key)
    else:
        files = scan_build.fixture(target, "protected" in key)
    path.mkdir(exist_ok=True)
    if target in ("f103", "f407"):
        return files, 1, 0
    if target == "h743":
        ratio, shift = (777, 10)
    elif target in ("c031", "g071"):
        ratio, shift = (8, 3)
    else:
        ratio, shift = (256, 4)
    text = f"oversample={ratio},oversample_shift={shift}"
    hw = files["hardware.toml"]
    files["hardware.toml"] = hw.replace("scan=1,", "scan=1," + text + ",")
    return files, ratio, shift


def one(path, key):
    target = key.split("_")[0]
    files, ratio, shift = fixture(path, key)
    hw = files["hardware.toml"]
    for name, text in files.items():
        (path / name).write_text(text, "utf8")
    command("validate", path)
    adcs = [d["name"] for d in tomllib.loads(hw)["devices"] if d["name"].startswith("ADC")]
    need(adcs, "missing ADC")
    checks = []
    offsets = []
    if ratio > 1:
        code = f"oversample={ratio},oversample_shift={shift}"
        checks += [(code, f"oversample={1025 if target=='h743' else 512}", "oversample"),
                   (code, "oversample=256,oversample_shift=3", "16-bit sample"),
                   (code, "oversample=0,oversample_shift=0", "oversample")]
        if target != "h743":
            checks.append((code, "oversample=3,oversample_shift=2", "oversample"))
        if key == "c071":
            offsets = [20, 22, 23, 36, 39]
        if key == "h743_protected":
            offsets = [60, 62, 63, 76, 79]
    else:
        checks.append(("scan=1", "scan=1,oversample=4", "not supported by this ADC"))
    for start, changed, error in checks:
        need(start in hw, start)
        (path/"hardware.toml").write_text(hw.replace(start, changed, 1), "utf8")
        command("validate", path, reject=error)
    (path/"hardware.toml").write_text(hw, "utf8")
    table = ("IP_ROUTES", offsets, "native instance parameters mismatch") if offsets else None
    r = build(path, files, table, record=key == "g474_protected")
    r.update(adcs=adcs, ratio=ratio, shift=shift, rejected=len(checks))
    return r


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    suite(["g474_protected","h743_protected","c031","c071","g071","g071_dma",
           "f103_standard","f407_standard"], one, args.out, args.jobs)
