//! Trusted package inventory and static, host-side IP configuration.
mod bus;
mod line;
mod timer;
use crate::{chip::Chip, hardware::Peripheral, instances::ROUTES, Device, Hardware};
pub use bus::{bus, bus_setting, i2c, spi};
use serde::Serialize;
use ss_stm32::{
    native::IDLE,
    silicon::{Instance, Ip},
};
use std::collections::BTreeMap;
pub use timer::{dead_ticks, timer, timer_setting};

#[derive(Clone, Debug, Serialize)]
pub struct Route {
    pub name: String,
    pub family: String,
    pub ip: String,
    #[serde(skip)]
    pub hw: Instance,
    pub words: [u32; 6],
}

pub fn instance(driver: &str, name: &str) -> Option<Instance> {
    let base = crate::instances::base_driver(driver);
    ROUTES
        .iter()
        .find(|(f, n, ..)| (*f == driver || *f == base) && *n == name)
        .map(|r| r.2)
}

pub fn uart(name: &str) -> bool {
    name.starts_with("UART") || name.starts_with("USART") || name == "LPUART1"
}
pub fn uart_setting(k: &str) -> bool {
    line::setting(k)
        || line::signal(k)
        || matches!(
            k,
            "baud"
                | "frame_bytes"
                | "data_bits"
                | "parity"
                | "stop_bits"
                | "direction"
                | "prescaler"
                | "oversampling"
                | "rx_irq"
                | "event_irq"
                | "idle"
        )
}
pub fn extend(chip: &Chip, db: &mut BTreeMap<String, Peripheral>) {
    for &(family, name, hw, pads) in ROUTES {
        if (chip.driver != family && chip.clock_key() != family)
            || !(uart(name)
                || bus(name)
                || timer(name)
                || crate::scan::adc(name)
                || crate::can::instance(name)
                || crate::dac::instance(name)
                || crate::lptim::instance(name))
        {
            continue;
        }
        let spec = db.entry(name.into()).or_insert_with(|| Peripheral {
            irq: hw.irq.into(),
            pins: BTreeMap::new(),
            pin_af: BTreeMap::new(),
            alternatives: BTreeMap::new(),
            af: None,
            dma: None,
            adc: None,
        });
        if crate::scan::adc(name) {
            spec.adc = Some(crate::scan::properties(chip.clock_key(), name));
        }
        for &(pin, signal, af) in pads {
            if crate::hardware::pin_id(pin).is_some_and(|(bank, i)| chip.allows_pad(bank, i)) {
                spec.pins.insert(pin.into(), signal.into());
                spec.pin_af.insert(pin.into(), af);
            }
        }
    }
    for &(family, name, pads) in crate::instances::ALTERNATES {
        if chip.driver != family && chip.clock_key() != family {
            continue;
        }
        let Some(spec) = db.get_mut(name) else { continue };
        for &(pin, signal, af) in pads {
            if !crate::hardware::pin_id(pin).is_some_and(|(bank, i)| chip.allows_pad(bank, i)) {
                continue;
            }
            if spec.pins.contains_key(pin) {
                spec.alternatives.entry(pin.into()).or_default().insert(signal.into(), af);
            } else {
                spec.pins.insert(pin.into(), signal.into());
                spec.pin_af.insert(pin.into(), af);
            }
        }
    }
}
impl Device {
    pub fn routed(&self, driver: &str) -> bool {
        self.settings.get("init") == Some(&1) && self.uses_route(driver)
    }
    pub fn uses_route(&self, driver: &str) -> bool {
        if uart(&self.name) {
            return matches!(driver, "c031" | "c071" | "g071")
                || self.burst()
                || !matches!(self.name.as_str(), "USART1" | "USART2")
                || (self.name == "USART1" && driver == "g474")
                || self
                    .settings
                    .keys()
                    .any(|s| uart_setting(s) && !matches!(s.as_str(), "baud" | "rx_irq"));
        }
        self.route_bus(driver)
            || self.route_timer(driver)
            || self.scan()
            || crate::dac::instance(&self.name)
            || crate::lptim::instance(&self.name)
    }
    pub(crate) fn has_signals(&self, hw: &Hardware, signals: &[&str]) -> bool {
        self.pins.len() == signals.len()
            && signals.iter().all(|signal| {
                self.pins.iter().any(|pad| {
                    hw.pins
                        .get(pad)
                        .is_some_and(|s| s == &format!("{}_{signal}", self.name))
                })
            })
    }
}

pub fn prescaled_uart(d: &Device) -> bool {
    uart(&d.name) && (d.name == "LPUART1" || d.settings.contains_key("prescaler"))
}

