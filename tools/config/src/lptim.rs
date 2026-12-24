//! Bounded internal low-power timers. NVIC and RCC ownership are exclusive.
use crate::{Device, Project};
pub fn instance(name: &str) -> bool {
    matches!(name, "LPTIM1" | "LPTIM2" | "LPTIM3" | "LPTIM4" | "LPTIM5")
}
pub(crate) fn words(d: &Device, driver: &str, hz: u32) -> Result<[u32; 6], &'static str> {
    let div = d.settings.get("prescaler").copied().unwrap_or(1);
    let count = d.settings.get("counts").copied().unwrap_or(0);
    let hw = crate::routing::instance(driver, &d.name).ok_or("unsupported low-power timer")?;
    if !div.is_power_of_two()
        || div > 128
        || hz == 0
        || d.irq != Some(hw.irq.into())
        || !d.pins.is_empty()
        || d.settings.contains_key("counts") && !(2..=65536).contains(&count)
    {
        return Err("LPTIM needs its IRQ, no pads, power-of-two prescaler 1..128 and optional counts 2..65536");
    }
    let sleep = match driver {
        "g071" => hw.enable + 0x10,
        "g474" => hw.enable + 0x20,
        "h743" => hw.enable + 0x28,
        _ => return Err("no LPTIM sleep clock gate installed"),
    };
    Ok([hz, div, sleep, 0, count, 0])
}
impl Project {
    pub fn has_lptim(&self) -> bool {
        self.hardware
            .devices
            .iter()
            .any(|d| instance(&d.name) && d.settings.get("init") == Some(&1))
    }
    pub fn lp_vectors(&self) -> Vec<[u8; 3]> {
        let Some(chip) = crate::chip::profile(&self.hardware.mcu) else {
            return vec![];
        };
        let mut index = 0;
        let mut ports = vec![];
        for (device, d) in self.hardware.devices.iter().enumerate() {
            if d.routed(chip.driver) {
                if instance(&d.name) {
                    if let Some(hw) = crate::routing::instance(chip.driver, &d.name) {
                        ports.push([device as u8, index, hw.irq])
                    }
                }
                index += 1;
            }
        }
        ports
    }
}
