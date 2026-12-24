//! Host-side transaction plans. Validate the electrical assumptions before
//! computing register fields. The firmware never searches for a divisor.
mod framing;
use crate::{hardware::ResolvedPin, Device, Hardware};
use ss_stm32::silicon::{self, Ip};

pub fn spi(n: &str) -> bool {
    matches!(n, "SPI1" | "SPI2" | "SPI3" | "SPI4" | "SPI5" | "SPI6")
}
pub fn i2c(n: &str) -> bool {
    matches!(n, "I2C1" | "I2C2" | "I2C3" | "I2C4")
}
pub fn bus(n: &str) -> bool {
    spi(n) || i2c(n)
}
pub fn bus_setting(n: &str, k: &str) -> bool {
    (bus(n) && matches!(k, "stepped" | "event_irq" | "frame_bytes"))
        || (spi(n) && cs_override(k).is_some())
        || (spi(n)
            && matches!(
                k,
                "mode"
                    | "divider"
                    | "data_bits"
                    | "lsb_first"
                    | "half_duplex"
                    | "hw_cs"
                    | "no_cs"
                    | "slave"
                    | "ti_mode"
                    | "nss_pulse"
                    | "nss_high"
                    | "ss_idle"
                    | "data_idle"
                    | "io_swap"
                    | "keep_io"
            ))
        || (i2c(n)
            && matches!(
                k,
                "single_master"
                    | "bus_clear"
                    | "speed_hz"
                    | "rise_ns"
                    | "fall_ns"
                    | "address_bits"
                    | "slave_address"
                    | "analog_filter"
                    | "digital_filter"
                    | "duty_cycle"
            ))
}
impl crate::Project {
    pub fn i2c_plus(&self) -> bool {
        self.hardware.devices.iter().any(|d| {
            i2c(&d.name)
                && d.settings.get("init") == Some(&1)
                && d.settings.get("speed_hz").is_some_and(|&n| n > 400_000)
        })
    }
    pub fn i2c_ten(&self) -> bool {
        self.hardware.devices.iter().any(|d| {
            i2c(&d.name)
                && d.settings.get("init") == Some(&1)
                && d.settings.get("address_bits") == Some(&10)
        })
    }
    pub fn bus_recovery(&self) -> bool {
        self.hardware.devices.iter().any(Device::clearable)
    }
    pub fn uart_events(&self) -> bool {
        self.hardware
            .devices
            .iter()
            .any(|d| super::uart(&d.name) && d.event_bus())
    }
    pub fn uart_event_idle(&self) -> bool {
        self.hardware
            .devices
            .iter()
            .any(|d| super::uart(&d.name) && d.event_bus() && d.settings.get("idle") == Some(&1))
    }
    pub fn bus_irqs(&self) -> Vec<[u8; 4]> {
        self.hardware
            .devices
            .iter()
            .enumerate()
            .filter(|(_, d)| self.uses_bus(d))
            .enumerate()
            .filter_map(|(index, (dev, d))| {
                if !d.event_bus() {
                    return None;
                }
                let primary = u8::try_from(d.irq?).ok()?;
                let error = if i2c(&d.name) && !self.chip().ok()?.compact_stm32() {
                    primary.checked_add(1)?
                } else {
                    primary
                };
                Some([dev as u8, index as u8, primary, error])
            })
            .collect()
    }
}
impl Device {
    pub fn spi_target(&self) -> bool {
        spi(&self.name) && self.settings.get("slave") == Some(&1)
    }
    pub fn i2c_target(&self) -> bool {
        i2c(&self.name) && self.settings.contains_key("slave_address")
    }
    pub fn i2c_filter(&self) -> bool {
        i2c(&self.name)
            && ["analog_filter", "digital_filter"]
                .iter()
                .any(|&k| self.settings.contains_key(k))
    }
    pub fn clearable(&self) -> bool {
        i2c(&self.name)
            && self.settings.get("single_master") == Some(&1)
            && self.settings.get("bus_clear") == Some(&1)
    }
    pub(crate) fn clear_mapping(
        &self,
        driver: &str,
        board: &Hardware,
    ) -> Result<u32, &'static str> {
        let family = match driver {
            "c031" | "c071" | "g071" => 0, // I2C_COMPACT selects GPIO v2 at 0x50000000
            "f103" => 0,
            "f407" => 1,
            "g474" => 2,
            "h743" => 3,
            _ => return Err("missing I2C pad adapter"),
        };
        // The same pad can represent either line (e.g. C0 PB7). Find the
        // selected signal on this owner, not the first catalog match.
        let id = |role: &str| {
            let signal = format!("{}_{role}", self.name);
            let pad = self
                .pins
                .iter()
                .find(|pin| board.pins.get(*pin) == Some(&signal))
                .ok_or("missing I2C recovery pad")?;
            let (bank, n) = crate::hardware::pin_id(pad).ok_or("bad recovery pin")?;
            if bank > 7 {
                return Err("I2C recovery fields only represent GPIOA through GPIOH");
            }
            Ok::<u32, &'static str>(u32::from(bank) * 16 + u32::from(n))
        };
        Ok((family << 24) | (1 << 23) | (id("SDA")? << 16) | (id("SCL")? << 9))
    }
    pub fn event_bus(&self) -> bool {
        (bus(&self.name) || super::uart(&self.name)) && self.settings.get("event_irq") == Some(&1)
    }
    pub(crate) fn check_events(&self) -> Result<(), &'static str> {
        if let Some(enabled) = self.settings.get("event_irq") {
            if *enabled > 1
                || *enabled == 1
                    && (!self.event_bus()
                        || self.burst()
                        || self.dma.is_some()
                        || self.uart_rx_irq()
                        || self.settings.get("lin").is_some_and(|n| *n != 0)
                        || self.irq.is_none()
                        || self.settings.get("init") != Some(&1))
            {
                return Err(
                    "event_irq=1 requires an enabled UART/SPI/I2C with its primary IRQ, no DMA, no rx_irq and no LIN",
                );
            }
        }
        Ok(())
    }
    pub fn route_bus(&self, driver: &str) -> bool {
        if !bus(&self.name) {
            return false;
        }
        if self.burst()
            || !matches!(driver, "f103" | "f407")
            || self.settings.keys().any(|k| {
                bus_setting(&self.name, k)
                    && !(k == "address_bits" && self.settings.get(k) == Some(&7))
                    && !matches!(k.as_str(), "mode" | "bus_clear" | "stepped")
            })
        {
            return true;
        }
        let pins: &[&str] = match self.name.as_str() {
            "SPI1" => &["PA4", "PA5", "PA6", "PA7"],
            "I2C1" => &["PB6", "PB7"],
            "I2C2" => &["PB10", "PB11"],
            _ => return true,
        };
        self.pins.iter().any(|p| !pins.contains(&p.as_str()))
    }
    pub(crate) fn bus_pins(&self, hw: &Hardware) -> bool {
        if i2c(&self.name) {
            return self.has_signals(hw, &["SCL", "SDA"]);
        }
        let count = self.select_count(hw);
        let unmanaged = self.settings.get("no_cs") == Some(&1);
        if unmanaged && (count != 0 || self.settings.get("hw_cs") == Some(&1))
            || !unmanaged
                && (!(1..=8).contains(&count)
                    || count > 1 && self.settings.get("hw_cs") == Some(&1))
        {
            return false;
        }
        let mut signals = vec!["SCK", "MOSI"];
        if self.settings.get("half_duplex") != Some(&1) {
            signals.push("MISO");
        }
        signals
            .extend_from_slice(&["CS", "CS1", "CS2", "CS3", "CS4", "CS5", "CS6", "CS7"][..count]);
        self.has_signals(hw, &signals)
    }
}