/// Keep the ratio exact through rounding and the error check. At very low
/// rates an early truncation of a divided source would bias the result.
fn baud_fields(
    d: &Device,
    legacy: bool,
    hz: u32,
    baud: u32,
    over: u32,
) -> Result<(u32, u32), &'static str> {
    if hz == 0 || baud == 0 {
        return Err("UART frequency and baud must be nonzero");
    }
    let low = d.name == "LPUART1";
    let presc = d.settings.get("prescaler").copied();
    if legacy && (low || presc.is_some()) {
        return Err("UART prescaler requires a G4 or H7 port");
    }
    if low && (over != 16 || d.settings.get("lin").copied().unwrap_or(0) != 0) {
        return Err("LPUART has no configurable oversampling or LIN break mode");
    }
    let numerator = u64::from(hz) * if low { 256 } else { 1 };
    for (code, factor) in [1u32, 2, 4, 6, 8, 10, 12, 16, 32, 64, 128, 256]
        .into_iter()
        .enumerate()
    {
        if presc.is_some_and(|v| v != factor) || !low && presc.is_none() && factor != 1 {
            continue;
        }
        let denominator = u64::from(baud) * u64::from(factor);
        let div = (numerator + denominator / 2) / denominator;
        if low {
            if u64::from(hz) < 3 * denominator
                || u64::from(hz) > 4096 * denominator
                || !(0x300..=0xfffff).contains(&div)
            {
                continue;
            }
        } else if div < u64::from(over) || div > if over == 16 { 65535 } else { 32767 } {
            continue;
        }
        let actual = div * denominator;
        if actual.abs_diff(numerator) * 50 > actual {
            continue;
        }
        let value = div as u32;
        let encoded = if over == 16 {
            value
        } else {
            (value / 8) << 4 | value % 8
        };
        return Ok((encoded, code as u32));
    }
    Err("UART divisor overflows or baud error exceeds 2% before oscillator tolerance. Check prescaler, kernel clock and baud")
}

pub fn uart_words(d: &Device, driver: &str, hz: u32) -> Result<[u32; 6], &'static str> {
    let legacy = matches!(driver, "f103" | "f407");
    let get = |k: &str, v: u32| d.settings.get(k).copied().unwrap_or(v);
    let baud = get("baud", 115200);
    let over = get("oversampling", 16);
    let direction = get("direction", 3);
    let bits = get("data_bits", 8);
    let parity = get("parity", 0);
    let stop = get("stop_bits", 1);
    let idle = get("idle", 0);
    let rx = get("rx_irq", 0);
    if !matches!(over, 8 | 16) || (over == 8 && driver == "f103") || baud == 0 || hz == 0 {
        return Err("select a nonzero UART baud and 16x or supported 8x oversampling");
    }
    if !(1..=3).contains(&direction)
        || !(7..=9).contains(&bits)
        || parity > 2
        || !matches!(stop, 1 | 2)
        || idle > 1
        || rx > 1
        || (rx == 1 && (direction & 2 == 0 || bits > 8 || d.irq.is_none()))
        || (idle != 0 && (direction & 2 == 0
            || (rx != 1 && get("dma_rx", 0) != 1 && !d.event_bus())))
    {
        return Err("UART data_bits 7..9, parity 0/1/2, stop_bits 1/2. IDLE requires a receiver using DMA RX, event_irq or rx_irq");
    }
    let length = bits + u32::from(parity != 0);
    if length > 9 || (length == 7 && legacy) {
        return Err("unsupported UART frame size including parity");
    }
    let (brr, presc) = baud_fields(d, legacy, hz, baud, over)?;
    let cr1 = (if direction & 1 != 0 { 8 } else { 0 })
        | (if direction & 2 != 0 { 4 } else { 0 })
        | match length {
            9 => 1 << 12,
            7 => 1 << 28,
            _ => 0,
        }
        | match parity {
            1 => 1 << 10,
            2 => 3 << 9,
            _ => 0,
        }
        | if over == 8 { 1 << 15 } else { 0 };
    let cr2 = if stop == 2 { 2 << 12 } else { 0 };
    let word = (1 << bits) - 1
        | presc << 20
        | if idle != 0 { IDLE } else { 0 }
        | if d.uart_ring() {
            ss_stm32::native::CIRCULAR
        } else {
            0
        };
    let (signals, sampling) = line::configure_signals(d, driver, cr1)?;
    line::apply(d, legacy, [hz, cr1, cr2 | signals, sampling, brr, word])
}

