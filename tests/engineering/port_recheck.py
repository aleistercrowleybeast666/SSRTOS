"""Inspect previously linked port representatives again, without recompiling firmware.

Use a retained directory indexed by order reference. Only hardware.toml, system.toml,
.ss/build/{image.json,firmware.{elf,bin,hex},app_*/app.{elf,bin}} are needed. The
original summary and all hardware/configuration and ELF/BIN digests must agree.
"""
from argparse import ArgumentParser
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/hardware"))
import guard


def sha(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


def canonical(image):
    return hashlib.sha256(json.dumps(image, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def inspect(path, verifier, prior):
    out = path / ".ss/build"
    old = json.loads((out / "image.json").read_bytes())
    firmware = {ext: sha(out / ("firmware." + ext)) for ext in ("elf", "bin", "hex")}
    new = json.loads(subprocess.check_output([verifier, path], cwd=ROOT, timeout=60))
    assert old["outcome"] == new["outcome"] == "IMAGE_CONSISTENT"
    assert old["mode"] == new["mode"] == "Protected" and not new["simulation"]
    assert new["elf_sha256"] == firmware["elf"] and new["bin_sha256"] == firmware["bin"]
    if prior:
        original = json.loads(subprocess.check_output([prior, path], cwd=ROOT, timeout=60))
        assert original == old, path.name
    before = canonical(old)
    timer = old["time_enforcement"]
    binding = timer.get("reset_port_binding")
    if binding is None:
        timer.pop("reset_port_binding", None)
        assert "reset_port_binding" not in new["time_enforcement"]
    else:
        assert len(binding) == 8 and binding == new["time_enforcement"]["reset_port_binding"]
    assert old == new, path.name
    return dict(before=before, after=canonical(new), **firmware), new


def all_images(work, ledger, verifier, prior):
    assert ledger["physical"] == "NOT RUN" and ledger["selection"] == "layout" and not ledger["incomplete"]
    if prior:
        assert sha(prior) == ledger["verifier"]
    result = {}
    for r in ledger["results"]:
        name = r["built"]
        assert Path(name).name == name and name.startswith("STM32") and name not in result
        p = work / name
        assert sha(p / "hardware.toml") == r["hardware"] and sha(p / "system.toml") == r["system"]
        hw = tomllib.loads((p / "hardware.toml").read_text("utf8"))
        assert hw["mcu"] == name
        receipt, new = inspect(p, verifier, prior)
        assert r["status"] == "PASS" and r["elf"] == receipt["elf"] and r["binary"] == receipt["bin"]
        timer = new["time_enforcement"]
        assert timer["unit_counts"] == r["unit_counts"] and timer["irq"] == r["layout"][5][6]
        assert r["cpu_hz"] == r["tick"] * timer["unit_counts"]
        if not r["native"] or r["layout"][1] == "cortex-m0plus":
            assert timer["reset_port_binding"] == r["layout"][5]
            assert receipt["before"] == receipt["after"]
        else:
            assert "reset_port_binding" not in timer
        result[name] = receipt
    return result


def regression(path, verifier):
    old = json.loads((path/".ss/build/image.json").read_bytes())
    assert tomllib.loads((path/"hardware.toml").read_text("utf8"))["mcu"] == "STM32G474RCT6"
    try:
        guard.validate_layout(old, "bench_quota", "STM32G474RCT6")
    except ValueError as reason:
        assert str(reason) == "missing physical budget compare"
    else:
        raise AssertionError("expected the pre-fix quota rejection")
    result, new = inspect(path, verifier, None)
    guard.validate_layout(new, "bench_quota", "STM32G474RCT6")
    assert result["before"] != result["after"]
    return dict(result, mcu="STM32G474RCT6", case="bench_quota", old_guard="FAIL",
                new_guard="PASS", change="omit null reset_port_binding on native timer")


def main():
    p = ArgumentParser(description=__doc__)
    p.add_argument("--images", type=Path, required=True)
    p.add_argument("--ledger", type=Path, default=Path(__file__).with_name("protected-layouts.json"))
    p.add_argument("--verifier", type=Path, required=True)
    p.add_argument("--prior", type=Path, help="optionally repeat the old inspection too")
    p.add_argument("--pre-fix-quota", type=Path)
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    if not __debug__:
        raise SystemExit("enable Python assertions")
    assert not args.out or not args.out.exists()
    ledger = json.loads(args.ledger.read_bytes())
    verifier = args.verifier.resolve(strict=True)
    prior = args.prior.resolve(strict=True) if args.prior else None
    images = all_images(args.images.resolve(strict=True), ledger, verifier, prior)
    changed = sum(r["before"] != r["after"] for r in images.values())
    report = dict(schema=1, test=sha(Path(__file__)), ledger=sha(args.ledger), verifier=sha(verifier),
                  original_verifier=ledger["verifier"], repeated_original=bool(prior),
                  results=images, omitted_null=changed, physical="NOT RUN",
                  scope="Reinspection of existing images. No new firmware builds, timing or board claims.")
    if args.pre_fix_quota:
        report["quota"] = regression(args.pre_fix_quota.resolve(strict=True), verifier)
    print("PASS", len(images), "matching ELFs and binaries. Native reports with redundant null removed", changed)
    if args.out:
        with args.out.open("x", encoding="utf8", newline="\n") as stream:
            json.dump(report, stream, sort_keys=True, indent=2)
            stream.write("\n")


if __name__ == "__main__":
    main()