// Software selects share data pins, direction and interrupt/DMA policy.
// Chip-select numbers come only from explicit signals, never pad or file order.
fn cs_override(field: &str) -> Option<(usize, &str)> {
    let (prefix, option) = field.split_once('_')?;
    let [b'c', b's', id @ b'1'..=b'7'] = *prefix.as_bytes() else {
        return None;
    };
    matches!(option, "mode" | "data_bits" | "divider" | "lsb_first")
        .then_some(((id - b'0') as usize, option))
}

impl Device {
    pub(crate) fn select_index(&self, signal: &str) -> Option<usize> {
        if !spi(&self.name) {
            return None;
        }
        match signal
            .strip_prefix(self.name.as_str())?
            .strip_prefix("_CS")?
            .as_bytes()
        {
            [] => Some(0),
            [id @ b'1'..=b'7'] => Some((id - b'0') as usize),
            _ => None,
        }
    }
    pub(crate) fn select_count(&self, hw: &Hardware) -> usize {
        self.pins
            .iter()
            .filter(|pin| {
                hw.pins
                    .get(*pin)
                    .is_some_and(|s| self.select_index(s).is_some())
            })
            .count()
    }
    pub(crate) fn select_plans(
        &self,
        hw: &Hardware,
        resolved: &[ResolvedPin],
        driver: &str,
        hz: u32,
        core: u32,
    ) -> Result<Vec<super::Route>, &'static str> {
        let mut pins = [None; 8];
        for (name, p) in self.pins.iter().zip(resolved) {
            let Some(id) = hw.pins.get(name).and_then(|s| self.select_index(s)) else {
                continue;
            };
            if pins[id].replace(*p).is_some() {
                return Err("duplicate SPI chip select");
            }
        }
        let count = self.select_count(hw);
        if self.spi_target()
            && (count != 1 || self.settings.keys().any(|s| cs_override(s).is_some()))
        {
            return Err("SPI slave needs one hardware NSS input without per-select format changes");
        }
        if self.settings.get("no_cs") == Some(&1) {
            if count != 0
                || self.settings.get("hw_cs") == Some(&1)
                || self.settings.keys().any(|s| cs_override(s).is_some())
            {
                return Err("no_cs excludes all hardware and software selects");
            }
            return Ok(vec![super::Route::resolve(
                self,
                driver,
                hz,
                core,
                &[],
                hw,
            )?]);
        }
        if count == 0 || count > pins.len() || pins[..count].iter().any(Option::is_none) {
            return Err("software chip selects must start at CS then CS1..CS7 without gaps");
        }
        if count > 1 && self.settings.get("hw_cs") == Some(&1) {
            return Err("hardware NSS supports only chip select 0");
        }
        let mut plans = Vec::new();
        let options = self
            .settings
            .iter()
            .filter_map(|(key, &value)| cs_override(key).map(|(id, opt)| (id, opt, value)))
            .collect::<Vec<_>>();
        if options.iter().any(|(id, _, _)| *id >= count) {
            return Err("SPI format refers to a missing chip select");
        }
        for (id, pin) in pins[..count].iter().enumerate() {
            let mut device = self.clone();
            for &(n, k, value) in &options {
                if n == id {
                    device.settings.insert(k.into(), value);
                }
            }
            plans.push(super::Route::resolve(
                &device,
                driver,
                hz,
                core,
                &[pin.ok_or("missing SPI select")?],
                hw,
            )?);
        }
        Ok(plans)
    }
}
impl crate::Project {
    pub fn multiple_selects(&self) -> bool {
        self.hardware.devices.iter().any(|d| {
            spi(&d.name) && d.settings.get("init") == Some(&1) && d.select_count(&self.hardware) > 1
        })
    }
}

