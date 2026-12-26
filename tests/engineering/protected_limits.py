"""Exercise all rejected STM32 starter classes and two real 32 KiB link boundaries."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
import tomllib

from tier_b_lab import ROOT, run_ss, save, sha


def rejection_matrix(folder, rows):
    counts = Counter()
    for row in rows:
        c = row["classification"]
        if c["protected_possible"]:
            continue
        name = row["part"]
        assert c["current_board"] == "UNKNOWN" and not c["historical_reference"]
        assert not c["protected_template"] and c["blocker"]
        tiny = c["key"] == "unavailable"
        assert tiny == (not c["standard_possible"])
        expected = "SS203" if tiny else "SS015" if row["native"] else "SS407"
        templates = ["protected_app", "protected_small"]
        if tiny:
            templates.append("minimal")
        for template in templates:
            dest = folder / name
            reply = run_ss(["new", dest, template, "--mcu", name, "--shared-sdk"], False)
            assert reply["code"] == expected and not dest.exists(), (name, template, reply["code"])
            counts[c["blocker"], template, expected] += 1
    print("PASS", sum(counts.values()), "rejected cleanly, no fallback or project created")
    return [dict(reason=k[0], template=k[1], code=k[2], count=n) for k, n in sorted(counts.items())]


def link_boundary(folder, mcu):
    # Use the accepted 64 KiB starter, then constrain the *same* source and
    # package to a 32 KiB part. Exercise normal project validation and linker.
    larger = mcu[:-3] + "8T6"
    dest = folder / mcu
    run_ss(["new", dest, "protected_small", "--mcu", larger, "--shared-sdk"])
    hw = dest / "hardware.toml"
    base = tomllib.loads(hw.read_text("utf8"))
    assert base["flash_bytes"] == 65536 and base["mcu"] == larger
    hw.write_text(hw.read_text("utf8").replace(larger, mcu).replace(
        "flash_bytes = 65536", "flash_bytes = 32768"), encoding="utf8", newline="\n")
    assert tomllib.loads(hw.read_text("utf8")) == dict(base, mcu=mcu, flash_bytes=32768)
    assessed = run_ss(["assess", dest])
    assert assessed["classification"]["blocker"] == "protected_image_overflow"
    assert assessed["protected"]["configuration"] == "PASS" and assessed["artifact"]["status"] != "PASS"
    reply = run_ss(["build", dest], False)
    diagnostic = reply["diagnostic"]
    assert reply["code"] == diagnostic["code"] == "SS503"
    assert diagnostic["field"] == "flash_bytes" and "kernel flash overlaps application" in diagnostic["message"]
    layout = diagnostic["layout"]
    assert layout["flash_limit"] == layout["flash_nominal"] == 32768 and layout["mcu"] == mcu
    assert layout["application_flash"] == 4096 and layout["kernel_flash"] == 28672
    assert run_ss(["assess", dest])["artifact"]["status"] != "PASS"
    print("PASS", mcu, "nominal capacity, real link rejected", diagnostic["code"])
    return dict(mcu=mcu, starter_from=larger, configuration="PASS", build="FAIL",
                code=diagnostic["code"], field=diagnostic["field"], layout=layout,
                hardware=sha(hw), system=sha(dest / "system.toml"))


def main():
    p = ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    assert not args.out or not args.out.exists()
    modes = run_ss(["stm32", "modes"])
    with TemporaryDirectory(dir=ROOT / "target") as temp:
        checks = rejection_matrix(Path(temp), modes["matches"])
        links = [link_boundary(Path(temp), m) for m in ("STM32G071C6T6", "STM32G431C6T6")]
    save(args.out, __file__, dict(totals=modes["totals"], rejected=checks, links=links,
         boundary="Expected failures at starter creation or link. Static configuration alone cannot establish fit."))


if __name__ == "__main__":
    main()