impl Route {
    pub fn resolve(
        d: &Device,
        driver: &str,
        hz: u32,
        core: u32,
        pins: &[crate::hardware::ResolvedPin],
        board: &Hardware,
    ) -> Result<Self, &'static str> {
        let hw = instance(driver, &d.name)
            .ok_or("selected controller has no reviewed address and clock mapping")?;
        let profile=driver;
        let driver = crate::instances::base_driver(driver);
        let mut words = match hw.ip {
            Ip::Uart1 | Ip::Uart2 => uart_words(d, driver, hz)?,
            Ip::Spi1 | Ip::Spi2 | Ip::Spi3 => bus::spi_words(d, driver, hw.ip, pins, hz, core)?,
            Ip::I2C1 | Ip::I2C2 => bus::i2c_plan(d, hw.ip, hz, profile)?,
            Ip::AdcF1 | Ip::AdcF4 | Ip::AdcG4 | Ip::AdcH7 | Ip::AdcCg if d.scan() => {
                crate::scan::words(d, profile, hz, core)?
            }
            Ip::Lptim => crate::lptim::words(d, driver, hz)?,
            Ip::Tim => timer::words(d, driver, hz)?,
            Ip::DacF4 | Ip::DacG4 | Ip::DacH7 => crate::dac::words(d, driver, hz)?,
            _ => return Err("no native controller protocol selected"),
        };
        if d.i2c_target() {
            words[4] = (words[4] & 0xff00_0000) | ss_stm32::native::I2C_TARGET | d.settings["slave_address"];
        }
        if hw.ip == Ip::I2C2 && words[2] > 400_000 {
            let bank = match driver {
                "c031" | "c071" | "g071" => 1,
                "g474" => 2,
                "h743" => 3,
                _ => return Err("I2C Fast-mode Plus SYSCFG mapping unavailable"),
            };
            let index = match d.name.as_str() {
                "I2C1" => 0,
                "I2C2" => 1,
                "I2C3" => 2,
                "I2C4" => 3,
                _ => return Err("I2C FMP controller index unavailable"),
            };
            words[5] |= (bank << 6) | (index << 4);
        }
        if i2c(&d.name) && matches!(driver, "c031" | "c071" | "g071") {
            words[5] |= ss_stm32::native::I2C_COMPACT;
        }
        if i2c(&d.name) && d.settings.get("address_bits") == Some(&10) {
            words[5] |= ss_stm32::native::I2C_TEN
        }
        if d.clearable() {
            words[5] |= d.clear_mapping(driver, board)?
        }
        if d.event_bus() {
            words[5] |= 1 << 31;
        }
        Ok(Route {
            name: d.name.clone(),
            family: driver.into(),
            ip: format!("{:?}", hw.ip),
            hw,
            words,
        })
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    fn dev(s: &str) -> Device {
        toml::from_str(&format!("name='USART3'\nirq=39\nsettings={{init=1,{s}}}")).unwrap()
    }
    #[test]
    fn low_power_baud_has_a_distinct_ratio_range_and_prescaler() {
        for family in ["h743", "g474"] {
            let low = |s: &str, hz| {
                let mut d = dev(s);
                d.name = "LPUART1".into();
                uart_words(&d, family, hz)
            };
            assert_eq!(low("baud=9600", 32768).unwrap()[4..], [874, 255]);
            assert_eq!(low("baud=9600", 64000000).unwrap()[4..], [853333, 0x1000ff]);
            assert_eq!(
                low("baud=9600,prescaler=4", 64000000).unwrap()[4..],
                [426667, 0x2000ff]
            );
            assert_eq!(low("baud=1200", 3600).unwrap()[4], 0x300);
            assert!(low("baud=1200", 3599).is_err());
            for bad in [
                "baud=0",
                "baud=115200",
                "baud=9600,oversampling=8",
                "baud=9600,lin=10",
                "baud=9600,prescaler=2",
                "baud=1200,prescaler=5",
            ] {
                assert!(low(bad, 32768).is_err(), "{bad}");
            }
            assert!(low("baud=9600,prescaler=1", 64000000).is_err());
            assert_eq!(
                uart_words(&dev("baud=1000000,prescaler=2"), family, 64000000).unwrap()[4..],
                [32, 0x1000ff]
            );
        }
        assert!(uart_words(&dev("baud=9600,prescaler=1"), "f407", 16000000).is_err());
    }
    #[test]
    fn uart_formats_preserve_parity_and_data_independently() {
        for family in ["f103", "f407", "g474", "h743"] {
            for data in 7..=9 {
                for parity in 0..3 {
                    let d = dev(&format!("data_bits={data},parity={parity},stop_bits=2"));
                    let result = uart_words(&d, family, 16_000_000);
                    let total = data + u32::from(parity != 0);
                    assert_eq!(
                        result.is_ok(),
                        total <= 9 && (total != 7 || matches!(family, "g474" | "h743"))
                    );
                    if let Ok(w) = result {
                        assert_eq!(w[1] >> 9 & 3, [0, 2, 3][parity]);
                        assert_eq!(w[2] >> 12, 2);
                        assert_eq!(w[5], (1 << data) - 1);
                    }
                }
            }
        }
        let fast = dev("oversampling=8,baud=2000000");
        assert_eq!(uart_words(&fast, "h743", 16_000_000).unwrap()[4], 16);
        assert!(uart_words(&fast, "f103", 16_000_000).is_err());
        for bad in [
            "parity=3",
            "baud=0",
            "idle=1",
            "idle=1,direction=1,event_irq=1",
            "rx_irq=1,data_bits=9",
            "direction=1,rx_irq=1",
        ] {
            assert!(uart_words(&dev(bad), "f407", 16_000_000).is_err(), "{bad}");
        }
    }
}