pub(super) fn spi_words(
    d: &Device,
    driver: &str,
    ip: Ip,
    pins: &[ResolvedPin],
    hz: u32,
    core: u32,
) -> Result<[u32; 6], &'static str> {
    let get = |k: &str, v: u32| d.settings.get(k).copied().unwrap_or(v);
    let bits = get("data_bits", 8);
    let div = get("divider", 16);
    let mode = get("mode", 0);
    let lsb = get("lsb_first", 0);
    let half = get("half_duplex", 0);
    let hard = get("hw_cs", 0);
    if mode > 3
        || lsb > 1
        || half > 1
        || hard > 1
        || get("no_cs", 0) > 1
        || hz == 0
        || core == 0
        || !(2..=256).contains(&div)
        || !div.is_power_of_two()
    {
        return Err("SPI requires mode 0..3, binary flags and a power-of-two divider 2..256");
    }
    let max = match ip {
        Ip::Spi1 if !matches!(bits, 8 | 16) => return Err("legacy SPI supports 8 or 16 data bits"),
        Ip::Spi3 if matches!(d.name.as_str(), "SPI1" | "SPI2" | "SPI3") => 32,
        _ => 16,
    };
    if !(4..=max).contains(&bits) {
        return Err("SPI frame width outside selected IP limits");
    }
    let protocol=framing::bits(d,driver,ip)?;
    if get("slave", 0) > 1 {
        return Err("SPI slave must be 0 or 1");
    }
    if d.spi_target() {
        if hard != 1
            || get("no_cs", 0) != 0
            || half != 0
            || get("internal_test", 0) != 0
            || d.settings.contains_key("divider")
        {
            return Err("SPI slave needs hw_cs=1, full duplex, NSS input and external SCK. Remove divider, internal_test and no_cs");
        }
        let [cs] = pins else {
            return Err("SPI slave requires one NSS input");
        };
        let (base, offset) = match driver {
            "f103" => (silicon::f103::GPIOA, 8),
            "f407" => (silicon::f407::GPIOA, 16),
            "g474" => (silicon::g474::GPIOA, 16),
            "h743" => (silicon::h743::GPIOA, 16),
            "c031" | "c071" | "g071" => (silicon::c031::GPIOA, 16),
            _ => return Err("unavailable SPI slave GPIO map"),
        };
        if cs.mode != if driver == "f103" { 0 } else { 2 } || cs.index >= 16 {
            return Err("SPI slave NSS must be an input pad");
        }
        let idr = base + 1024 * u32::from(cs.bank) + offset;
        let flags = bits | ss_stm32::native::SPI_TARGET | (u32::from(cs.index) << 8);
        // Keep the CS output address zero. Only the read-only input data
        // register is retained. SPE, master, SSOE, SSM and CSTART stay clear.
        let (a, c) = if ip == Ip::Spi3 {
            (7 << 16 | (bits - 1), mode << 24 | lsb << 23)
        } else if ip == Ip::Spi1 {
            (u32::from(bits == 16) << 11 | lsb << 7 | mode, 0)
        } else {
            (
                lsb << 7 | mode,
                (bits - 1) << 8 | u32::from(bits <= 8) << 12,
            )
        };
        return Ok([hz, a, c | protocol, 0, idr, flags]);
    }
    let br = div.trailing_zeros() - 1;
    let (bsrr, mask) = if hard == 1 || get("no_cs", 0) == 1 {
        (0, 0)
    } else {
        let cs = pins
            .iter()
            .find(|p| p.mode == 1 && p.high)
            .ok_or("SPI software CS requires one active-low output")?;
        let base = match driver {
            "c031" | "c071" | "g071" => silicon::c031::GPIOA + 0x18,
            "f103" => silicon::f103::GPIOA + 0x10,
            "f407" => silicon::f407::GPIOA + 0x18,
            "g474" => silicon::g474::GPIOA + 0x18,
            "h743" => silicon::h743::GPIOA + 0x18,
            _ => return Err("no GPIO register map"),
        };
        (base + 1024 * u32::from(cs.bank), 1 << cs.index)
    };
    let flags = bits | (half << 6);
    if ip == Ip::Spi3 {
        // ES0392: leave CRCSIZE at reset even for disabled CRC. Account for
        // one SCK period between EOT and disabling SPE; split into poll steps.
        let hold = (u64::from(core) * u64::from(div)).div_ceil(u64::from(hz));
        if hold > 65535 {
            return Err("SPI post-transfer guard does not fit");
        }
        let cfg1 = br << 28 | 7 << 16 | (bits - 1);
        let cfg2 = protocol
            | (hard << 29)
            | ((1 - hard) << 26)
            | (mode << 24)
            | (lsb << 23)
            | (1 << 22)
            | (half * 3 << 17);
        Ok([hz, cfg1, cfg2, bsrr, mask, flags | ((hold as u32) << 8)])
    } else {
        let mut cr1 = (half * 3 << 14) | ((1 - hard) * 3 << 8) | (lsb << 7) | (br << 3) | 4 | mode;
        let mut cr2 = hard << 2 | protocol;
        if ip == Ip::Spi1 {
            cr1 |= u32::from(bits == 16) << 11;
        } else {
            cr2 |= (bits - 1) << 8 | u32::from(bits <= 8) << 12
        }
        Ok([hz, cr1, cr2, bsrr, mask, flags])
    }
}

