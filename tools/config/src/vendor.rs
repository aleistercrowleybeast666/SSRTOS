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
    /// Empty retains the legacy direct extension. Explicit maps are keyed
    /// by physical instance, independent of the logical binding used by an app.
    #[serde(default, skip_serializing_if = "std::collections::BTreeMap::is_empty")]
    pub backends: std::collections::BTreeMap<String, VendorApi>,
    pub includes: Vec<String>,
    #[serde(default)]
    pub sources: Vec<String>,
}

fn issue(field: &str, text: &str) -> Diagnostic {
    error("SS223", format!("vendor.{field}"), text)
}

pub fn reference_path(name: &str) -> bool {
    let mut parts = name.split('/');
    let first = parts.next().unwrap_or_default();
    first.eq_ignore_ascii_case("cubemx")
        || first.eq_ignore_ascii_case("drivers")
            && parts
                .next()
                .is_some_and(|s| s.eq_ignore_ascii_case("stm32"))
}

fn family(part: &chip::Chip<'_>) -> Option<(&'static str, &'static str)> {
    chip::variant(part.mcu).map(|v| v.cmsis)
}

fn family_for<'a>(hw: &'a crate::Hardware) -> Option<(&'a str, &'a str)> {
    if let Some(v) = chip::variant(&hw.mcu) {
        return Some(v.cmsis);
    }
    hw.target
        .as_ref()
        .map(|t| (t.series.as_str(), t.cmsis_define.as_str()))
}

/// Non-system peripheral instance names accepted for flat Standard HAL/LL extensions.
/// System-owned controllers (RCC, NVIC, EXTI, DMA, FLASH, PWR, SysTick) remain forbidden.
pub fn extension_stem(name: &str) -> Option<&'static str> {
    const STEMS: &[&str] = &[
        "GPIO", "USART", "UART", "LPUART", "SPI", "I2C", "CAN", "FDCAN", "ADC", "DAC", "TIM",
        "LPTIM", "COMP", "OPAMP", "HRTIM", "RNG", "CRC", "CRYP", "HASH", "I2S", "SAI", "ETH",
        "DCMI", "LTDC", "DMA2D", "QUADSPI", "QSPI", "OCTOSPI", "OSPI", "XSPI", "FMC", "FSMC",
        "SDIO", "SDMMC", "RTC", "IWDG", "WWDG", "CORDIC", "FMAC", "USB", "PCD", "HCD",
    ];
    let stem = STEMS.iter().copied().find(|s| name.starts_with(s))?;
    let tail = &name[stem.len()..];
    let valid_tail = if stem == "GPIO" {
        tail.len() == 1 && matches!(tail.as_bytes()[0], b'A'..=b'K')
    } else {
        tail.is_empty()
            || ((1..=2).contains(&tail.len()) && tail.bytes().all(|b| b.is_ascii_digit()))
    };
    valid_tail.then_some(stem)
}

fn module_ip(module: &str) -> Option<&'static str> {
    Some(match module {
        "gpio" => "GPIO",
        "uart" | "usart" | "lpuart" => "USART",
        "spi" => "SPI",
        "i2c" => "I2C",
        "adc" => "ADC",
        "tim" => "TIM",
        "lptim" => "LPTIM",
        "dac" => "DAC",
        "can" => "CAN",
        "fdcan" => "FDCAN",
        "comp" => "COMP",
        "opamp" => "OPAMP",
        "hrtim" => "HRTIM",
        "rng" => "RNG",
        "crc" => "CRC",
        "cryp" => "CRYP",
        "hash" => "HASH",
        "i2s" => "I2S",
        "sai" => "SAI",
        "eth" => "ETH",
        "dcmi" => "DCMI",
        "ltdc" => "LTDC",
        "dma2d" => "DMA2D",
        "qspi" => "QUADSPI",
        "ospi" => "OCTOSPI",
        "xspi" => "XSPI",
        "nor" | "nand" | "sdram" | "sram" => "FMC",
        "sd" | "mmc" => "SDMMC",
        "rtc" => "RTC",
        "iwdg" => "IWDG",
        "wwdg" => "WWDG",
        "cordic" => "CORDIC",
        "fmac" => "FMAC",
        "pcd" | "hcd" => "USB",
        _ => return None,
    })
}

