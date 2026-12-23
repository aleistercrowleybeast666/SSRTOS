//! LSI or 32.768 kHz LSE. The source is chosen in the clock plan only.
use crate::{clock::Rates, Device, Project, Right};
impl Project {
    pub fn rtc_enabled(&self) -> bool {
        self.hardware
            .devices
            .iter()
            .any(|d| d.name == "RTC" && d.settings.get("init") == Some(&1))
    }
    pub fn rtc_word(&self, d: &Device, r: &Rates, driver: &str) -> Result<u32, &'static str> {
        if d.irq.is_some() || !d.pins.is_empty() || !self.system.kernel.enforce_permissions {
            return Err("RTC needs permissions and no direct IRQ or pin assignments");
        }
        let hz = r
            .driver_hz("RTC", driver)
            .ok_or("select RTC = LSI or LSE under clock.options.kernels")?;
        if !matches!(hz, 32000 | 32768 | 40000) || hz == 40000 && driver != "f103" {
            return Err("unsupported RTC input rate");
        }
        let writable = d.settings.get("allow_set").copied().unwrap_or(0);
        if writable > 1 {
            return Err("RTC allow_set must be 0 or 1");
        }
        if writable == 1 {
            let writer = self
                .system
                .apps
                .iter()
                .flat_map(|a| &a.permissions)
                .any(|g| {
                    self.hardware.controller(&g.device) == "RTC"
                        && g.first == 0
                        && g.last == 0
                        && g.exclusive
                        && g.rights.contains(&Right::Write)
                });
            if !writer || self.system.kernel.tickless || self.system.kernel.tick_hz == 0 {
                return Err(
                    "RTC setting requires periodic ticks and an explicit exclusive write grant",
                );
            }
        }
        Ok(hz | writable << 31)
    }
}
