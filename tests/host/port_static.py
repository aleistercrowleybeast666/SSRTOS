"""Deliberate port defects in a disposable source subset. No target execution."""
import argparse
from contextlib import contextmanager
import importlib.util
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from port_static import Violation, abi, cross, digest, paths, source, timer, types

SPEC = importlib.util.spec_from_file_location("checker", ROOT / "scripts/check-port-sources.py")
checker = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(checker)


@contextmanager
def change(root, name, before, after):
    path = root / name
    saved = path.read_bytes()
    data = saved.decode("utf-8").replace("\r\n", "\n")
    assert data.count(before) == 1, (name, before, data.count(before))
    path.write_text(data.replace(before, after), encoding="utf-8", newline="\n")
    try:
        yield
    finally:
        path.write_bytes(saved)


def reject(fn, label, *args):
    try:
        fn(*args)
    except Violation as error:
        assert label in str(error), (label, str(error))
        return
    raise AssertionError(f"accepted defect: {label}")


def statuses(root):
    result = checker.report(root, False)
    assert result["status"] == "PASS", result
    assert result["hardware_status"] == "UNKNOWN" and result["lean_execution"] == "N/A"
    assert result["checks"]["cross"]["status"] == "N/A"
    with patch.object(cross, "available", return_value=False):
        missing = checker.report(root, True)
        assert missing["status"] == "UNKNOWN" and missing["checks"]["cross"]["status"] == "UNKNOWN"
    with patch.object(source, "Trees", side_effect=ImportError):
        missing = checker.report(root, False)
        assert missing["status"] == "UNKNOWN" and missing["checks"]["rust"]["status"] == "UNKNOWN"
    with patch.object(types.shutil, "which", return_value=None):
        missing = checker.report(root, False, True)
        assert missing["status"] == "UNKNOWN" and missing["checks"]["thumbv7m-none-eabi"]["status"] == "UNKNOWN"
    with patch.object(checker, "digest", side_effect=["initial", "different"]):
        stale = checker.report(root, False)
        assert stale["status"] == "FAIL" and stale["checks"]["identity"]["status"] == "FAIL"


