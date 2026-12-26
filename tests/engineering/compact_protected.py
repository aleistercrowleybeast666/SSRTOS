"""Inspect the small reset layouts without changing an existing build or using a probe."""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import re
import subprocess
import tomllib

from tier_b_lab import ROOT, run_ss, save, sha
from protected_ports import check_stacks

# name: physical contiguous bank in KiB, app RAM, user stack including guard, guard
CASES = {"STM32C071C8T6": (24, 4096, 2048, 256), "STM32C071RBT6": (24, 4096, 2048, 256),
         "STM32G411C8T6": (22, 2048, 1536, 32), "STM32F373CBT6": (24, 4096, 2048, 32)}


def inspect(p, temp):
    name = p.name
    kib, app_bytes, stack, guard = CASES[name]
    verified = run_ss(["verify", p])
    assert verified["verification"]["status"] == "PASS" and verified["mode"] == "Protected"
    out = p/".ss/build"
    image = json.loads((out/"image.json").read_bytes())
    lean = json.loads((out/"report.json").read_bytes())["lean"]
    raw = (p/"system.toml").read_text("utf8")
    cfg = tomllib.loads(raw)
    hw = tomllib.loads((p/"hardware.toml").read_text("utf8"))
    assert hw["mcu"] == name and hw["ram_bytes"] == kib * 1024
    assert cfg["build"]["opt"] == "0" and cfg["build"]["lto"] is False
    assert cfg["apps"][0]["ram_bytes"] == app_bytes
    assert cfg["apps"][0]["threads"][0]["stack_bytes"] == stack
    [available] = check_stacks(image, lean, cfg, guard)
    ram = image["ram"]
    assert ram["capacity"] == kib * 1024 and ram["application_partitions"] == app_bytes
    nm = subprocess.check_output(["arm-none-eabi-nm","--defined-only",out/"firmware.elf"], text=True)
    def symbol(key):
        [value] = re.findall(r"(?m)^([a-fA-F0-9]+) \S " + key + "$", nm)
        return int(value,16)
    base = 0x20000000
    assert symbol("__msp_top") == base + 20*1024
    assert symbol("__msp_floor") == base + 4*1024
    assert symbol("__msp_floor") - symbol("__stacks_end") == ram["kernel_headroom"] > 0
    text = (out/"Evidence.lean").read_text("utf8")
    assert f"{base+20*1024} ≤ {base+20*1024}" in text
    assert "theorem cfgMpuStack0" in text and lean["theorems"] == verified["lean_theorems"] > 0
    if guard == 256:
        assert f"ctxRestorable false {base+kib*1024-stack} {base+kib*1024} psp 256 pad" in text
    # Enlarge only the application beyond the checked floor, in a fresh copy.
    draft = temp/("negative-"+name)
    run_ss(["new",draft,"protected_small","--mcu",name,"--shared-sdk"])
    source = draft/"system.toml"
    original = source.read_text("utf8")
    assert original.count(f"ram_bytes = {app_bytes}") == 1
    source.write_text(original.replace(f"ram_bytes = {app_bytes}",f"ram_bytes = {2*app_bytes}"),"utf8",newline="\n")
    assert run_ss(["validate",draft],expect_ok=False)["code"] == "SS405"
    print("PASS", name, image["flash"]["programmed_bytes"], ram["loaded_or_reserved"], available)
    return dict(mcu=name, status="PASS", flash=image["flash"]["programmed_bytes"], ram=ram["loaded_or_reserved"],
                msp=ram["msp"], kernel_free=ram["kernel_headroom"], app_ram=app_bytes,
                stack=stack, guard=guard, context=stack-available-guard, user_capacity=available,
                enlarged_rejected="SS405", checks=verified["lean_theorems"],
                elf=sha(out/"firmware.elf"), binary=sha(out/"firmware.bin"), proof=sha(out/"Evidence.lean"),
                hardware=sha(p/"hardware.toml"), system=sha(p/"system.toml"))


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--existing", type=Path, help="verify pilot builds under this directory")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    rows = []
    with TemporaryDirectory(dir=ROOT/"target") as d:
        temp = Path(d)
        for name in CASES:
            project = (args.existing or temp).resolve()/name
            if not args.existing:
                run_ss(["new",project,"protected_small","--mcu",name,"--shared-sdk"])
                run_ss(["build",project])
            rows.append(inspect(project,temp))
        neg = run_ss(["new",temp/"below","protected_small","--mcu","STM32F373C8T6","--shared-sdk"],
                     expect_ok=False)
        assert neg["code"] == "SS407"
    save(args.out, __file__, dict(results=rows, rejected={"STM32F373C8T6":"SS407"},
         stack_check=sha(Path(__file__).with_name("protected_ports.py")),
         boundary="Configured capacity after guard and frame. User stack high-water marks remain unknown."))


if __name__ == "__main__":
    main()