/// Shared I2C input filter controls. The special Fm+ default is preserved
/// unless the project explicitly selects a different analog or digital path.
#[derive(Clone, Copy)]
struct NoiseFilter {
    analog: bool,
    depth: u32,
}
impl NoiseFilter {
    fn configure(d: &Device, hz: u32, plus: bool) -> Result<Self, &'static str> {
        let analog = match d.settings.get("analog_filter").copied() {
            None => !plus,
            Some(0) => false,
            Some(1) => true,
            _ => return Err("I2C analog_filter needs 0 or 1"),
        };
        let depth = d
            .settings
            .get("digital_filter")
            .copied()
            .unwrap_or_else(|| if plus && !analog { filter_depth(hz) } else { 0 });
        if depth > 15 {
            return Err("I2C digital_filter needs 0..15 peripheral clock cycles");
        }
        Ok(Self { analog, depth })
    }
    fn control(self) -> u32 {
        ss_stm32::native::I2C_FILTER | ((u32::from(!self.analog) << 4 | self.depth) << 24)
    }
    fn limits(self, t: u64, tmax: u64) -> (u64, u64) {
        let (lo, hi) = if self.analog {
            (50_000, 260_000)
        } else {
            (0, 0)
        };
        let depth = u64::from(self.depth);
        (lo + depth * t, hi + depth * tmax)
    }
}

