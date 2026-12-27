//! Nonzero application bases must never change the SKU or admit an oversized image.
use ss_config::{chip, Project};

fn boot() -> Project {
    Project::parse(
        r#"version=1
mcu="STM32G474RET6"
package="LQFP64"
board="loader"
cpu_hz=16000000
flash_offset_bytes=32768
flash_bytes=229376
ram_bytes=98304"#,
        include_str!("../../../examples/minimal/system.toml"),
    )
    .unwrap()
}

#[test]
fn loader_uses_a_subrange_and_leaves_the_catalogue_alone() {
    let p = boot();
    let c = p.chip().unwrap();
    assert_eq!(c.memory(false, p.hardware.ram_bank).flash, 0x0800_8000);
    assert_eq!(c.flash_bytes, 512 * 1024 - 32768);
    assert_eq!(c.flash + p.hardware.flash_bytes, 0x0804_0000);
    let pristine = chip::profile("STM32G474RET6").unwrap();
    assert_eq!(pristine.flash, 0x0800_0000);
    let mut default = p.clone();
    default.hardware.flash_offset_bytes = None;
    default.validate().unwrap();
    assert_eq!(default.chip().unwrap().flash, pristine.flash);
    assert!(!toml::to_string(&default.hardware)
        .unwrap()
        .contains("flash_offset_bytes"));
}

#[test]
fn loader_rejects_bad_windows_and_incompatible_targets() {
    for (base, len) in [
        (0, 4096),
        (1, 4096),
        (2048, 4096),
        (32768, 2048),
        (32768, 512 * 1024),
        (u32::MAX - 4095, 8192),
        (4096, u32::MAX - 4095),
    ] {
        let mut p = boot();
        p.hardware.flash_offset_bytes = Some(base);
        p.hardware.flash_bytes = len;
        assert_eq!(p.validate().unwrap_err().field, "flash_offset_bytes");
    }
    let mut p = boot();
    p.hardware.flash_bytes = 512 * 1024 - 32768;
    p.validate().unwrap();
    for change in 0..4 {
        let mut q = p.clone();
        match change {
            0 => q.system.mode = ss_config::Mode::Protected,
            1 => q.system.kernel.mpu = true,
            2 => q.hardware.mcu = "STM32G474RCT6".into(),
            _ => q
                .hardware
                .devices
                .push(toml::from_str("name='FLASH'").unwrap()),
        }
        assert_eq!(q.validate().unwrap_err().field, "flash_offset_bytes");
    }
}

#[test]
fn libm_is_explicit_and_never_enters_isolated_images() {
    let mut p = boot();
    p.hardware.flash_offset_bytes = None;
    assert!(!toml::to_string(&p.system).unwrap().contains("libm"));
    p.system.build.libm = true;
    p.validate().unwrap();
    for case in 0..3 {
        let mut q = p.clone();
        match case {
            0 => q.system.mode = ss_config::Mode::Protected,
            1 => q.system.kernel.mpu = true,
            _ => q.system.kernel.recovery = true,
        }
        assert_eq!(q.validate().unwrap_err().field, "build.libm");
    }
}