fn matches_module_ip(device: &str, ip: &str) -> bool {
    match ip {
        "USART" => crate::routing::uart(device) || device.starts_with("USART") || device.starts_with("UART") || device.starts_with("LPUART"),
        "QUADSPI" => device.starts_with("QUADSPI") || device.starts_with("QSPI"),
        "OCTOSPI" => device.starts_with("OCTOSPI") || device.starts_with("OSPI"),
        "FMC" => device.starts_with("FMC") || device.starts_with("FSMC"),
        "SDMMC" => device.starts_with("SDMMC") || device.starts_with("SDIO"),
        "USB" => device.starts_with("USB") || device.starts_with("PCD") || device.starts_with("HCD"),
        _ => device.starts_with(ip),
    }
}

impl Vendor {
    pub fn hal(&self) -> bool {
        matches!(self.api, VendorApi::Hal | VendorApi::HalLl)
    }
    pub fn ll(&self) -> bool {
        matches!(self.api, VendorApi::Ll | VendorApi::HalLl)
    }
    pub fn cpu_define(&self, part: &chip::Chip<'_>) -> Option<&'static str> {
        family(part).map(|(_, symbol)| symbol)
    }
    pub fn cpu_define_for<'a>(&self, hw: &'a crate::Hardware) -> Option<&'a str> {
        family_for(hw).map(|(_, symbol)| symbol)
    }
    pub fn family_name_for<'a>(&self, hw: &'a crate::Hardware) -> Option<&'a str> {
        family_for(hw).map(|(series, _)| series)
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
                || !(dir.starts_with("cubemx/Drivers/")
                    || dir == "cubemx/Core/Inc"
                    || dir.starts_with("drivers/stm32/"))
                || !seen.insert(dir.to_ascii_lowercase())
            {
                return Err(issue(
                    "includes",
                    "choose distinct include roots under drivers/stm32 or selected CubeMX components",
                ));
            }
        }
        for source in &self.sources {
            if !driver_path(source)
                || !(source.starts_with("cubemx/Drivers/") || source.starts_with("drivers/stm32/"))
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
            let ip = module.and_then(module_ip).ok_or_else(|| {
                issue(
                    "sources",
                    &format!("unsupported or system-owned component {name}"),
                )
            })?;
            if !peripherals.iter().any(|d| {
                matches_module_ip(d, ip)
                    && (self.backends.is_empty()
                        || matches!(self.backend(d), VendorApi::Hal)
                            == name.starts_with(&format!("{family}_hal_")))
            }) {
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
        if p.system.mode != Mode::Standard
            || k.mpu
            || k.enforce_permissions && self.backends.is_empty()
        {
            return Err(issue("owner","HAL/LL requires flat Standard. Legacy direct mode cannot mix with enforced permissions. Protected requires Native or a separately verified adapter"));
        }
        let Some(owner) = p.system.apps.iter().find(|a| {
            a.name == self.owner
                && (!self.backends.is_empty() || a.sources.iter().any(|s| s.ends_with(".c")))
        }) else {
            return Err(issue(
                "owner",
                "choose an existing application with a C translation unit",
            ));
        };
        if k.recovery
            || owner.recovery != crate::Recovery::Resume
            || owner.shell_control
            || p.system
                .apps
                .iter()
                .any(|a| a.supervises.iter().any(|peer| peer == &self.owner))
        {
            return Err(issue(
                "owner",
                "vendor HAL/LL owner cannot use automatic recovery, stop/restart policies, shell control or external supervision",
            ));
        }
        if self.hal() && (k.tick_hz == 0 || !1000u32.is_multiple_of(k.tick_hz) || k.tickless) {
            return Err(issue(
                "api",
                "HAL timebase requires a periodic tick frequency dividing 1000 Hz",
            ));
        }
        let chip = p.chip()?;
        if chip.cubemx_standard() && self.backends.is_empty() {
            return Err(issue("backends", "CubeMX Standard needs an explicit HAL or LL mapping per physical controller"));
        }
        let (family, _) =
            family_for(h).ok_or_else(|| issue("api", "no STM32 vendor adapter for target"))?;
        self.bridges(p)?;
        let available = hardware::database(&h.mcu);
        let mut names = BTreeSet::new();
        for logical in &self.devices {
            let physical = h.controller(logical);
            if chip.cubemx_standard() {
                if extension_stem(physical).is_none()
                    || !names.insert(physical)
                    || h.devices.iter().any(|d| d.name == physical)
                {
                    return Err(issue(
                        "devices",
                        "select unique non-system STM32 peripherals for CubeMX Standard HAL/LL direct extensions",
                    ));
                }
                continue;
            }
            if extensions_for(&chip).contains_key(physical) {
                if !self.backends.contains_key(physical)
                    || !names.insert(physical)
                    || h.devices.iter().any(|d| d.name == physical)
                {
                    return Err(issue("devices","pin-free timer extensions require an explicit HAL/LL selection and no native entry"));
                }
                continue;
            }
            let direct = h.devices.iter().any(|d| {
                d.name == physical
                    && (self.backends.contains_key(physical)
                        || d.settings.get("init").copied().unwrap_or(0) == 0)
                    && d.dma.is_none()
                    && d.irq.is_none()
            });
            if (!available.contains_key(physical)
                && !matches!(physical.as_bytes(), [b'G', b'P', b'I', b'O', b'A'..=b'K']))
                || !direct
                || !names.insert(physical)
                || ![
                    "GPIO", "USART", "UART", "LPUART", "SPI", "I2C", "ADC", "DAC", "TIM", "CAN",
                    "FDCAN",
                ]
                .iter()
                .any(|ip| physical.starts_with(ip))
            {
                return Err(issue(
                    "devices",
                    "select unique polling controllers without IRQ or DMA. Direct extensions require native init=0",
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

/// A platform-initialized polling instance. Only this owner's static thread
/// calls the vendor code. No kernel permission is issued for the same device.
#[derive(Debug, Serialize)]
pub struct Bridge {
    pub controller: String,
    pub device: usize,
    pub api: VendorApi,
    pub thread: usize,
    pub pins: u16,
    pub outputs: u16,
    pub bits: u32,
    pub direction: u32,
    /// Software-select ordinal, port index, pin index. Never accept a raw GPIO address.
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub selects: Vec<[u8; 3]>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub guard_cycles: Option<u32>,
}

fn managed_spi(
    p: &Project,
    d: &crate::Device,
    driver: &str,
) -> Result<(Vec<[u8; 3]>, Option<u32>), Diagnostic> {
    let value = |key: &str, default| d.settings.get(key).copied().unwrap_or(default);
    if value("data_bits", 8) != 8
        || value("hw_cs", 0) != 0
        || value("half_duplex", 0) != 0
        || ["io_swap","ti_mode","ss_idle","data_idle","nss_pulse","nss_high"].iter().any(|s|value(s,0)!=0)
        || d.settings.contains_key("keep_io")
        || d.settings.keys().any(|s| s.starts_with("cs"))
    {
        return Err(issue("devices","polling SPI bridge needs one full-duplex 8-bit format and software NSS. Use Native for per-select formats, hardware NSS, special timing, swap or half duplex"));
    }
    let mut selects = Vec::new();
    for pad in &d.pins {
        if let Some(cs) = p.hardware.pins.get(pad).and_then(|s| d.select_index(s)) {
            let (bank, pin) =
                hardware::pin_id(pad).ok_or_else(|| issue("devices", "bad SPI select pad"))?;
            selects.push([cs as u8, bank, pin]);
        }
    }
    selects.sort();
    if (value("no_cs", 0) == 1) != selects.is_empty()
        || selects
            .iter()
            .enumerate()
            .any(|(i, row)| usize::from(row[0]) != i)
    {
        return Err(issue(
            "devices",
            "select SPI CS then consecutive CS1..CS7 or choose no_cs=1",
        ));
    }
    // SPI v3 ES0392. Derive the guard from the actual kernel clock and divider.
    let guard = if driver == "h743" {
        let rates = p.rates()?;
        let hz = rates
            .peripheral_hz
            .get(&d.name)
            .copied()
            .filter(|&v| v != 0)
            .ok_or_else(|| issue("devices", "missing SPI frequency"))?;
        let cycles =
            (u64::from(rates.cpu_hz) * u64::from(value("divider", 16))).div_ceil(u64::from(hz));
        if !(1..=65535).contains(&cycles) {
            return Err(issue("devices", "invalid SPI guard interval"));
        }
        Some(cycles as u32)
    } else {
        None
    };
    Ok((selects, guard))
}

impl Vendor {
    pub fn family_name(&self, c: &chip::Chip<'_>) -> Option<&'static str> {
        family(c).map(|v| v.0)
    }
    pub fn backend(&self, name: &str) -> VendorApi {
        self.backends.get(name).copied().unwrap_or(self.api)
    }
    pub fn bridges(&self, p: &Project) -> Result<Vec<Bridge>, Diagnostic> {
        if self.backends.is_empty() {
            return Ok(vec![]);
        }
        let h = &p.hardware;
        let mut routes = vec![];
        let chip = p.chip()?;
        let family = chip.driver;
        let app = p
            .system
            .apps
            .iter()
            .find(|app| app.name == self.owner)
            .ok_or_else(|| issue("owner", "no owner"))?;
        let thread = p
            .system
            .apps
            .iter()
            .take_while(|a| a.name != self.owner)
            .map(|a| a.threads.len())
            .sum();
        let devices: BTreeSet<_> = self.devices.iter().map(|n| h.controller(n)).collect();
        if self.backends.len() != devices.len()
            || self.backends.keys().any(|k| !devices.contains(k.as_str()))
        {
            return Err(issue(
                "backends",
                "map every selected physical controller once, without aliases",
            ));
        }
        for (name, &api) in &self.backends {
            if !matches!(api,VendorApi::Hal if self.hal())
                && !matches!(api,VendorApi::Ll if self.ll())
            {
                return Err(issue(
                    "backends",
                    "choose one HAL or LL per physical controller, enabled by vendor.api",
                ));
            }
            if chip.cubemx_standard() {
                if p.system.kernel.recovery || app.threads.len() != 1 || !app.sources.iter().any(|s| s.ends_with(".c")) {
                    return Err(issue(
                        "owner",
                        "CubeMX Standard HAL/LL direct extension requires a C translation unit, one owner thread and no automatic recovery",
                    ));
                }
                continue;
            }
            if extensions_for(&chip).contains_key(name) {
                if p.system.kernel.recovery || app.threads.len() != 1 {
                    return Err(issue("devices","direct extension requires a single owner thread and explicit recovery outside the kernel"));
                }
                continue;
            }
            let Some((device, d)) = h.devices.iter().enumerate().find(|(_, d)| d.name == *name)
            else {
                return Err(issue("devices", "missing configured controller"));
            };
            if p.system
                .apps
                .iter()
                .flat_map(|a| &a.permissions)
                .any(|g| h.controller(&g.device) == name)
            {
                return Err(issue(
                    "devices",
                    "vendor bridge and native grants cannot own the same physical controller",
                ));
            }
            if d.settings.get("init") != Some(&1) {
                continue;
            }
            if app.threads.len() != 1 || p.system.kernel.recovery {
                return Err(issue("owner","a managed polling bridge needs one static owner thread and no automatic recovery"));
            }
            if d.dma.is_some()
                || d.irq.is_some()
                || d.burst()
                || d.line()
                || d.uart_rx_irq()
                || d.event_bus()
                || d.pins.is_empty()
            {
                return Err(issue(
                    "devices",
                    "managed vendor transfers require assigned pins, polling, no UART line mode, ISR or DMA",
                ));
            }
            let mut pins = 0;
            let mut outputs = 0;
            let gpio = name.starts_with("GPIO");
            let uart = crate::routing::uart(name);
            let spi = crate::routing::spi(name);
            let i2c = crate::routing::i2c(name);
            let mut selects = Vec::new();
            let mut guard_cycles = None;
            if gpio {
                for pad in &d.pins {
                    let (_, idx) = hardware::pin_id(pad)
                        .ok_or_else(|| issue("devices", "unknown GPIO pin"))?;
                    pins |= 1 << idx;
                    if h.pins.get(pad).is_some_and(|s| s == "GPIO_Output") {
                        outputs |= 1 << idx;
                    }
                }
                if d.settings
                    .keys()
                    .any(|s| matches!(s.as_str(), "rising" | "falling"))
                {
                    return Err(issue("devices", "GPIO bridge does not route EXTI"));
                }
            } else if uart {
                if d.settings.get("idle") == Some(&1) || d.settings.get("no_pads") == Some(&1) {
                    return Err(issue(
                        "devices",
                        "UART bridge does not own IDLE or internal loopback",
                    ));
                }
            } else if spi || i2c {
                if d.i2c_target() {
                    return Err(issue("devices","select Native for an I2C slave. The managed polling bridge is master-only"));
                }
                if d.settings.get("stepped") == Some(&1)
                    || d.settings.get("internal_test") == Some(&1)
                    || d.settings.get("bus_clear") == Some(&1)
                {
                    return Err(issue("devices","select Native for explicitly stepped requests, pin-free tests or bus recovery"));
                }
                if spi {
                    (selects, guard_cycles) = managed_spi(p, d, family)?;
                } else if d.settings.get("speed_hz").is_some_and(|&hz|hz > 400_000) {
                    return Err(issue("devices","select Native for I2C Fast-mode Plus filter and SYSCFG controls"));
                } else if (api != VendorApi::Hal && matches!(family, "f103" | "f407"))
                    || d.settings.get("address_bits").copied().unwrap_or(7) != 7
                {
                    return Err(issue(
                        "devices",
                        "polling I2C bridge needs 7-bit addresses. LL requires I2C v2",
                    ));
                }
            } else {
                return Err(issue("devices","no uniform adapter for this instance. Use an explicit inactive vendor extension or Native"));
            }
            let get = |k: &str, default: u32| d.settings.get(k).copied().unwrap_or(default);
            routes.push(Bridge {
                controller: name.clone(),
                api,
                device,
                thread,
                pins,
                outputs,
                bits: get("data_bits", 8),
                direction: get("direction", 3),
                selects,
                guard_cycles,
            });
        }
        Ok(routes)
    }
}

type Gates = std::collections::BTreeMap<String, [u32; 3]>;
pub fn extensions(driver: &str) -> &'static Gates {
    static GATES: std::sync::OnceLock<std::collections::BTreeMap<String, Gates>> =
        std::sync::OnceLock::new();
    static EMPTY: std::sync::OnceLock<Gates> = std::sync::OnceLock::new();
    GATES
        .get_or_init(|| {
            toml::from_str(include_str!("../../../platform/stm32/vendor.toml"))
                .expect("reviewed extension gate table")
        })
        .get(driver)
        .unwrap_or_else(|| EMPTY.get_or_init(Gates::new))
}
/// The RCC register family alone does not imply presence on the selected die.
pub fn extensions_for(c: &chip::Chip<'_>) -> Gates {
    let mut result = extensions(c.driver).clone();
    if let Some(row) = chip::variant(c.mcu) {
        for &name in row.omit {
            result.remove(name);
        }
    }
    result
}

impl Project {
    pub fn vendor_clocks(&self) -> bool {
        self.hardware.vendor.as_ref().is_some_and(|v| {
            self.chip()
                .is_ok_and(|c| v.backends.keys().any(|n| extensions_for(&c).contains_key(n)))
        })
    }
}

#[cfg(test)]
mod tests {
    use crate::{Project, Recovery};

    fn sample_vendor_project() -> Project {
        Project::parse(
            r#"
version = 1
mcu = "STM32F407VGT6"
package = "LQFP100"
board = "test"
cpu_hz = 16000000
flash_bytes = 1048576
ram_bytes = 131072

[pins]
PA0 = "GPIO_Input"

[[devices]]
name = "GPIOA"
pins = ["PA0"]
settings = { init = 0 }

[vendor]
api = "LL"
owner = "app"
devices = ["GPIOA"]
includes = ["drivers/stm32/inc"]
sources = []
"#,
            r#"
version = 1
name = "vendor_guard"
mode = "Standard"

[kernel]
tick_hz = 1000

[build]
opt = "s"

[[apps]]
name = "app"
sources = ["app.c"]
threads = [{ entry = "App_Run", priority = 1, stack_bytes = 1024 }]

[[apps]]
name = "watch"
sources = ["watch.c"]
threads = [{ entry = "Watch_Run", priority = 2, stack_bytes = 1024 }]
"#,
        )
        .unwrap()
    }

    #[test]
    fn vendor_owner_rejects_lifecycle_and_recovery_policies() {
        let base = sample_vendor_project();
        base.validate().unwrap();

        let mut p = base.clone();
        p.system.kernel.recovery = true;
        assert_eq!(p.validate().unwrap_err().code, "SS223");

        for policy in [Recovery::RestartJob, Recovery::RestartApp, Recovery::StopApp] {
            let mut p = base.clone();
            p.system.apps[0].recovery = policy;
            p.system.apps[0].restart_safe = true;
            assert_eq!(p.validate().unwrap_err().code, "SS223");
        }

        let mut p = base.clone();
        p.system.apps[0].shell_control = true;
        assert_eq!(p.validate().unwrap_err().code, "SS223");

        let mut p = base.clone();
        p.system.apps[1].supervises = vec!["app".into()];
        assert_eq!(p.validate().unwrap_err().code, "SS223");
    }
}