def static_cases(root):
    runtime = "arch/arm/runtime.rs"
    chip = "tools/config/src/chip.rs"
    budget = "platform/stm32/src/budget.rs"
    build = "tools/cli/src/build.rs"
    cases = [
        (source.transactions, runtime, "ss_adc_step, ss_lptim, ss_iflash, ss_usb, ss_rtc, ss_can_tx))]", "ss_adc_step, ss_iflash, ss_usb, ss_rtc, ss_can_tx))]", "cancellation gate"),
        (source.transactions, runtime, "ss_adc_step, ss_lptim, ss_iflash, ss_usb, ss_rtc, ss_can_tx))]", "ss_adc_step, ss_usb, ss_rtc, ss_can_tx))]", "cancellation gate"),
        (source.transactions, runtime, "ss_adc_step, ss_lptim, ss_iflash, ss_usb, ss_rtc, ss_can_tx))]", "ss_adc_step, ss_rtc, ss_can_tx))]", "cancellation gate"),
        (source.transactions, runtime, "ss_adc_step, ss_lptim, ss_iflash, ss_usb, ss_rtc, ss_can_tx))]",
         "ss_adc_step, ss_can_tx))]", "cancellation gate"),
        (source.transactions, "arch/arm/apps.rs", "ss_adc_step, ss_lptim, ss_iflash, ss_usb, ss_rtc, ss_can_tx, ss_exti, ss_own_can, ss_own_tim, ss_own_dac, ss_line)))]",
         "ss_adc_step, ss_can_tx, ss_exti, ss_own_can, ss_own_tim, ss_own_dac, ss_line)))]", "cancellation gate"),
        (source.transactions, "arch/arm/apps.rs", "ss_own_can, ss_own_tim, ss_own_dac, ss_line)))]",
         "ss_own_can, ss_own_tim, ss_line)))]", "cancellation gate"),
        (source.transactions, "arch/arm/apps.rs", "ss_own_dac, ss_line)))]", "ss_own_dac)))]", "cancellation gate"),
        (source.boundary, "Cargo.toml", 'ss-core = { path = "core" }', 'ss-core = { path = "arch/arm" }', "path"),
        (source.boundary, "kernel/Cargo.toml", "ss-core.workspace = true", "ss-arm.workspace = true", "dependency"),
        (source.boundary, "core/src/lib.rs", "#![no_std]", "#![no_std]\nuse ss_stm32 as hw;", "target-specific"),
        (source.boundary, "kernel/src/time.rs", '"meter.rs"', '"../../arch/arm/io.rs"', "redirection"),
        (source.boundary, "kernel/src/lib.rs", "#![forbid(unsafe_code)]", "#![allow(unsafe_code)]", "crate policy"),
        # Scope the mutation to the F407 profile. The Tier B test fixture also uses 82 IRQs.
        (source.profiles, chip, "ram_bytes: 131_072,\n    irq_count: 82,",
         "ram_bytes: 131_072,\n    irq_count: 81,", "STM32F407VET6.irq_count"),
        (source.profiles, chip, 'mcu: "STM32G474RCT6",\n        flash_bytes: 256 * 1024,',
         'mcu: "STM32G474RCT6",\n        flash_bytes: 512 * 1024,', "STM32G474RCT6.flash_bytes"),
        (source.profiles, chip, 'base.protected && row.budget_timer != 0', 'base.protected', "budget timer"),
        (source.profiles, chip, 'if self.protected && self.irq_count > 50', 'if self.irq_count > 50', "TIM5"),
        (source.profiles, chip, '=> Some(("TIM2", 28))', '=> Some(("TIM2", 29))', "TIM2"),
        (source.profiles, "tools/config/src/chip/variants.rs", 'budget_timer:2,cmsis:("stm32g4xx","STM32G471xx"),tied:&[],layout:None,mcu:"STM32G471CCU6"',
         'budget_timer:5,cmsis:("stm32g4xx","STM32G471xx"),tied:&[],layout:None,mcu:"STM32G471CCU6"', "wrong budget timer"),
        (source.profiles, "tools/cli/src/gen/selection.rs", '"budget-tim2"', '"budget-tim5"', "TIM2 platform"),
        (source.profiles, chip, '=> Some(("TIM5", 50))', '=> Some(("TIM5", 49))', "TIM5"),
        (source.profiles, "tools/config/src/validate.rs", "d.name == name || d.irq == Some(irq)",
         "d.name == name && d.irq == Some(irq)", "missing Protected guard"),
        (source.build_flags, build, '"-DSS_CYCLE_BUDGET"', '"-DSS_UNRESERVED"', "SS_CYCLE_BUDGET"),
        (source.build_flags, build, 'format!("-DSS_IRQ_COUNT={}", chip.irq_count)',
         'format!("-DSS_IRQ_COUNT={}", chip.irq_count - 1)', "assembly IRQ count"),
        (source.exports, runtime, "type Restore = u64;", "type Restore = u32;", "Restore must carry"),
        (source.exports, runtime, "fn ss_arch_svc(psp: usize, exc: u32)", "fn ss_arch_svc(psp: u64, exc: u32)",
         "AAPCS32 signature"),
        (source.exports, "arch/arm/frame.rs", "software: 100,", "software: 96,", "frame sizes"),
        (source.dispatch, runtime, "let op = read(psp + 16);", "let op = read(psp + 12); // read(psp + 16)", "read(psp+16)"),
        (source.dispatch, runtime, "if !rt.saved[rt.actual].check(psp, exc)", "if rt.saved[rt.actual].check(psp, exc)",
         "frame guard"),
        (source.dispatch, runtime, "126 | 155 =>", "126 | 249 =>", "routing mismatch"),
        (source.dispatch, "arch/arm/driver.rs", "b, read(frame + 8), read(frame + 12)", "b, read(frame + 12), read(frame + 8)", "storage-only SVC"),
        (source.dispatch, "arch/arm/driver/media.rs", "ss_card_wide) as u16) << 9", "ss_card_wide) as u16) << 7", "storage policy bit"),
        (source.dispatch, "arch/arm/driver/media.rs", "device_info.mask != CARD_POLICY", "device_info.mask == CARD_POLICY", "storage leaf"),
        (source.dispatch, "arch/arm/driver/media.rs", "#[cfg(ss_card_wide)]\n    let card = card.four_bit()", "let card = card", "wide card adapter"),
        (source.dispatch, "arch/arm/driver/media.rs", "ss_card2_wide) as u16) << 9", "ss_card2_wide) as u16) << 7", "SDMMC2 policy"),
        (source.dispatch, "arch/arm/driver/media.rs", "H743Second, Io, Window2", "H743, Io, Window2", "SDMMC2 policy"),
        (source.dispatch, "arch/arm/driver/media.rs", "Some(LINES2.0.get()", "Some(LINES.0.get()", "SDMMC2 policy"),
        (source.dispatch, "arch/arm/driver/media.rs", "storage.card2, m", "storage.card, m", "SDMMC2 policy"),
        (source.dispatch, "arch/arm/driver/media.rs", "self.card2.revoke", "self.card.revoke", "SDMMC2 policy"),
        (source.dispatch, "arch/arm/driver/media.rs", "if op == 155", "if op == 156", "storage leaf"),
        (source.dispatch, "arch/arm/driver/media.rs", "p < ctx.user_sp", "p > ctx.user_sp", "storage leaf"),
        (source.dispatch, runtime, "150..=153 =>", "150..=152 =>", "routing mismatch"),
        (source.dispatch, runtime, "self.port_call(frame, op, a, b)", "self.mpu_call(frame, op, a, b)", "SVC route"),
        (source.dispatch, runtime, "66 => return Err(SsResult::Unsupported)", "66 => return Ok(0)", "physical meter"),
        (source.build_flags, build, "-DSS_BUDGET_IRQ={irq}", "-DSS_BUDGET_IRQ=50", "budget IRQ"),
        (timer.check, "arch/arm/quota.rs", "Meter::new(BUDGET_COUNTS)", "Meter::new(TICK_CYCLES)", "timer counts"),
        (timer.check, "arch/arm/quota.rs", "due(stamp(), BUDGET_COUNTS)", "due(stamp(), TICK_CYCLES)", "missing or reordered"),
        (timer.check, "platform/stm32/src/silicon.rs", "pub const RCC: u32 = 0x40023800;",
         "pub const RCC: u32 = 0x40023804;", "TIM5 clock/reset bank drift"),
        (timer.check, "platform/stm32/src/h743.rs", "silicon::h743 as chip", "silicon::f407 as chip", "wrong silicon module"),
        (source.dispatch, runtime, "156..=161 =>", "156..=160 =>", "routing mismatch"),
        (timer.check, budget, "1 << 28;", "1 << 29;", "TIM2 IRQ"),
        (timer.check, budget, "0x4000_0000;", "0x4000_0400;", "TIM2 BASE"),
        (timer.check, budget, "0xe000_e400 + 28", "0xe000_e400 + 29", "TIM2 IPR"),
        (timer.check, budget, "1 << 0;", "1 << 1;", "TIM2 GATE"),
        (timer.check, budget, "0xe000_e200;", "0xe000_e204;", "TIM2 ISPR"),
        (timer.check, budget, "1 << (50 - 32)", "1 << (49 - 32)", "TIM5 IRQ"),
        (timer.check, budget, "io.write(BASE + 0x20, 0);", "io.write(BASE + 0x20, 1);", "TIM5 output"),
        (timer.check, budget, "wrapping_sub(start) >= grant", "wrapping_sub(start) > grant", "exactly at arming"),
        (timer.check, budget, "io.write(DIER, CC1);", "io.write(DIER, CC1 | 0x200);", "TIM5 arm sequence"),
        (timer.check, "arch/arm/quota.rs", "const CLOCK: Clock = Clock::H743;",
         "const CLOCK: Clock = Clock::F407;", "clock selector"),
        (timer.check, runtime, "write(0xe000_ed1c, 0x4000_0000);", "write(0xe000_ed1c, 0x8000_0000);", "missing or reordered"),
    ]
    for fn, path, before, after, reason in cases:
        with change(root, path, before, after):
            reject(fn, reason, source.Trees(root))
    with change(root, "arch/arm/media.S", "r12, #155", "r12, #156"):
        reject(abi.check, "optional media veneer", root)
    with change(root, "arch/arm/syscalls.S", "ss_call 66\n", "ss_call 65\n"):
        reject(abi.check, "ss_call 66", root)
    with change(root, "sdk/c/include/ss_kernel.h", "ss_kernel_thread_meter(", "wrong_meter("):
        reject(abi.check, "missing C declarations", root)
    with change(root, "core/src/lib.rs", "#![no_std]", "#![no_std]\n// use ss_stm32 as hw;"):
        source.boundary(source.Trees(root))
    print("PASS", len(cases) + 3, "source defects rejected; comments ignored")


