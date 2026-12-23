//! Static clock tree. All arithmetic is exact and checked before code generation.
//! Only the host compiles the frequency solver and register tables.
use crate::{chip::Chip, validate::error, Diagnostic, Hardware, Mode, Project};
use schemars::JsonSchema;
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
mod plan;
pub use plan::Plan;

#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize, Deserialize, JsonSchema)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum Source {
    Hsi,
    Hse,
    PllHsi,
    PllHse,
}

impl Source {
    pub fn name(self) -> &'static str {
        match self {
            Self::Hsi => "HSI",
            Self::Hse => "HSE",
            Self::PllHsi => "PLL_HSI",
            Self::PllHse => "PLL_HSE",
        }
    }
    fn external(self) -> bool {
        matches!(self, Self::Hse | Self::PllHse)
    }
    fn multiplied(self) -> bool {
        matches!(self, Self::PllHsi | Self::PllHse)
    }
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Pll {
    pub m: u32,
    pub n: u32,
    /// PLLP on F4/H7, PLLR on G4. PLLQ is not a selectable device source.
    pub div: u32,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Clock {
    pub source: Source,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub hse_hz: Option<u32>,
    #[serde(default)]
    pub bypass: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub pll: Option<Pll>,
    pub ahb_div: u32,
    pub apb1_div: u32,
    pub apb2_div: u32,
    pub voltage_scale: u8,
    pub flash_wait_states: u8,
}

#[derive(Debug, Clone, Serialize)]
pub struct Rates {
    pub source: &'static str,
    pub input_hz: u32,
    pub sys_hz: u32,
    pub cpu_hz: u32,
    pub systick_hz: u32,
    pub ahb_hz: u32,
    pub apb1_hz: u32,
    pub apb2_hz: u32,
    pub tim_apb1_hz: u32,
    pub tim_apb2_hz: u32,
    pub budget_hz: Option<u32>,
    pub peripheral_hz: BTreeMap<String, u32>,
    pub flash_wait_states: Option<u8>,
    pub voltage_scale: Option<u8>,
}

type Result<T> = std::result::Result<T, Diagnostic>;

fn issue(field: &str, msg: &str) -> Diagnostic {
    error("SS221", format!("clock.{field}"), msg)
}

fn divide(value: u32, divisor: u32, field: &str) -> Result<u32> {
    if divisor == 0 || !value.is_multiple_of(divisor) || value == 0 {
        Err(issue(
            field,
            "requires positive, integral frequencies in Hz",
        ))
    } else {
        Ok(value / divisor)
    }
}
fn apb(hclk: u32, prescaler: u32, key: &str) -> Result<(u32, u32)> {
    if !matches!(prescaler, 1 | 2 | 4 | 8 | 16) {
        return Err(issue(key, "expected divisor 1, 2, 4, 8 or 16"));
    }
    let pclk = divide(hclk, prescaler, key)?;
    Ok((pclk, if prescaler == 1 { pclk } else { pclk * 2 }))
}

fn multiplier(driver: &str, input: u32, p: Pll) -> Result<u32> {
    let reference = divide(input, p.m, "pll.m")?;
    let vco = reference
        .checked_mul(p.n)
        .ok_or_else(|| issue("pll.n", "VCO overflow"))?;
    let even = matches!(p.div, 2 | 4 | 6 | 8);
    let mhz = 1_000_000;
    let ok = match driver {
        "f407" => {
            (2..=63).contains(&p.m)
                && (mhz..=2 * mhz).contains(&reference)
                && (192..=432).contains(&p.n)
                && (192 * mhz..=432 * mhz).contains(&vco)
                && even
        }
        "g474" => {
            p.m <= 16
                && (3 * mhz..=16 * mhz).contains(&reference)
                && (8..=127).contains(&p.n)
                && (96 * mhz..=344 * mhz).contains(&vco)
                && even
        }
        "h743" => {
            p.m <= 63
                && (2 * mhz..=16 * mhz).contains(&reference)
                && (4..=512).contains(&p.n)
                && (192 * mhz..=800 * mhz).contains(&vco)
                && (2..=128).contains(&p.div)
                && p.div.is_multiple_of(2)
        }
        _ => false,
    };
    if !ok {
        return Err(issue(
            "pll",
            "unsupported PLL reference, VCO or output division for this family",
        ));
    }
    divide(vco, p.div, "pll.div")
}

/// Voltage scale, highest supported latency and maximum HCLK increment per wait state.
pub(crate) fn power_limits(driver: &str) -> Option<(u32, u32, u32)> {
    match driver {
        "f407" => Some((1, 7, 20_000_000)),
        "g474" => Some((1, 4, 30_000_000)),
        "h743" => Some((3, 7, 45_000_000)),
        _ => None,
    }
}

impl Clock {
    fn input(&self, h: &Hardware, c: &Chip) -> Result<u32> {
        if self.source.external() != self.hse_hz.is_some()
            || (self.bypass && !self.source.external())
        {
            return Err(issue(
                "hse_hz",
                "declare an external source only when using HSE",
            ));
        }
        if self.source.multiplied() != self.pll.is_some() {
            return Err(issue(
                "pll",
                "PLL parameters must agree with the clock source",
            ));
        }
        if let Some(hz) = self.hse_hz {
            let max = if c.driver == "f407" {
                26_000_000
            } else {
                48_000_000
            };
            if !(4_000_000..=max).contains(&hz) {
                return Err(issue("hse_hz", "outside supported board oscillator range"));
            }
            let pads = if c.driver == "g474" {
                ["PF0", "PF1"]
            } else {
                ["PH0", "PH1"]
            };
            if pads.iter().any(|name| h.pins.contains_key(*name)) {
                return Err(issue(
                    "hse_hz",
                    "oscillator pins cannot be assigned to GPIO",
                ));
            }
            return Ok(hz);
        }
        Ok(c.clock_hz)
    }
    fn limits(&self, driver: &str, cpu: u32, hclk: u32, p1: u32, p2: u32) -> Result<()> {
        // Restrict the initial support envelope. F407 uses the slowest
        // documented supply range. G474 stays in range 1, normal mode.
        let (scale, limit, ws) = power_limits(driver).ok_or_else(|| {
            issue(
                "source",
                "no static clock initialization for this backend; omit [clock] for reset HSI",
            )
        })?;
        let valid = match driver {
            "f407" => cpu <= 144_000_000 && p1 <= 42_000_000 && p2 <= 84_000_000,
            "g474" => cpu <= 120_000_000,
            "h743" => {
                cpu <= 160_000_000 && hclk <= 90_000_000 && p1 <= 45_000_000 && p2 <= 45_000_000
            }
            _ => false,
        };
        if !valid || u32::from(self.voltage_scale) != scale {
            return Err(issue(
                "voltage_scale",
                "unsupported power range, CPU, AHB or APB frequency",
            ));
        }
        let startup = if driver == "h743" {
            64_000_000
        } else {
            16_000_000
        };
        if u32::from(self.flash_wait_states) > limit
            || hclk.max(startup).div_ceil(ws) > u32::from(self.flash_wait_states) + 1
        {
            return Err(issue(
                "flash_wait_states",
                "insufficient or unsupported flash latency, including reset-clock transition",
            ));
        }
        Ok(())
    }
}

impl Hardware {
    pub fn clock_rates(&self, c: &Chip) -> Result<Rates> {
        let (source, input, sys, ahb, apb1, apb2) = match &self.clock {
            None => ("HSI", c.clock_hz, c.clock_hz, 1, 1, 1),
            Some(x) => {
                let input = x.input(self, c)?;
                let sys = if let Some(pll) = x.pll {
                    multiplier(c.driver, input, pll)?
                } else {
                    input
                };
                (
                    x.source.name(),
                    input,
                    sys,
                    x.ahb_div,
                    x.apb1_div,
                    x.apb2_div,
                )
            }
        };
        if !matches!(ahb, 1 | 2 | 4 | 8 | 16 | 64 | 128 | 256 | 512) {
            return Err(issue("ahb_div", "invalid AHB divider"));
        }
        if self.clock.is_some()
            && sys
                > match c.driver {
                    "f407" => 144_000_000,
                    "g474" => 120_000_000,
                    _ => 160_000_000,
                }
        {
            return Err(issue("source", "SYSCLK outside selected voltage range"));
        }
        let ahb_hz = divide(sys, ahb, "ahb_div")?;
        // H7 D1CPRE is fixed at one. The CPU and AXI clocks are distinct.
        let cpu_hz = if c.driver == "h743" { sys } else { ahb_hz };
        let (p1, t1) = apb(ahb_hz, apb1, "apb1_div")?;
        let (p2, t2) = apb(ahb_hz, apb2, "apb2_div")?;
        if let Some(x) = &self.clock {
            x.limits(c.driver, cpu_hz, ahb_hz, p1, p2)?;
        }
        let mut rates = Rates {
            source,
            input_hz: input,
            sys_hz: sys,
            cpu_hz,
            systick_hz: cpu_hz,
            ahb_hz,
            apb1_hz: p1,
            apb2_hz: p2,
            tim_apb1_hz: t1,
            tim_apb2_hz: t2,
            budget_hz: c.budget_timer().map(|_| t1),
            peripheral_hz: BTreeMap::new(),
            flash_wait_states: self.clock.as_ref().map(|x| x.flash_wait_states),
            voltage_scale: self.clock.as_ref().map(|x| x.voltage_scale),
        };
        for d in &self.devices {
            if let Some(hz) = rates.driver_hz(&d.name, c.driver) {
                rates.peripheral_hz.insert(d.name.clone(), hz);
            }
        }
        Ok(rates)
    }
}

impl Rates {
    pub fn driver_hz(&self, name: &str, driver: &str) -> Option<u32> {
        Some(match name {
            "TIM1" | "TIM8" => self.tim_apb2_hz,
            "TIM2" | "TIM3" | "TIM4" | "TIM5" => self.tim_apb1_hz,
            "SPI1" | "SPI2" | "SPI3" if driver == "h743" => 32_000_000,
            "SPI2" | "SPI3" => self.apb1_hz,
            "SPI4" | "SPI5" | "USART1" | "USART6" | "SPI1" => self.apb2_hz,
            n if crate::routing::uart(n) => self.apb1_hz,
            "I2C1" | "I2C2" | "I2C3" | "I2C4" | "CAN1" | "DAC" => self.apb1_hz,
            "FDCAN1" if driver == "g474" => self.apb1_hz,
            "FDCAN1" if driver == "h743" => 32_000_000,
            "QUADSPI" => self.ahb_hz,
            n if crate::scan::adc(n) && matches!(driver, "f103" | "f407") => self.apb2_hz / 2,
            n if crate::scan::adc(n) && driver == "g474" => self.ahb_hz / 2,
            n if crate::scan::adc(n) && driver == "h743" => self.ahb_hz / 4,
            n if n.starts_with("GPIO") && driver == "f103" => self.apb2_hz,
            n if n.starts_with("GPIO") => self.ahb_hz,
            _ => return None,
        })
    }
    pub fn bus(&self) -> [u32; 4] {
        [
            self.apb1_hz,
            self.apb2_hz,
            self.tim_apb1_hz,
            self.tim_apb2_hz,
        ]
    }
}

impl Project {
    pub fn rates(&self) -> Result<Rates> {
        self.hardware.clock_rates(self.chip()?)
    }
    pub fn clock_plan(&self) -> Result<Plan> {
        let rates = self.rates()?;
        plan::make(self.chip()?, self.hardware.clock.as_ref(), &rates)
    }

    pub(crate) fn validate_clocks(&self, c: &Chip) -> Result<Rates> {
        let hw = &self.hardware;
        crate::platform::validate(hw, c)?;
        let r = hw.clock_rates(c)?;
        let k = &self.system.kernel;
        if let Some(rate) = r.budget_hz {
            if self.system.mode == Mode::Protected
                && (k.tick_hz == 0
                    || !rate.is_multiple_of(k.tick_hz)
                    || !(2..=0x1000000).contains(&(rate / k.tick_hz)))
            {
                return Err(issue(
                    "apb1_div",
                    "budget timer cannot represent this tick period exactly",
                ));
            }
        }
        if hw.clock.is_none() {
            return Ok(r);
        }
        if hw.sdram.is_some() {
            return Err(issue(
                "source",
                "FMC clock plan only supports the reset profile",
            ));
        }
        for d in hw
            .devices
            .iter()
            .filter(|d| d.settings.get("init") == Some(&1))
        {
            let ok = match d.name.as_str() {
                n if crate::routing::uart(n) => true,
                "SPI1" | "SPI2" | "SPI3" if c.driver == "h743" => false,
                n if crate::routing::spi(n) => true,
                n if crate::routing::i2c(n) && d.route_bus(c.driver) => true,
                "DAC" => true,
                "CAN1" if d.ticketed_can() => c.driver == "f407",
                "FDCAN1" if d.ticketed_can() => c.driver == "g474",
                "CAN1" => c.driver == "f407" && matches!(r.apb1_hz, 16_000_000 | 24_000_000),
                n if crate::routing::timer(n) && d.route_timer(c.driver) => true,
                "TIM1" | "TIM2" => r.peripheral_hz[&d.name].is_multiple_of(1_000_000),
                "I2C1" | "I2C2" => {
                    c.driver == "f407"
                        && (2_000_000..=42_000_000).contains(&r.apb1_hz)
                        && r.apb1_hz.is_multiple_of(1_000_000)
                }
                "QUADSPI" => c.driver == "h743" && r.ahb_hz == 64_000_000,
                _ if d.scan() => true,
                "ADC1" => c.driver == "f407" && r.apb2_hz <= 60_000_000,
                s => s.starts_with("GPIO"),
            };
            if !ok {
                return Err(issue(
                    "source",
                    &format!("{} has no compatible clock adapter for this plan", d.name),
                ));
            }
        }
        Ok(r)
    }
}