pub(super) fn i2c_plan(
    d: &Device,
    ip: Ip,
    hz: u32,
    profile: &str,
) -> Result<[u32; 6], &'static str> {
    let get = |k: &str, v: u32| d.settings.get(k).copied().unwrap_or(v);
    if !matches!(get("address_bits", 7), 7 | 10) {
        return Err("I2C address_bits must be 7 or 10");
    }
    if d.i2c_target()
        && (!(8..=119).contains(&get("slave_address", 0))
            || get("address_bits", 7) != 7
            || d.dma.is_some()
            || d.burst()
            || get("bus_clear", 0) != 0
            || get("single_master", 0) != 0)
    {
        return Err(
            "native I2C slave needs one 7-bit slave_address (8..119), no bus recovery and no DMA",
        );
    }
    let rate = get("speed_hz", 100_000);
    if get("bus_clear", 0) > 1
        || get("single_master", 0) > 1
        || get("bus_clear", 0) != get("single_master", 0)
        || !(10_000..=1_000_000).contains(&rate)
    {
        return Err(
            "routed I2C requires 10..1000 kHz, recovery needs bus_clear=1 and single_master=1",
        );
    }
    let fast = rate > 100_000;
    let plus = rate > 400_000;
    if plus && ip != Ip::I2C2 {
        return Err("I2C v1 is limited to 400 kHz. Fast-mode Plus requires native v2 with an FMP pad control");
    }
    let max_rise = if plus {
        120
    } else if fast {
        300
    } else {
        1000
    };
    let max_fall = if plus { 120 } else { 300 };
    let rise = get("rise_ns", max_rise);
    let fall = get("fall_ns", max_fall);
    if rise > max_rise || fall > max_fall {
        return Err("I2C rise_ns or fall_ns outside selected speed class");
    }
    let filter = NoiseFilter::configure(d, hz, plus)?;
    let control = if d.i2c_filter() {
        let field = if ip == Ip::I2C1 { "FLTR" } else { "CR1" };
        if crate::chip::i2c_filter_register(profile) != Some(field) {
            return Err("I2C programmable filters require F401/F411 FLTR or v2 CR1");
        }
        filter.control()
    } else {
        0
    };
    if ip == Ip::I2C1 {
        let mhz = hz / 1_000_000;
        let highest = match profile {
            "f411" => 50,
            "f103" => 36,
            _ => 42,
        };
        if !(if fast { 4 } else { 2 }..=highest).contains(&mhz) || !hz.is_multiple_of(1_000_000) {
            return Err("legacy I2C requires integral APB MHz, at least 2 MHz (4 MHz for Fast mode), within the MCU APB limit");
        }
        let wide = match get("duty_cycle", 2) {
            2 => false,
            16 if fast => true,
            _ => return Err("legacy I2C duty_cycle must be 2 or 16 (16:9 in Fast mode only)"),
        };
        let clocks = if wide {
            25
        } else if fast {
            3
        } else {
            2
        };
        let div = hz.div_ceil(clocks * rate);
        if !(if fast { 1 } else { 4 }..=4095).contains(&div) {
            return Err("legacy I2C CCR overflow");
        }
        return Ok([
            hz,
            mhz,
            div | (u32::from(fast) << 15) | (u32::from(wide) << 14),
            1 + mhz * rise / 1000,
            rate | control,
            fall,
        ]);
    }
    if d.settings.contains_key("duty_cycle") {
        return Err("I2C duty_cycle is only available on legacy F1 and F4");
    }
    let timing = timing_v2_filtered(hz, rate, rise, fall, filter).ok_or(
        "I2C timing not realizable under the specified rise/fall bounds and filter delays",
    )?;
    Ok([hz, timing, rate, rise, fall | control, filter.depth])
}

