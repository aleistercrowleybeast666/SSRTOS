//! Whole-MCU supervision. Applications cannot starve the privileged heartbeat in Protected.
use crate::{clock::Rates, Device, Mode, Project, Right};
use serde::Serialize;

#[derive(Serialize)]
pub struct Supervision {
    name: String,
    nominal_clock_hz: u32,
    prescaler: u32,
    reload: u32,
    window: Option<u32>,
    nominal_period_us: u64,
    nominal_window_us: u64,
    refresh: &'static str,
    parameter: u32,
}

pub(crate) fn advanced(driver: &str) -> bool {
    matches!(driver, "h743" | "g474" | "c031" | "c071" | "g071")
}
pub fn device(name: &str) -> bool {
    matches!(name, "IWDG" | "WWDG")
}
pub fn setting(name: &str, key: &str) -> bool {
    device(name) && matches!(key, "prescaler" | "manual" | "reload")
        || name == "WWDG" && key == "window"
}
impl Project {
    pub fn watchdogs(&self) -> bool {
        self.hardware
            .devices
            .iter()
            .any(|d| device(&d.name) && d.settings.get("init") == Some(&1))
    }
    pub fn supervision(&self) -> Result<Vec<Supervision>, crate::Diagnostic> {
        let rates = self.rates()?;
        let family = self.chip()?.driver;
        self.hardware
            .devices
            .iter()
            .filter(|d| device(&d.name) && d.settings.get("init") == Some(&1))
            .map(|d| {
                self.supervise(d, &rates, family).map_err(|msg| {
                    crate::validate::error("SS208", format!("devices.{}", d.name), msg)
                })
            })
            .collect()
    }
    pub(crate) fn watchdog_word(
        &self,
        d: &Device,
        r: &Rates,
        driver: &str,
    ) -> Result<u32, &'static str> {
        Ok(self.supervise(d, r, driver)?.parameter)
    }
    fn supervise(&self, d: &Device, r: &Rates, driver: &str) -> Result<Supervision, &'static str> {
        let get = |k: &str, v| d.settings.get(k).copied().unwrap_or(v);
        let windowed = d.name == "WWDG";
        let advanced = advanced(driver);
        let manual = get("manual", 0);
        let k = &self.system.kernel;
        if d.irq.is_some()
            || !d.pins.is_empty()
            || k.tickless
            || k.tick_hz == 0
            || !k.enforce_permissions
            || manual > 1
        {
            return Err(
                "watchdogs require periodic ticks, permissions, no pins or IRQ and manual=0/1",
            );
        }
        if manual == 1 {
            if self.system.mode == Mode::Protected {
                return Err("Protected reserves watchdog refresh to platform tick supervision");
            }
            if !self
                .system
                .apps
                .iter()
                .flat_map(|a| &a.permissions)
                .any(|g| {
                    self.hardware.controller(&g.device) == d.name
                        && g.first == 0
                        && g.last == 0
                        && g.exclusive
                        && g.rights.contains(&Right::Write)
                })
            {
                return Err("manual watchdog needs an explicit exclusive write grant");
            }
        }
        let prescaler = get(
            "prescaler",
            if windowed {
                if advanced {
                    64
                } else {
                    8
                }
            } else {
                32
            },
        );
        let reload = get("reload", if windowed { 127 } else { 999 });
        let window = get("window", if windowed { 104 } else { 0 });
        let parameter =
            ss_stm32::watchdog::pack(windowed, advanced, manual == 1, prescaler, reload, window)
                .map_err(|_| "invalid watchdog prescaler, reload or window")?;
        let hz = if windowed {
            r.apb1_hz
        } else {
            crate::clock::profile(driver)
                .ok_or("unknown LSI clock")?
                .oscillators["LSI"]
        };
        let cycle = u64::from(prescaler) * if windowed { 4096 } else { 1 };
        let duration = cycle * u64::from(if windowed { reload - 63 } else { reload + 1 });
        // Skip both boundary values when refreshing WWDG. Reserve two nominal
        // tick opportunities. This is a configuration check, not a latency proof.
        let slot = if windowed {
            cycle * u64::from(window - 65)
        } else {
            duration
        };
        if manual == 0 && slot * u64::from(k.tick_hz) < 2 * u64::from(hz) {
            return Err("watchdog window too short for two nominal tick opportunities");
        }
        Ok(Supervision {
            name: d.name.clone(),
            nominal_clock_hz: hz,
            prescaler,
            reload,
            window: windowed.then_some(window),
            parameter,
            nominal_period_us: duration * 1_000_000 / u64::from(hz),
            nominal_window_us: slot * 1_000_000 / u64::from(hz),
            refresh: if manual == 0 {
                "platform_tick"
            } else {
                "application"
            },
        })
    }
}
