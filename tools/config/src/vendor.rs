//! Explicit, opt-in selection of trusted STM32 polling components.
//! The CubeMX directory never becomes a recursive compiler input.
use crate::{chip, driver_path, hardware, validate::error, Diagnostic, Mode, Project};
use schemars::JsonSchema;
use serde::{Deserialize, Serialize};
use std::collections::BTreeSet;

#[derive(Debug, Clone, Copy, Serialize, Deserialize, JsonSchema, PartialEq, Eq)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum VendorApi {
    Hal,
    Ll,
    HalLl,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Vendor {
    pub api: VendorApi,
    pub owner: String,
    pub devices: Vec<String>,
    pub includes: Vec<String>,
    #[serde(default)]
    pub sources: Vec<String>,
}

fn issue(field: &str, text: &str) -> Diagnostic {
    error("SS223", format!("vendor.{field}"), text)
}

pub fn reference_path(name: &str) -> bool {
    name.split('/')
        .next()
        .is_some_and(|s| s.eq_ignore_ascii_case("cubemx"))
}

fn family(part: &chip::Chip) -> Option<(&'static str, &'static str)> {
    Some(match part.driver {
        "f103" => ("stm32f1xx", "STM32F103xB"),
        "f407" if part.mcu.starts_with("STM32F405") => ("stm32f4xx", "STM32F405xx"),
        "f407" => ("stm32f4xx", "STM32F407xx"),
        "g474" => ("stm32g4xx", "STM32G474xx"),
        "h743" => ("stm32h7xx", "STM32H743xx"),
        _ => return None,
    })
}

impl Vendor {
    pub fn hal(&self) -> bool {
        matches!(self.api, VendorApi::Hal | VendorApi::HalLl)
    }
    pub fn ll(&self) -> bool {
        matches!(self.api, VendorApi::Ll | VendorApi::HalLl)
    }
    pub fn cpu_define(&self, part: &chip::Chip) -> Option<&'static str> {
        family(part).map(|(_, symbol)| symbol)
    }

    fn paths(&self, family: &str, peripherals: &BTreeSet<&str>) -> Result<(), Diagnostic> {
        let mut seen = BTreeSet::new();
        if self.includes.is_empty() || self.includes.len() > 16 || self.sources.len() > 32 {
            return Err(issue(
                "includes",
                "select 1..16 explicit include directories and at most 32 sources",
            ));
        }
        for dir in &self.includes {
            if !driver_path(dir)
                || !(dir.starts_with("cubemx/Drivers/") || dir == "cubemx/Core/Inc")
                || !seen.insert(dir.to_ascii_lowercase())
            {
                return Err(issue(
                    "includes",
                    "use distinct directories in cubemx/Drivers or cubemx/Core/Inc",
                ));
            }
        }
        for source in &self.sources {
            if !driver_path(source)
                || !source.starts_with("cubemx/Drivers/")
                || !seen.insert(source.to_ascii_lowercase())
            {
                return Err(issue(
                    "sources",
                    "only explicit, distinct STM32 driver C sources are accepted",
                ));
            }
            // Keep startup, system, RCC, NVIC, DMA, time base and interrupt
            // vectors under the reviewed SSRTOS platform adapter.
            let name = source.rsplit('/').next().unwrap_or_default();
            let module = name
                .strip_prefix(family)
                .and_then(|n| n.strip_suffix(".c"))
                .and_then(|n| {
                    n.strip_prefix("_hal_")
                        .filter(|_| self.hal())
                        .or_else(|| n.strip_prefix("_ll_").filter(|_| self.ll()))
                })
                .map(|n| n.strip_suffix("_ex").unwrap_or(n));
            let ip = match module {
                Some("gpio") => "GPIO",
                Some("uart" | "usart") => "USART",
                Some("spi") => "SPI",
                Some("i2c") => "I2C",
                Some("adc") => "ADC",
                Some("dac") => "DAC",
                Some("can") => "CAN",
                Some("fdcan") => "FDCAN",
                _ => {
                    return Err(issue(
                        "sources",
                        &format!("unsupported or system-owned component {name}"),
                    ))
                }
            };
            if !peripherals.iter().any(|d| d.starts_with(ip)) {
                return Err(issue(
                    "devices",
                    &format!("{name} requires an explicit {ip} device"),
                ));
            }
        }
        Ok(())
    }

    pub fn validate(&self, p: &Project) -> Result<(), Diagnostic> {
        let h = &p.hardware;
        let k = &p.system.kernel;
        if p.system.mode != Mode::Standard || k.mpu || k.enforce_permissions {
            return Err(issue("owner","direct HAL/LL requires Standard without MPU or enforced permissions; use SSRTOS device grants otherwise"));
        }
        if !p
            .system
            .apps
            .iter()
            .any(|a| a.name == self.owner && a.sources.iter().any(|s| s.ends_with(".c")))
        {
            return Err(issue(
                "owner",
                "choose an existing application with a C translation unit",
            ));
        }
        if self.hal() && (k.tick_hz == 0 || !1000u32.is_multiple_of(k.tick_hz) || k.tickless) {
            return Err(issue(
                "api",
                "HAL timebase requires a periodic tick frequency dividing 1000 Hz",
            ));
        }
        let (family, _) =
            family(p.chip()?).ok_or_else(|| issue("api", "no STM32 vendor adapter for target"))?;
        let available = hardware::database(&h.mcu);
        let mut names = BTreeSet::new();
        for logical in &self.devices {
            let physical = h.controller(logical);
            let direct = h.devices.iter().any(|d| {
                d.name == physical
                    && d.settings.get("init").copied().unwrap_or(0) == 0
                    && d.dma.is_none()
                    && d.irq.is_none()
            });
            if (!available.contains_key(physical) && !physical.starts_with("GPIO"))
                || !direct
                || !names.insert(physical)
                || !["GPIO", "USART", "SPI", "I2C", "ADC", "DAC", "CAN", "FDCAN"]
                    .iter()
                    .any(|ip| physical.starts_with(ip))
            {
                return Err(issue(
                    "devices",
                    "select unique, native-inactive polling devices without IRQ or DMA ownership",
                ));
            }
        }
        if names.is_empty() {
            return Err(issue("devices", "empty vendor ownership"));
        }
        self.paths(family, &names)
    }
}

impl Project {
    pub fn vendor(&self, app: &str) -> Option<&Vendor> {
        self.hardware.vendor.as_ref().filter(|v| v.owner == app)
    }

    pub fn build_sources<'a>(
        &'a self,
        app: &'a crate::Application,
    ) -> impl Iterator<Item = &'a String> {
        app.sources.iter().chain(
            self.vendor(&app.name)
                .into_iter()
                .flat_map(|v| v.sources.iter()),
        )
    }
}