// Fm+ uses a digital-only spike filter. Reject pulses up through
// 50 ns at the selected nominal clock. Other classes retain the analog path.
fn filter_depth(hz: u32) -> u32 {
    hz / 20_000_000 + 1
}

/// Durations in ps. Use floor/ceil at opposite ends of each interval.
/// Analog filter 50..260 ns if enabled, plus DNF. Ignore synchronization and edges for
/// the fastest SCL estimate. Extra synchronization only slows the bus.
fn timing_v2_filtered(
    hz: u32,
    rate: u32,
    rise: u32,
    fall: u32,
    filter: NoiseFilter,
) -> Option<u32> {
    if !(2_000_000..=120_000_000).contains(&hz) {
        return None;
    }
    let ps = 1_000_000_000_000u64;
    let t = ps / u64::from(hz);
    let tmax = ps.div_ceil(u64::from(hz));
    let period = ps.div_ceil(u64::from(rate));
    let plus = rate > 400_000;
    let (low, high, setup, valid) = if plus {
        (500_000, 260_000, 50_000, 450_000u64)
    } else if rate > 100_000 {
        (1_300_000, 600_000, 100_000, 900_000u64)
    } else {
        (4_700_000, 4_000_000, 250_000, 3_450_000u64)
    };
    let rise = u64::from(rise) * 1000;
    let fall = u64::from(fall) * 1000;
    let (filter_min, filter_max) = filter.limits(t, tmax);
    let delay_min = fall.saturating_sub(filter_min + 3 * t);
    let delay_max = valid.checked_sub(rise.max(fall) + filter_max + 4 * tmax)?;
    let mut best = None;
    for p in 1..=16u64 {
        let unit = p * t;
        let scldel = (rise + setup).div_ceil(unit);
        let sdadel = delay_min.div_ceil(unit);
        if scldel > 16 || sdadel > 15 || sdadel * p * tmax > delay_max {
            continue;
        }
        let lo = low.max(period / 2).div_ceil(unit);
        let hi = high.max(period.saturating_sub(lo * unit)).div_ceil(unit);
        if lo > 256 || hi > 256 || lo * unit <= 4 * tmax || hi * unit <= tmax {
            continue;
        }
        let timing =
            ((p - 1) << 28) | ((scldel - 1) << 20) | (sdadel << 16) | ((hi - 1) << 8) | (lo - 1);
        let candidate = ((lo + hi) * unit, timing as u32);
        if best.is_none_or(|old| candidate < old) {
            best = Some(candidate)
        }
    }
    best.map(|(_, word)| word)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn i2c_words(d: &Device, ip: Ip, hz: u32) -> Result<[u32; 6], &'static str> {
        i2c_plan(d, ip, hz, if ip == Ip::I2C1 { "f407" } else { "g474" })
    }
    fn timing_v2(hz: u32, rate: u32, rise: u32, fall: u32) -> Option<u32> {
        timing_v2_filtered(
            hz,
            rate,
            rise,
            fall,
            NoiseFilter::configure(&dev("I2C1", "speed_hz=100000"), hz, rate > 400_000).unwrap(),
        )
    }
    pub(super) fn dev(name: &str, settings: &str) -> Device {
        toml::from_str(&format!("name='{name}'\nsettings={{init=1,{settings}}}")).unwrap()
    }
    #[test]
    fn hardware_nss_is_input_and_clock_outputs_stay_disabled() {
        use ss_stm32::native::SPI_TARGET;
        for (driver, ip, idr) in [
            ("f103", Ip::Spi1, 0x4001_0c08),
            ("f407", Ip::Spi1, 0x4002_0410),
            ("c071", Ip::Spi2, 0x5000_0410),
            ("g071", Ip::Spi2, 0x5000_0410),
            ("g474", Ip::Spi2, 0x4800_0410),
            ("h743", Ip::Spi3, 0x5802_0410),
        ] {
            let pin = ResolvedPin {
                bank: 1,
                index: 12,
                mode: if driver == "f103" { 0 } else { 2 },
                af: 0,
                open_drain: false,
                high: false,
                pull: 0,
                speed: 0,
            };
            let encode =
                |s: &str| spi_words(&dev("SPI2", s), driver, ip, &[pin], 16_000_000, 16_000_000);
            for n in [8, 16] {
                let [_, a, c, bsrr, r, flags] =
                    encode(&format!("slave=1,hw_cs=1,data_bits={n},lsb_first=1,mode=3")).unwrap();
                assert_eq!((bsrr, r, flags), (0, idr, SPI_TARGET | n | 12 << 8));
                if ip == Ip::Spi3 {
                    assert_eq!(c, 3 << 24 | 1 << 23);
                    assert_eq!(a, 7 << 16 | (n - 1));
                } else {
                    assert_eq!(a & (4 | 3 << 8 | 64), 0);
                    assert_eq!(c & 4, 0);
                }
            }
            for s in [
                "slave=2",
                "slave=1",
                "slave=1,hw_cs=0",
                "slave=1,hw_cs=1,half_duplex=1",
                "slave=1,hw_cs=1,divider=4",
                "slave=1,hw_cs=1,no_cs=1",
                "slave=1,hw_cs=1,internal_test=1",
            ] {
                assert!(encode(s).is_err(), "{s}");
            }
        }
    }
    #[test]
    fn filters_follow_chip_and_bus_clock() {
        let plan = |driver, hz, s| i2c_plan(&dev("I2C1", s), Ip::I2C1, hz, driver);
        for driver in ["f401", "f411"] {
            let hz = if driver == "f411" {
                50_000_000
            } else {
                42_000_000
            };
            let words = plan(
                driver,
                hz,
                "speed_hz=400000,analog_filter=0,digital_filter=3,duty_cycle=16",
            )
            .unwrap();
            assert_eq!(words[1], hz / 1_000_000);
            assert_eq!(words[2], 0xc005);
            assert_eq!(words[4], 0x33000000 | 400000);
            assert!(plan(driver, hz + 1_000_000, "speed_hz=100000").is_err());
        }
        for driver in ["f103", "f407"] {
            for setting in [
                "analog_filter=1",
                "digital_filter=2",
                "duty_cycle=16",
                "duty_cycle=9",
            ] {
                assert!(plan(driver, 16_000_000, setting).is_err());
            }
            let words = plan(driver, 16_000_000, "speed_hz=400000,duty_cycle=16").unwrap();
            assert_eq!(words[2], 0xc002);
        }
        for bad in [
            "digital_filter=16",
            "analog_filter=3",
            "duty_cycle=2",
            "digital_filter=15,speed_hz=400000",
        ] {
            assert!(
                i2c_words(&dev("I2C1", bad), Ip::I2C2, 16_000_000).is_err(),
                "{bad}"
            );
        }
    }
    #[test]
    fn filter_bounds_are_included_in_both_directions() {
        let mut valid = 0;
        let mut infeasible = 0;
        for hz in [16_000_000, 48_000_000, 64_000_000, 100_000_000, 120_000_000] {
            for (rate, rise, fall, limit) in [
                (100_000, 235, 210, 3450u64),
                (400_000, 205, 123, 900),
                (1_000_000, 80, 105, 450),
            ] {
                for i in 0..32u32 {
                    let dev=dev("I2C1",&format!("speed_hz={rate},rise_ns={rise},fall_ns={fall},analog_filter={},digital_filter={}",i>>4,i&15));
                    let Ok(words) = i2c_words(&dev, Ip::I2C2, hz) else {
                        infeasible += 1;
                        continue;
                    };
                    valid += 1;
                    let timing = words[1];
                    let p = u64::from((timing >> 28) + 1);
                    let hold = u64::from((timing >> 16) & 15) * p + u64::from(i & 15);
                    let mhz = u64::from(hz) / 1_000_000;
                    let af = u64::from(i >> 4);
                    assert!((hold + 3) * 1000 + 50 * af * mhz >= fall * mhz);
                    assert!((hold + 4) * 1000 + (rise.max(fall) + 260 * af) * mhz <= limit * mhz);
                    assert_eq!(words[4] >> 24, 32 | (i ^ 16));
                    assert_eq!(words[5], i & 15);
                }
            }
        }
        assert_eq!(valid + infeasible, 480);
        assert!(valid > 250 && infeasible > 0);
        println!("I2C timing plans accepted {valid}, infeasible {infeasible}");
    }

    #[test]
    fn fast_plus_boundaries_and_filter_depth() {
        for hz in [
            16_000_000u32,
            24_000_000,
            48_000_000,
            64_000_000,
            100_000_000,
            120_000_000,
        ] {
            for rate in [400_001u32, 800_000, 1_000_000] {
                let plan =
                    i2c_words(&dev("I2C1", &format!("speed_hz={rate}")), Ip::I2C2, hz).unwrap();
                let t = plan[1];
                let depth = plan[5];
                let prescale = (t >> 28) + 1;
                let low = (1 + (t & 255)) * prescale;
                let high = (1 + ((t >> 8) & 255)) * prescale;
                let setup = (1 + ((t >> 20) & 15)) * prescale;
                let hold = ((t >> 16) & 15) * prescale;
                let ps = 1_000_000_000_000u64 / u64::from(hz);
                let ceil = 1_000_000_000_000u64.div_ceil(u64::from(hz));
                assert!(depth <= 15 && u64::from(depth) * ps > 50_000);
                assert!(u64::from(low) * ps >= 500_000 && u64::from(high) * ps >= 260_000);
                assert!(u64::from(setup) * ps >= 170_000);
                assert!(u64::from(hold + depth + 3) * ps >= 120_000);
                assert!(u64::from(hold + depth + 4) * ceil <= 330_000);
                assert!(u64::from(low + high) * u64::from(rate) >= u64::from(hz));
            }
        }
        let fast = dev("I2C1", "speed_hz=1000000");
        assert!(i2c_words(&fast, Ip::I2C1, 32_000_000).is_err());
        assert!(i2c_words(&fast, Ip::I2C2, 8_000_000).is_err());
        for bad in [
            "speed_hz=1000001",
            "speed_hz=400001,fall_ns=121",
            "speed_hz=900000,rise_ns=121",
        ] {
            assert!(i2c_words(&dev("I2C1", bad), Ip::I2C2, 64_000_000).is_err());
        }
    }
    #[test]
    fn timing_respects_scl_limits_and_rejects_unsatisfied_data_windows() {
        for hz in [
            8_000_000,
            16_000_000,
            24_000_000,
            64_000_000,
            100_000_000,
            120_000_000,
        ] {
            for rate in [10_000, 50_000, 100_000, 200_000, 400_000] {
                let rise = if rate > 100_000 { 300 } else { 1000 };
                let Some(t) = timing_v2(hz, rate, rise, 300) else {
                    assert!(rate > 100_000 && hz < 16_000_000 || hz / rate > 8192);
                    continue;
                };
                let p = (t >> 28) + 1;
                let half_a = 1 + (t & 255);
                let half_b = 1 + (t >> 8 & 255);
                assert!(p * (half_a + half_b) * rate >= hz);
                assert_eq!(t & 0xf00_0000, 0);
            }
        }
        assert!(timing_v2(8_000_000, 400_000, 300, 300).is_none());
        for bad in [
            "rise_ns=1001",
            "fall_ns=301",
            "speed_hz=0",
            "speed_hz=4294967295",
            "bus_clear=1",
        ] {
            assert!(i2c_words(&dev("I2C3", bad), Ip::I2C2, 64_000_000).is_err());
        }
        assert_eq!(
            i2c_words(&dev("I2C3", "speed_hz=400000"), Ip::I2C1, 42_000_000).unwrap()[2],
            0x8023
        );
    }
    #[test]
    fn widths_and_polarities_follow_controller_revision() {
        for (ip, name, limit) in [
            (Ip::Spi1, "SPI2", 16),
            (Ip::Spi2, "SPI3", 16),
            (Ip::Spi3, "SPI2", 32),
            (Ip::Spi3, "SPI4", 16),
        ] {
            for bits in 0..=33 {
                let d = dev(
                    name,
                    &format!("hw_cs=1,mode=3,lsb_first=1,divider=32,data_bits={bits}"),
                );
                let plan = spi_words(&d, "h743", ip, &[], 64_000_000, 64_000_000);
                assert_eq!(
                    plan.is_ok(),
                    if ip == Ip::Spi1 {
                        bits == 8 || bits == 16
                    } else {
                        (4..=limit).contains(&bits)
                    }
                );
                if let Ok(w) = plan {
                    assert_eq!(w[3], 0);
                    if ip == Ip::Spi3 {
                        assert_eq!(w[1] & 31, bits - 1);
                        assert_eq!(w[2] >> 24 & 3, 3)
                    } else {
                        assert_eq!(w[1] & 3, 3);
                        assert_eq!(w[2] & 4, 4)
                    }
                }
            }
        }
    }
}
