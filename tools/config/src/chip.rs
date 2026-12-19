//! Explicit reference profiles. Capacities describe a contiguous usable
//! region, not every memory domain advertised for a device family.
use crate::{Hardware, Serialize};

#[derive(Debug, Clone, Copy, Serialize)]
pub struct Chip {
    pub mcu: &'static str,
    pub package: &'static str,
    pub cpu: &'static str,
    pub target: &'static str,
    pub clock_hz: u32,
    pub flash: u32,
    pub flash_bytes: u32,
    pub ram: u32,
    pub ram_bytes: u32,
    pub irq_count: u16,
    pub fpu: Option<&'static str>,
    pub mpu: bool,
    pub protected_dev: bool,
    pub simulation: Option<&'static str>,
    pub simulation_scope: &'static str,
    pub driver: &'static str,
}

pub const PROFILES: &[Chip] = &[Chip {
    mcu: "STM32F407VGT6",
    package: "LQFP100",
    cpu: "cortex-m4",
    target: "thumbv7em-none-eabihf",
    clock_hz: 16_000_000,
    flash: 0x0800_0000,
    flash_bytes: 1_048_576,
    ram: 0x2000_0000,
    ram_bytes: 131_072,
    irq_count: 82,
    fpu: Some("fpv4-sp-d16"),
    mpu: true,
    protected_dev: true,
    simulation: Some("netduinoplus2"),
    simulation_scope: "STM32F405 Cortex-M4F proxy, no board or timing validation",
    driver: "f407",
}];
pub fn profile(name: &str) -> Option<&'static Chip> {
    PROFILES.iter().find(|c| c.mcu == name)
}
impl Chip {
    pub fn reference(&self, board: &str) -> Hardware {
        Hardware {
            version: 1,
            mcu: self.mcu.into(),
            package: self.package.into(),
            board: board.into(),
            cpu_hz: self.clock_hz,
            flash_bytes: self.flash_bytes,
            ram_bytes: self.ram_bytes,
            pins: Default::default(),
            devices: vec![],
            external: Default::default(),
        }
    }
}
