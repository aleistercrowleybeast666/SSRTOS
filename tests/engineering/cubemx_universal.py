"""End-to-end verification of SSRTOS universal CubeMX Cortex-M Standard workflow.

Exercises real ARM cross-builds, independent post-link ELF verification (ss verify),
tamper rejection, IOC assessment/creation, and negative safety checks across all 23
CubeMX Cortex-M families (M0/M0+/M3/M4/M7-SP/M7-DP/M33/M55) and Cortex-A rejection.

Offline build and ELF verification only; physical board behavior remains UNKNOWN.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
CLI = Path(os.environ.get("SSRTOS_CLI", ROOT / "target/debug/ss.exe"))
DB = Path(os.environ.get("STM32CUBEMX_DB", r"D:\DevTools-System\STM32CubeMX\db\mcu"))


def run_ss(args, expect_ok=True):
    env = dict(os.environ, SSRTOS_SDK=str(ROOT), STM32CUBEMX_DB=str(DB))
    proc = subprocess.run(
        [str(CLI), *args, "--json"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    try:
        data = json.loads(proc.stdout)
    except Exception as exc:
        raise AssertionError(f"Non-JSON output for {args}: rc={proc.returncode} out={proc.stdout!r} err={proc.stderr!r}") from exc
    if expect_ok:
        assert proc.returncode == 0 and data.get("ok") is True, f"Expected OK for {args}, got {data}"
        return data["data"]
    assert proc.returncode != 0 or data.get("ok") is False, f"Expected FAIL for {args}, got {data}"
    return data


def test_full_catalog_sweep():
    sys.path.insert(0, str(ROOT / "tools/stm32"))
    import inventory
    import target

    rows = inventory.products(DB)
    orig = inventory.products
    inventory.products = lambda _db: rows
    try:
        ok_m = 0
        rej_a = 0
        for ref in sorted(rows):
            code = ref.replace("x", "6")
            res = target.resolve(DB, code)
            if res["supported_mcu"]:
                ok_m += 1
            else:
                assert res["tier"] == "unsupported_mpu", (ref, res)
                rej_a += 1
        assert ok_m == 2442, f"Expected 2442 Cortex-M parts, got {ok_m}"
        assert rej_a == 232, f"Expected 232 Cortex-A MPUs, got {rej_a}"
    finally:
        inventory.products = orig
    print(f"PASS CubeMX catalog sweep: {ok_m} Cortex-M MCUs resolved, {rej_a} Cortex-A MPUs rejected")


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

    # 2. Protected mode templates must be rejected on Tier B MCUs.
    err = run_ss(["new", str(tmp / "bad_prot"), "protected_app", "--mcu", "STM32L476RGT6", "--db", str(DB), "--shared-sdk"], expect_ok=False)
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
    print("PASS negative guards (Cortex-A rejection, Tier B Protected SS407, Tier A [target] override SS203)")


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
    assert info["protected"]["adapter"] is False
    assert info["protected"]["starter"]["status"] == "FAIL"
    assert info["pins"]["PA5"] == "GPIO_Output"

    proj = tmp / "ioc_l476"
    run_ss(["new", str(proj), "mixed", "--ioc", str(ioc), "--db", str(DB), "--shared-sdk"])
    run_ss(["build", str(proj)])
    ver = run_ss(["verify", str(proj)])
    assert ver["verification"]["status"] == "PASS"
    assert ver["image"] == "IMAGE_CONSISTENT"
    proj_assess = run_ss(["assess", str(proj)])
    assert proj_assess["tier"] == "cubemx_standard"
    assert proj_assess["artifact"]["status"] == "PASS"
    print("PASS Tier B IOC assess -> create (mixed C+Rust) -> build -> verify -> project assess (STM32L476RGT6)")


def tamper_elf_and_reject(proj):
    elf = proj / ".ss/build/firmware.elf"
    raw = bytearray(elf.read_bytes())
    # Flip a byte inside the first loadable vector word area (near end of file or .ss.config)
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
    # Representative MCUs covering ALL 23 CubeMX Cortex-M families & ALL 7 Cortex-M cores!
    matrix = [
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
        ("STM32WL55JCI6",  "minimal",    "cortex-m4",     "fpv4-sp-d16", 0x08000000, 0x20000000, False),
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
    for mcu, template, exp_cpu, exp_fpu, exp_flash, exp_ram, do_tamper in matrix:
        assess = run_ss(["assess", "--mcu", mcu, "--db", str(DB)])
        assert assess["tier"] == "cubemx_standard", (mcu, assess)
        assert assess["cpu"] == exp_cpu, (mcu, assess)
        assert assess["standard"]["adapter"] is True
        assert assess["protected"]["adapter"] is False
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
        # Ensure upgrading a Tier B project to Protected fails cleanly!
        sys_toml = proj / "system.toml"
        orig_sys = sys_toml.read_text(encoding="utf-8")
        sys_toml.write_text(orig_sys.replace('mode = "Standard"', 'mode = "Protected"'), encoding="utf-8")
        try:
            err = run_ss(["validate", str(proj)], expect_ok=False)
            assert "SS407" in json.dumps(err) or "SS401" in json.dumps(err)
        finally:
            sys_toml.write_text(orig_sys, encoding="utf-8")
        if do_tamper:
            tamper_elf_and_reject(proj)
        print(f"  OK {mcu:15s} ({exp_cpu:13s} fpu={str(exp_fpu):12s} tpl={template:10s}) flash={built['flash_programmed']:5d} B ram={built['ram_reserved']:5d} B")
    print(f"PASS all {len(matrix)} cross-family ARM builds, verifications, and tamper checks")


def main():
    assert DB.is_dir(), f"CubeMX DB not found at {DB}"
    test_full_catalog_sweep()
    with tempfile.TemporaryDirectory(prefix="ss-cubemx-univ-") as td:
        tmp = Path(td)
        test_negative_guards(tmp)
        test_tier_b_ioc_flow(tmp)
        test_cross_family_arm_builds(tmp)


if __name__ == "__main__":
    main()
