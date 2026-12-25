//! Explain *limits* before a link. Never infer free space, change the user's
//! image extent or infer that other flash sectors may be overwritten.
use crate::Project;
use serde::Serialize;
use serde_json::json;

#[derive(Serialize)]
pub(super) struct Layout {
    pub(super) mcu: String,
    flash_nominal: u32,
    flash_limit: u32,
    ram_limit: u32,
    application_flash: u32,
    application_ram: u32,
    padding_flash: u32,
    padding_ram: u32,
    kernel_flash: u32,
    kernel_ram: u32,
    exception_stack: u32,
    frame_ram: u32,
    frame_sram4: u32,
}

pub(super) fn limits(p: &Project, sim: bool) -> Option<Layout> {
    let c = p.chip().ok()?;
    if !c.cpu.starts_with("cortex-m") || !p.system.kernel.mpu {
        return None;
    }
    let hw = &p.hardware;
    let base = c.memory(sim, hw.ram_bank);
    let parts = p.partitions_for(sim).ok()?;
    let last = parts.last()?;
    let application_flash = parts
        .iter()
        .try_fold(0u32, |n, a| n.checked_add(a.flash_bytes))?;
    let application_ram = parts
        .iter()
        .try_fold(0u32, |n, a| n.checked_add(a.ram_bytes))?;
    let frame = p.frame_plan().ok()?;
    let kernel_flash = last.flash.checked_sub(base.flash)?;
    let ram = last.ram.checked_sub(base.ram)?;
    Some(Layout {
        mcu: hw.mcu.clone(),
        flash_nominal: c.flash_bytes,
        flash_limit: hw.flash_bytes,
        ram_limit: hw.ram_bytes,
        application_flash,
        application_ram,
        padding_flash: hw
            .flash_bytes
            .checked_sub(kernel_flash)?
            .checked_sub(application_flash)?,
        padding_ram: hw
            .ram_bytes
            .checked_sub(ram)?
            .checked_sub(application_ram)?,
        kernel_flash,
        kernel_ram: ram.checked_sub(p.exception_stack_bytes())?,
        exception_stack: p.exception_stack_bytes(),
        frame_ram: frame.main_bytes,
        frame_sram4: frame.d3_bytes,
    })
}

pub(super) fn link_failure(p: &Project, sim: bool, failure: &mut crate::source::CompilerFailure) {
    let flash = failure.detail.contains("kernel flash overlaps application");
    if (!flash
        && !failure
            .detail
            .contains("kernel RAM or interrupt stack overflow"))
        || failure.location.is_some()
    {
        return;
    }
    let Some(b) = limits(p, sim) else { return };
    let (field, reason) = if flash {
        ("flash_bytes",format!(
            "kernel flash overlaps application. hardware.toml flash_bytes={} B, application partitions {} B, alignment gaps {} B, kernel flash limit {} B. Check the boot layout, reserved sectors and device before editing flash_bytes. Alternatively remove unused drivers or review application partitions in system.toml.",
            b.flash_limit,b.application_flash,b.padding_flash,b.kernel_flash))
    } else {
        ("ram_bytes",format!(
            "kernel RAM or interrupt stack overflow. hardware.toml ram_bytes={} B, application partitions {} B, alignment gaps {} B, exception stack {} B, kernel data limit {} B including {} B long-frame buffers. Check the RAM bank and static buffers.",
            b.ram_limit,b.application_ram,b.padding_ram,b.exception_stack,b.kernel_ram,b.frame_ram))
    };
    failure.detail.push_str("\nSS503 ");
    failure.detail.push_str(&reason);
    failure.location = Some(
        json!({"file":"hardware.toml","field":field,"code":"SS503","message":reason,"layout":b}),
    );
}

#[cfg(test)]
mod tests {
    use super::*;
    fn example() -> Project {
        Project::parse(
            include_str!("../../../examples/protected_app/hardware.toml"),
            include_str!("../../../examples/protected_app/system.toml"),
        )
        .unwrap()
    }
    #[test]
    fn aligned_and_padded_limits_match_the_linker() {
        let mut p = example();
        for sim in [false, true] {
            let b = limits(&p, sim).unwrap();
            assert_eq!(
                (b.kernel_flash, b.kernel_ram, b.padding_flash, b.padding_ram),
                (114688, 98304, 0, 0)
            );
        }
        p.hardware.flash_bytes -= 2048;
        p.hardware.ram_bytes -= 1024;
        let b = limits(&p, false).unwrap();
        assert_eq!(
            (b.kernel_flash, b.kernel_ram, b.padding_flash, b.padding_ram),
            (98304, 81920, 14336, 15360)
        );
        p.system.kernel.mpu = false;
        assert!(limits(&p, false).is_none());
    }
    #[test]
    fn failure_retains_original_text_and_never_widens_the_layout() {
        let p = example();
        for (line, field) in [
            ("kernel flash overlaps application", "flash_bytes"),
            ("kernel RAM or interrupt stack overflow", "ram_bytes"),
            ("other", ""),
        ] {
            let mut failure =
                crate::source::compiler_failure(std::path::Path::new("."), &p, line.to_string());
            link_failure(&p, false, &mut failure);
            assert!(failure.detail.starts_with(line));
            if field.is_empty() {
                assert!(failure.location.is_none())
            } else {
                assert_eq!(failure.location.unwrap()["field"], field)
            }
        }
        assert_eq!(p.hardware.flash_bytes, 131072);
    }
}
