"""End-to-end verification of SSRTOS universal CubeMX Cortex-M Standard workflow.

Exercises real ARM cross-builds, independent post-link ELF verification (ss verify),
tamper rejection, IOC assessment/creation, and negative boundary checks across all
CubeMX Cortex-M families (M0/M0+/M3/M4/M7-SP/M7-DP/M33/M55) and Cortex-A rejection.

Offline build and ELF verification only; physical board behavior remains UNKNOWN.
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import tempfile

from tier_b_lab import DB, ROOT, evidence, inventory, run_ss, save
import target


def test_full_catalog_sweep(tmp):
    """Resolve each reference once and reparse its minimal configuration with Rust.

    RefName's lowercase x is a catalog pattern. Do not claim a populated order
    suffix, board, linked image or successful user application for this sweep.
    """
    catalog = run_ss(["catalog"])
    native = {p["mcu"] for p in catalog["profiles"] if p["mcu"].startswith("STM32")}
    rows = inventory.products(DB)
    native_ref = {inventory.lookup(rows, name)["part"]: name for name in native}
    assert len(native_ref) == len(native)
    by_family = defaultdict(Counter)
    counts = Counter()
    db = inventory.summary(DB, rows)
    total = hashlib.sha256()

    def describe(ref):
        r = rows[ref]
        family = r["family"]
        if ref in native_ref:
            code = native_ref[ref]
            f = tmp / (code+".ioc")
            with f.open("x", encoding="utf-8", newline="\n") as out:
                out.write("Mcu.CPN="+code+"\n")
                for k, field in [("Family", "family"), ("Package", "package"),
                                 ("Name", "group"), ("UserName", "part")]:
                    out.write("Mcu."+k+"="+r[field]+"\n")
            report = run_ss(["assess", str(f)])
            assert report["part"] == code and report["tier"] == "native_reviewed", (code, report)
            return family, "native", code
        res = target.resolve(DB, ref, catalog=rows)
        if not res["supported_mcu"]:
            assert res["tier"] == "unsupported_mpu" and family in ("STM32MP1", "STM32MP2")
            return family, "non_mcu", ref
        assert res["family"] == family and res["part"] == ref
        t = res["target"]
        if family in ("STM32H5", "STM32U3"):
            assert t["reset_clock_hz"] == {"STM32H5":64_000_000, "STM32U3":12_000_000}[family]
        if ref.startswith(("STM32H72", "STM32H73")):
            assert res["starter_ram_bytes"] == 128*1024
        project = tmp / ("meta_" + ref)
        project.mkdir()
        for leaf in ("system.toml", "blink.c"):
            (project/leaf).write_bytes((ROOT/"examples/minimal"/leaf).read_bytes())
        base = dict(version=1, mcu=ref, board="Metadata", package=r["package"], cpu_hz=t["reset_clock_hz"],
                    flash_bytes=min(128*1024, t["flash_max_bytes"]), ram_bytes=res["starter_ram_bytes"])
        def fields(xs):
            return "".join(k+" = "+json.dumps(v)+"\n" for k, v in xs.items())
        (project/"hardware.toml").write_text(fields(base)+"\n[target]\n"+fields(t), encoding="utf8")
        small = min(t["ram_max_bytes"], t["flash_max_bytes"]) < 4096
        checked = run_ss(["validate", str(project)], expect_ok=not small)
        if small:
            assert "SS203" in str(checked) and "SS203" in res["reason"]
        return family, "below_minimum" if small else "standard_config", t["profile_sha256"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        for family, kind, sample in pool.map(describe, sorted(rows)):
            counts[kind] += 1
            by_family[family][kind] += 1
            total.update((kind+" "+sample+"\n").encode())
    families = {f for f in by_family if not by_family[f]["non_mcu"]}
    assert len(native) == counts["native"] and sum(counts.values()) == len(rows)
    assert families == set(target.FAMILY_DEFAULTS), families ^ set(target.FAMILY_DEFAULTS)
    if db["version"] == "DB.6.0.150":
        assert len(rows) == 2674 and counts["non_mcu"] == 232 and len(families) == 25
    print("PASS CubeMX catalog + minimal configuration", len(rows), "rows across", len(families),
          "MCU families", dict(counts))
    return dict(counts=counts, groups=by_family, digest=total.hexdigest(),
                scope="RefName catalog; native IOC identity or generic minimal ss validate, no per-row link")


def test_negative_guards(tmp):
    # 1. Cortex-A MPUs must be explicitly recognized and rejected.
    for mpu in ("STM32MP157AAC3", "STM32MP257FAK3"):
        info = run_ss(["assess", "--mcu", mpu, "--db", str(DB)])
        assert info["recognized"] is True
        assert info["adapter"] is False
        assert info["tier"] == "unsupported_mpu"
        assert info["standard"]["adapter"] is False
        assert info["protected"]["adapter"] is False
        err = run_ss(["new", str(tmp / f"bad_{mpu}"), "minimal", "--mcu", mpu, "--db", str(DB), "--shared-sdk"], expect_ok=False)
        assert "Cortex-A" in json.dumps(err)

    # 2. A CPU with no approved MPU/compare contract must still fail.
    err = run_ss(["new", str(tmp / "bad_prot"), "protected_app", "--mcu", "STM32F103ZET6", "--db", str(DB), "--shared-sdk"], expect_ok=False)
    assert "SS407" in json.dumps(err)

    # 3. Tier A MCU must reject hardware.target overrides.
    tier_a = tmp / "tier_a_override"
    run_ss(["new", str(tier_a), "minimal", "--mcu", "STM32F407VET6", "--shared-sdk"])
    hw_path = tier_a / "hardware.toml"
    hw_path.write_text(
        hw_path.read_text(encoding="utf-8")
        + '\n[target]\nsource = "cubemx"\nfamily = "STM32F4"\nseries = "stm32f4xx"\n'
        + 'cmsis_define = "STM32F407xx"\ncpu = "cortex-m4"\nfpu = "fpv4-sp-d16"\n'
        + 'flash_base = 0x08000000\nflash_max_bytes = 524288\nram_base = 0x20000000\n'
        + 'ram_max_bytes = 131072\nirq_count = 82\nreset_clock_hz = 16000000\n',
        encoding="utf-8",
    )
    err = run_ss(["validate", str(tier_a)], expect_ok=False)
    assert "SS203" in json.dumps(err)
    print("PASS negative guards (Cortex-A rejection, no-port Protected SS407, Tier A [target] override SS203)")


def test_tier_b_ioc_flow(tmp):
    ioc = tmp / "l476.ioc"
    ioc.write_text(
        "\n".join([
            "Mcu.CPN=STM32L476RGT6",
            "Mcu.Family=STM32L4",
            "Mcu.Name=STM32L476R(C-E-G)Tx",
            "Mcu.Package=LQFP64",
            "Mcu.IP0=RCC",
            "Mcu.IP1=SYS",
            "Mcu.IP2=USART2",
            "Mcu.IPNb=3",
            "PA2.Signal=USART2_TX",
            "PA3.Signal=USART2_RX",
            "PA5.Signal=GPIO_Output",
        ]) + "\n",
        encoding="utf-8",
    )
    info = run_ss(["assess", str(ioc), "--db", str(DB)])
    assert info["tier"] == "cubemx_standard"
    assert info["adapter"] is True
    assert info["standard"]["starter"]["status"] == "PASS"
    assert info["standard"]["templates"]["rust_app"]["status"] == "PASS"
    assert info["standard"]["templates"]["mixed"]["status"] == "PASS"
    assert info["protected"]["adapter"] is True
    assert info["protected"]["starter"]["status"] == "PASS"
    assert info["protected"]["starter"]["tick_hz"] == 100
    assert info["budget_timer"] == ["TIM2", 28] and info["enabled"] == []
    assert info["pins"]["PA5"] == "GPIO_Output"

    proj = tmp / "ioc_l476"
    run_ss(["new", str(proj), "mixed", "--ioc", str(ioc), "--db", str(DB), "--shared-sdk"])
    built = run_ss(["build", str(proj)])
    ver = run_ss(["verify", str(proj)])
    assert ver["verification"]["status"] == "PASS"
    assert ver["image"] == "IMAGE_CONSISTENT"
    proj_assess = run_ss(["assess", str(proj)])
    assert proj_assess["tier"] == "cubemx_standard"
    assert proj_assess["artifact"]["status"] == "PASS"
    print("PASS Tier B IOC assess -> create (mixed C+Rust) -> build -> verify -> project assess (STM32L476RGT6)")
    return evidence(proj, built, ver)


def tamper_elf_and_reject(proj):
    elf = proj / ".ss/build/firmware.elf"
    raw = bytearray(elf.read_bytes())
    # Alter the embedded configuration digest and require rejection.
    needle = b"SSCFG01\x00"
    idx = raw.find(needle)
    assert idx > 0, f"SSCFG01 header not found in {elf}"
    tampered = bytearray(raw)
    tampered[idx + 12] ^= 0x55
    elf.write_bytes(tampered)
    try:
        err = run_ss(["verify", str(proj)], expect_ok=False)
        assert err.get("ok") is False
    finally:
        elf.write_bytes(raw)


def test_cross_family_arm_builds(tmp):
    # Select only non-native part references for the generic Standard path.
    matrix = [
        ("STM32C091RCT6",  "minimal",    "cortex-m0plus", None,          0x08000000, 0x20000000, False),
        ("STM32G474VEH6",  "minimal",    "cortex-m4",     "fpv4-sp-d16", 0x08000000, 0x20000000, False),
        ("STM32F328C8T6",  "minimal",    "cortex-m4",     "fpv4-sp-d16", 0x08000000, 0x20000000, False),
        ("STM32H7S3Z8T6",  "minimal",    "cortex-m7",     "fpv5-d16",    0x08000000, 0x24020000, False),
        ("STM32F030R8T6",  "minimal",    "cortex-m0",     None,          0x08000000, 0x20000000, False),
        ("STM32L073RZT6",  "minimal",    "cortex-m0plus", None,          0x08000000, 0x20000000, False),
        ("STM32U083RCT6",  "minimal",    "cortex-m0plus", None,          0x08000000, 0x20000000, False),
        ("STM32G0B1RET6",  "minimal",    "cortex-m0plus", None,          0x08000000, 0x20000000, False),
        ("STM32WB09KEV6",  "minimal",    "cortex-m0plus", None,          0x10040000, 0x20000000, False),
        ("STM32WL33KCV6",  "minimal",    "cortex-m0plus", None,          0x10040000, 0x20000000, False),
        ("STM32F103ZET6",  "minimal",    "cortex-m3",     None,          0x08000000, 0x20000000, False),
        ("STM32F207ZGT6",  "minimal",    "cortex-m3",     None,          0x08000000, 0x20000000, False),
        ("STM32L152RET6",  "minimal",    "cortex-m3",     None,          0x08000000, 0x20000000, False),
        ("STM32F303VET6",  "minimal",    "cortex-m4",     "fpv4-sp-d16", 0x08000000, 0x20000000, False),
        ("STM32F446RET6",  "components", "cortex-m4",     "fpv4-sp-d16", 0x08000000, 0x20000000, False),
        ("STM32L476RGT6",  "rust_app",   "cortex-m4",     "fpv4-sp-d16", 0x08000000, 0x20000000, True),
        ("STM32L4R5ZIT6",  "minimal",    "cortex-m4",     "fpv4-sp-d16", 0x08000000, 0x20000000, False),
        ("STM32WB55RGV6",  "minimal",    "cortex-m4",     "fpv4-sp-d16", 0x08000000, 0x20000000, False),
        ("STM32WL55JCI6",  "minimal",    "cortex-m4",     None, 0x08000000, 0x20000000, False),
        ("STM32F746ZGT6",  "minimal",    "cortex-m7",     "fpv5-sp-d16", 0x08000000, 0x20000000, True),
        ("STM32F767ZIT6",  "minimal",    "cortex-m7",     "fpv5-d16",    0x08000000, 0x20000000, False),
        ("STM32H723ZGT6",  "minimal",    "cortex-m7",     "fpv5-d16",    0x08000000, 0x24000000, False),
        ("STM32H747XIH6",  "minimal",    "cortex-m7",     "fpv5-d16",    0x08000000, 0x24000000, False),
        ("STM32H563ZIT6",  "minimal",    "cortex-m33",    "fpv5-sp-d16", 0x08000000, 0x20000000, True),
        ("STM32L552ZET6",  "minimal",    "cortex-m33",    "fpv5-sp-d16", 0x08000000, 0x20000000, False),
        ("STM32U375CET6",  "minimal",    "cortex-m33",    "fpv5-sp-d16", 0x08000000, 0x20000000, False),
        ("STM32U575ZIT6",  "minimal",    "cortex-m33",    "fpv5-sp-d16", 0x08000000, 0x20000000, False),
        ("STM32WBA52CGU6", "minimal",    "cortex-m33",    "fpv5-sp-d16", 0x08000000, 0x20000000, False),
        ("STM32N645A0H6Q", "minimal",    "cortex-m55",    "fpv5-sp-d16", 0x34000000, 0x34080000, True),
    ]
    results = []
    for mcu, template, exp_cpu, exp_fpu, exp_flash, exp_ram, do_tamper in matrix:
        assess = run_ss(["assess", "--mcu", mcu, "--db", str(DB)])
        assert assess["tier"] == "cubemx_standard", (mcu, assess)
        assert assess["cpu"] == exp_cpu, (mcu, assess)
        assert assess["standard"]["adapter"] is True
        approved = mcu in {"STM32G474VEH6", "STM32H7S3Z8T6", "STM32F207ZGT6", "STM32L152RET6",
                          "STM32F303VET6", "STM32F446RET6", "STM32L476RGT6", "STM32L4R5ZIT6",
                          "STM32WB55RGV6", "STM32F746ZGT6", "STM32F767ZIT6", "STM32H723ZGT6",
                          "STM32C091RCT6", "STM32U083RCT6", "STM32G0B1RET6", "STM32H563ZIT6",
                          "STM32L552ZET6", "STM32U375CET6", "STM32U575ZIT6", "STM32WBA52CGU6",
                          "STM32H747XIH6", "STM32WL55JCI6"}
        assert assess["protected"]["adapter"] is approved, (mcu, assess)
        assert assess["target"]["target"]["flash_base"] == exp_flash
        assert assess["target"]["target"]["ram_base"] == exp_ram

        proj = tmp / f"p_{mcu}"
        run_ss(["new", str(proj), template, "--mcu", mcu, "--db", str(DB), "--shared-sdk"])
        built = run_ss(["build", str(proj)])
        assert built["image"] == "IMAGE_CONSISTENT", (mcu, built)
        ver = run_ss(["verify", str(proj)])
        assert ver["verification"]["status"] == "PASS", (mcu, ver)
        assert ver["image"] == "IMAGE_CONSISTENT", (mcu, ver)
        img = json.loads((proj / ".ss/build/image.json").read_text(encoding="utf-8"))
        assert img["cpu"] == exp_cpu, (mcu, img)
        assert img["fpu"] == exp_fpu, (mcu, img)
        # A mode-only edit cannot supply permissions, windows, MPU, proofs or O0.
        sys_toml = proj / "system.toml"
        orig_sys = sys_toml.read_text(encoding="utf-8")
        sys_toml.write_text(orig_sys.replace('mode = "Standard"', 'mode = "Protected"'), encoding="utf-8")
        try:
            err = run_ss(["validate", str(proj)], expect_ok=False)
            assert ("SS401" if approved else "SS407") in json.dumps(err), (mcu, err)
        finally:
            sys_toml.write_text(orig_sys, encoding="utf-8")
        if do_tamper:
            tamper_elf_and_reject(proj)
        results.append(dict(evidence(proj, built, ver), template=template,
                            protected_adapter=approved, mode_only_rejected=True, mutation_rejected=do_tamper))
        print(f"  OK {mcu:15s} ({exp_cpu:13s} fpu={str(exp_fpu):12s} tpl={template:10s}) flash={built['flash_programmed']:5d} B ram={built['ram_reserved']:5d} B")
    print(f"PASS all {len(matrix)} cross-family ARM builds, verifications, and tamper checks")
    assert {row["family"] for row in results} == set(target.FAMILY_DEFAULTS)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="ss-cubemx-univ-") as td:
        tmp = Path(td)
        summary = test_full_catalog_sweep(tmp)
        test_negative_guards(tmp)
        mixed = test_tier_b_ioc_flow(tmp)
        results = test_cross_family_arm_builds(tmp)
    save(args.out, __file__, dict(catalog=summary, ioc=mixed, results=results))


if __name__ == "__main__":
    main()