def type_cases(root):
    with change(root, "kernel/src/lib.rs", "mod scheduler;", "mod scheduler;\npub const WRONG: u32 = false;"):
        assert source.Trees(root).syntax()["rust_files"] > 0
        reject(types.check, "E0308", root, "thumbv7m-none-eabi")
    with change(root, "arch/arm/Cargo.toml", "ss-core.workspace = true", "ss-stm32.workspace = true"):
        reject(types.check, "dependency drift", root, "thumbv7em-none-eabihf")
    print("PASS type error in syntactically valid Rust and unexpected ARM dependency rejected")


def cross_cases(root):
    entry = "arch/arm/entry.S"
    cases = [
        (entry, ".word ss_budget_irq", ".word ss_arch_irq", "vector target"),
        (entry, "beq bad_stack", "bne bad_stack", "PendSV_Handler"),
        (entry, "    mov lr, r1\n", "    mov lr, r0\n", "restore"),
        (entry, "vstmdbeq r0!, {s16-s31}", "vstmdbeq r0!, {s17-s31}", "PendSV_Handler"),
        (entry, ".space 128,0", ".space 128,1", "FP register reset"),
        (entry, "cbz r1, .Lfill_return", "cbz r1, .Lfill_block", "ss_arch_fill_blocks"),
        (entry, "mov r5, r2\n.Lfill_block:", "mov r5, r1\n.Lfill_block:", "ss_arch_fill_blocks"),
        (entry, ".Lfill_block:\n    stmia r0!, {r2-r5}", ".Lfill_block:\n    stmia r0!, {r2-r4}",
         "ss_arch_fill_blocks"),
        (entry, "subs r1, #1\n    bne .Lfill_block", "subs r1, #2\n    bne .Lfill_block",
         "ss_arch_fill_blocks"),
        (entry, "bne .Lfill_block", "beq .Lfill_block", "ss_arch_fill_blocks"),
        (entry, "pop {r4,r5}\n.Lfill_return:", "pop {r3,r4}\n.Lfill_return:", "ss_arch_fill_blocks"),
        (entry, "measure_entry 3", "measure_entry 2", "ss_budget_irq"),
        ("arch/arm/syscalls.S", "svc #1", "svc #0", "Thumb veneer"),
        ("arch/arm/link.ld.in", "__stacks_end <= __msp_floor", "1", "MSP/stack overlap"),
    ]
    for path, before, after, reason in cases:
        with change(root, path, before, after):
            reject(cross.fixture, reason, root, "STM32H743ZIT6", True, True)
    assert cross.fixture(root,"STM32G491RCT6",True,True)["compare_irq"]==28
    with change(root,entry,".word ss_budget_irq",".word ss_arch_irq"):
        reject(cross.fixture,"vector target",root,"STM32G491RCT6",True)
    reject(cross.fixture, "no Protected adapter", root, "STM32F103C8T6", True)
    assert cross.fixture(root, "STM32F103C8T6") == cross.fixture(root, "STM32F103C8T6")
    print("PASS", len(cases), "assembly/link defects, alternate TIM2 vector drift and F103 Protected rejected; repeatable F103 fixture")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cross", action="store_true")
    parser.add_argument("--rust", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="SSRTOS port audit ") as tmp:
        root = Path(tmp)
        for name in paths(ROOT):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, root / name)
        baseline = digest(root)
        assert baseline == digest(ROOT)
        statuses(root)
        static_cases(root)
        if args.rust:
            type_cases(root)
        if args.cross:
            cross_cases(root)
        assert digest(root) == baseline == digest(ROOT)
        print("PASS offline status, missing dependency and source identity controls")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("assertions required")
    main()
